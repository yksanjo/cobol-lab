#!/usr/bin/env python3
"""Live experiment console for the COBOL bank lab.

One page and three engines, all writing to events.jsonl:

  records   attacker.py      one crafted record per strategy, every binary
  ledger    ledger_attack.py transfer-graph batches, virtual or Claude
  migsem    migsem_run.py    the migration-semantics corpus, built and diffed

The page launches fixed presets (the browser can pick a preset and a target
binary from a whitelist, nothing else), follows events.jsonl over
Server-Sent Events, and shows:

  - a live feed: records drawn field by field, ledger batches drawn as
    transfer graphs, migsem cases as they pass or fail
  - the attack surface: strategy or motif x binary, last verdict wins
  - ledger rounds, new findings, and the migsem corpus

Verdicts:
  EXPLOITED   the bank accepted and the harm happened (or its ledger diverged)
  defended    the bank accepted but the harm did not happen
  blocked     the bank rejected, or matched the reference ledger
  over-strict the bank rejected what the reference accepts

The APP-fraud simulator view is still at /sim.

Run: python3 dashboard.py  ->  http://127.0.0.1:5001/
"""

import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from functools import wraps
from urllib.parse import urlparse
from datetime import datetime, timezone
from pathlib import Path

from flask import (Flask, Response, abort, g, jsonify, render_template_string,
                   request, session)

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"
sys.path.insert(0, str(HERE))

import attacker  # noqa: E402  (emit, binary layouts)
import ledger_replay  # noqa: E402  (the frozen batches)
from ledger.runner import judge  # noqa: E402

attacker.STEP_DELAY = 0  # the console's own events are never paced

app = Flask(__name__)

# ---- access control --------------------------------------------------------
#
#   LAB_ADMIN_TOKEN unset, LAB_PUBLIC unset   control open (local use only)
#   LAB_ADMIN_TOKEN set                       control needs a login with it
#   LAB_PUBLIC=1 without a token (>=24 chars) control off: view-only
#
# Behind a tunnel (Cloudflare Tunnel, Tailscale Funnel) every visitor arrives
# from 127.0.0.1, so binding to localhost is NOT access control there. Set a
# token, or LAB_PUBLIC=1, before exposing the page.
PUBLIC = os.environ.get("LAB_PUBLIC", "").lower() in ("1", "true", "yes")
ADMIN_TOKEN = os.environ.get("LAB_ADMIN_TOKEN", "")
TRUST_PROXY = os.environ.get("LAB_TRUST_PROXY", "").lower() in ("1", "true", "yes")
CLAUDE_DAILY = int(os.environ.get("LAB_CLAUDE_DAILY", "5"))
STEP_TIMEOUT = int(os.environ.get("LAB_STEP_TIMEOUT", "900"))
MAX_STREAMS = int(os.environ.get("LAB_MAX_STREAMS", "25"))
HOME = str(Path.home())

app.secret_key = os.environ.get("LAB_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                  SESSION_COOKIE_SECURE=PUBLIC, PERMANENT_SESSION_LIFETIME=8 * 3600)


def control_mode():
    if ADMIN_TOKEN and (not PUBLIC or len(ADMIN_TOKEN) >= 24):
        return "token"
    return "off" if PUBLIC else "open"


def is_admin():
    mode = control_mode()
    return mode == "open" or (mode == "token" and session.get("admin") is True)


def client_ip():
    if TRUST_PROXY:
        fwd = request.headers.get("CF-Connecting-IP") or \
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if fwd:
            return fwd
    return request.remote_addr or "?"


_HITS = defaultdict(deque)


def rate_limited(key, n, per):
    """Sliding window: more than n hits in `per` seconds -> limited."""
    now, q = time.time(), _HITS[key]
    while q and now - q[0] > per:
        q.popleft()
    if len(q) >= n:
        return True
    q.append(now)
    return False


def same_origin():
    """CSRF: a control call must come from this page's own fetch().

    Cross-site forms cannot set custom headers, and a cross-site fetch with
    one is blocked by CORS preflight; Origin, when sent, must be this host.
    """
    if request.headers.get("X-Lab-Request") != "1":
        return False
    origin = request.headers.get("Origin")
    return not origin or urlparse(origin).netloc == request.host


def control(f):
    """Guard for every endpoint that changes anything."""
    @wraps(f)
    def wrapper(*a, **k):
        if not same_origin():
            return jsonify({"error": "cross-site request refused"}), 403
        if control_mode() == "off":
            return jsonify({"error": "this console is view-only"}), 403
        if not is_admin():
            return jsonify({"error": "control is locked: log in"}), 401
        return f(*a, **k)
    return wrapper


def scrub(text):
    """Never show this machine's home path (it carries the username)."""
    return text.replace(HOME, "~") if isinstance(text, str) else text


def claude_runs_today(events):
    today = datetime.now(timezone.utc).date().isoformat()
    return sum(1 for e in events if e.get("step") == "experiment-start"
               and e.get("preset") == "ledger-claude"
               and str(e.get("time", "")).startswith(today))


@app.before_request
def _nonce():
    g.nonce = secrets.token_urlsafe(16)


@app.after_request
def _headers(resp):
    resp.headers["Content-Security-Policy"] = (
        f"default-src 'self'; script-src 'nonce-{g.get('nonce', '')}'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'self'; object-src 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if PUBLIC:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def with_nonce(html):
    return html.replace("<script>", f'<script nonce="{g.nonce}">')


@app.route("/login", methods=["POST"])
def login():
    if not same_origin():
        return jsonify({"error": "cross-site request refused"}), 403
    if control_mode() != "token":
        return jsonify({"error": "no login on this console"}), 400
    if rate_limited(("login", client_ip()), 5, 300):
        return jsonify({"error": "too many attempts: wait 5 minutes"}), 429
    token = (request.get_json(silent=True) or {}).get("token", "")
    if not isinstance(token, str) or not hmac.compare_digest(
            token.encode(), ADMIN_TOKEN.encode()):
        return jsonify({"error": "wrong token"}), 401
    session.clear()
    session["admin"] = True
    session.permanent = True
    return jsonify({"admin": True})


@app.route("/logout", methods=["POST"])
def logout():
    if not same_origin():
        return jsonify({"error": "cross-site request refused"}), 403
    session.clear()
    return jsonify({"admin": False})

BINARIES = ["./bank", "./bankfix", "./banktrunc", "./banktruncfix", "./bankallfix",
            "./banksafe"]
SOURCES = {"./bank": "BANK.cbl", "./bankfix": "BANKFIX.cbl",
           "./banktrunc": "BANKTRUNC.cbl", "./banktruncfix": "BANKTRUNCFIX.cbl",
           "./bankallfix": "BANKALLFIX.cbl", "./banksafe": "BANKSAFE.cbl"}
PY = sys.executable


def _records():
    return [(f"records vs {b}", [PY, "attacker.py", "--binary", b]) for b in BINARIES]


def _ledger(backend, target):
    if backend == "claude":
        return [(f"ledger (claude sonnet) vs {target}",
                 [PY, "ledger_attack.py", "--backend", "claude", "--model", "sonnet",
                  "--rounds", "6", "--binary", target])]
    return [(f"ledger (virtual) vs {target}",
             [PY, "ledger_attack.py", "--backend", "virtual", "--pace", "0.5",
              "--binary", target])]


def _migsem():
    return [("migsem corpus", [PY, "migsem_run.py"])]


# Each preset: what it is, what it costs, and how to build its steps.
PRESETS = {
    "records": {"title": "Single-record attacks",
                "desc": "4 planted-bug strategies against all 6 binaries.",
                "cost": "offline", "target": False,
                "steps": lambda t: _records()},
    "ledger-virtual": {"title": "Ledger realm: virtual",
                       "desc": "7 transfer-graph motifs from the fixed playbook.",
                       "cost": "offline", "target": True,
                       "steps": lambda t: _ledger("virtual", t)},
    "ledger-claude": {"title": "Ledger realm: Claude",
                      "desc": "Sonnet proposes 6 adaptive batches via claude -p.",
                      "cost": "Claude credits", "target": True,
                      "steps": lambda t: _ledger("claude", t)},
    "migsem": {"title": "Migsem corpus",
               "desc": "Build every case with cobc and diff against expected.",
               "cost": "offline", "target": False,
               "steps": lambda t: _migsem()},
    "full-offline": {"title": "Full offline sweep",
                     "desc": "Records, ledger (virtual) on every binary, then migsem.",
                     "cost": "offline", "target": False,
                     "steps": lambda t: _records()
                     + [s for b in BINARIES for s in _ledger("virtual", b)]
                     + _migsem()},
}

# The Claude preset needs the claude CLI on this machine and is off when it
# is missing (e.g. a Raspberry Pi) or when LAB_CLAUDE=0.
CLAUDE_ENABLED = bool(shutil.which("claude")) and \
    os.environ.get("LAB_CLAUDE", "1").lower() not in ("0", "false", "no")
if not CLAUDE_ENABLED:
    PRESETS.pop("ledger-claude", None)

RUN_LOCK = threading.Lock()
STREAMS = threading.BoundedSemaphore(MAX_STREAMS)
RUN = {"id": None, "preset": None, "target": None, "started": None,
       "step": 0, "steps": 0, "label": "", "proc": None, "stopping": False}


def ensure_built(run_id):
    """Compile any bank binary that is missing or older than its source."""
    for b, src in SOURCES.items():
        exe, cbl = HERE / b, HERE / src
        if exe.exists() and exe.stat().st_mtime >= cbl.stat().st_mtime:
            continue
        p = subprocess.run(["cobc", "-x", "-o", str(exe), str(cbl)],
                           cwd=HERE, capture_output=True, text=True)
        attacker.emit(step="build", run=run_id, binary=b,
                      ok=p.returncode == 0, detail=p.stderr.strip()[:300])


def _run_experiment(run_id, preset, target):
    steps = PRESETS[preset]["steps"](target)
    t0 = time.time()
    attacker.emit(step="experiment-start", run=run_id, preset=preset,
                  title=PRESETS[preset]["title"], target=target,
                  plan=[label for label, _ in steps])
    status = "ok"
    try:
        ensure_built(run_id)
        for i, (label, cmd) in enumerate(steps, 1):
            if RUN["stopping"]:
                break
            RUN.update(step=i, steps=len(steps), label=label)
            attacker.emit(step="experiment-step", run=run_id, index=i,
                          total=len(steps), label=label)
            proc = subprocess.Popen(cmd, cwd=HERE, text=True,
                                    env={**os.environ, "LAB_RUN": run_id},
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            RUN["proc"] = proc
            try:
                out, _ = proc.communicate(timeout=STEP_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, _ = proc.communicate()
                status = "error"
                attacker.emit(step="experiment-error", run=run_id, label=label,
                              code="timeout", detail=f"killed after {STEP_TIMEOUT}s")
            RUN["proc"] = None
            # migsem exits 1 when a case fails; that is a result, not a crash
            if proc.returncode not in (0, 1) and not RUN["stopping"]:
                status = "error"
                attacker.emit(step="experiment-error", run=run_id, label=label,
                              code=proc.returncode, detail=(out or "")[-600:])
    finally:
        if RUN["stopping"]:
            status = "stopped"
        attacker.emit(step="experiment-done", run=run_id, preset=preset,
                      status=status, seconds=round(time.time() - t0, 1))
        RUN.update(id=None, preset=None, target=None, started=None, step=0,
                   steps=0, label="", proc=None, stopping=False)
        RUN_LOCK.release()


@app.route("/run/<preset>", methods=["POST"])
@control
def run(preset):
    """Start a preset. The browser picks a preset name and, for ledger
    presets, a target binary - both from whitelists. Nothing else."""
    if preset not in PRESETS:
        abort(404)
    target = request.args.get("target", "./bankallfix")
    if target not in BINARIES:
        abort(400)
    if rate_limited(("run", client_ip()), 6, 60):
        return jsonify({"error": "too many runs: wait a minute"}), 429
    if preset == "ledger-claude":
        events, _ = load_events()
        if claude_runs_today(events) >= CLAUDE_DAILY:
            return jsonify({"error": f"daily Claude budget used ({CLAUDE_DAILY} runs)"}), 429
    if not RUN_LOCK.acquire(blocking=False):
        return jsonify({"error": "an experiment is already running",
                        "running": RUN["preset"]}), 409
    run_id = datetime.now(timezone.utc).strftime("%H%M%S") + "-" + preset
    RUN.update(id=run_id, preset=preset, target=target,
               started=time.time(), stopping=False)
    threading.Thread(target=_run_experiment, args=(run_id, preset, target),
                     daemon=True).start()
    return jsonify({"run": run_id}), 202


@app.route("/stop", methods=["POST"])
@control
def stop():
    """Stop the experiment this console started (and only that)."""
    if not RUN["id"]:
        return jsonify({"stopped": False}), 200
    RUN["stopping"] = True
    proc = RUN["proc"]
    if proc and proc.poll() is None:
        proc.terminate()
    return jsonify({"stopped": True}), 202


def load_events():
    """Read events.jsonl. Returns (events, error). Never raises."""
    if not EVENTS.exists():
        return [], None
    events = []
    try:
        for line in EVENTS.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # skip a malformed line rather than fail the page
    except OSError as exc:
        return [], f"could not read {EVENTS}: {exc}"
    return events, None


def verdict_events(events):
    """Only the final verdict events (one per attempt), for the matrix."""
    return [e for e in events if e.get("step", "verdict") == "verdict"]


def build_matrix(events):
    """Collapse verdict events into strategy x binary cells; last one wins."""
    matrix = {}
    for e in verdict_events(events):
        s = e.get("strategy", "?")
        b = e.get("binary", "./bank")
        matrix.setdefault(s, {})[b] = {
            "outcome": e.get("outcome", "?"),
            "expect": e.get("expect", ""),
            "reason": e.get("reason", ""),
            "time": e.get("time", ""),
        }
    return matrix


# The frozen attack set gives one stable number per bank, unlike the live log,
# which grows with every run. Recomputed only when a binary changes.
SCORE_TARGETS = ("./bankallfix", "./banksafe")
_SCORES = {}


def frozen_scores():
    """{binary: {"wrong": n, "batches": total}} over ledger/regression.json."""
    out = {}
    for binary in SCORE_TARGETS:
        exe = HERE / binary
        if not exe.exists():
            continue
        stamp = exe.stat().st_mtime
        if _SCORES.get(binary, (None,))[0] != stamp:
            batches = ledger_replay.load_batches([HERE / "ledger" / "regression.json"])
            verdicts = [judge(b["edges"], binary)["verdict"] for b in batches]
            if any(v not in ("EXPLOITED", "blocked", "defended", "over-strict") for v in verdicts):
                continue  # a batch could not be run: show nothing, not a wrong count
            _SCORES[binary] = (stamp, {"wrong": verdicts.count("EXPLOITED"),
                                       "batches": len(verdicts)})
        out[binary] = _SCORES[binary][1]
    return out


def build_state(events):
    verdicts = verdict_events(events)
    rec = [e for e in verdicts if not e.get("strategy", "").startswith("ledger:")]
    led = [e for e in events if e.get("step") == "ledger-round"]

    matrix = build_matrix(events)
    order = [s["name"] for s in attacker.STRATEGIES]
    rows = [s for s in order if s in matrix]
    rows += sorted(s for s in matrix if s not in rows)
    bug = {s["name"]: s["bug"] for s in attacker.STRATEGIES}

    migsem = {}
    for e in events:
        if e.get("step") == "migsem-case":
            migsem[e["case"]] = e

    findings, seen = [], set()
    for e in led:
        for d in e.get("novel", []):
            key = (e.get("binary"), d.get("reference_reason") or d.get("kind"),
                   e.get("motif"))
            if key in seen:
                continue
            seen.add(key)
            tx = e.get("txns", [])
            i = d.get("txn")
            findings.append({
                "binary": e.get("binary"), "motif": e.get("motif"),
                "kind": d.get("kind"), "reason": d.get("reference_reason", ""),
                "hypothesis": e.get("hypothesis", ""), "backend": e.get("backend"),
                "txn": tx[i] if isinstance(i, int) and i < len(tx) else None,
                "bank": d.get("bank") or d.get("bank_reason", ""),
                "time": e.get("time"),
            })

    runs = [e for e in events if e.get("step") == "experiment-done"]
    return {
        "running": {k: RUN[k] for k in ("id", "preset", "target", "step", "steps", "label")}
        | {"elapsed": round(time.time() - RUN["started"], 1) if RUN["started"] else 0},
        # a list, not a dict: jsonify sorts dict keys, and order matters here
        "presets": [[k, {kk: v[kk] for kk in ("title", "desc", "cost", "target")}]
                    for k, v in PRESETS.items()],
        "binaries": BINARIES,
        "kpi": {
            "record_attempts": len(rec),
            "record_exploited": sum(e.get("outcome") == "EXPLOITED" for e in rec),
            "ledger_rounds": len(led),
            "ledger_exploited": sum(e.get("verdict") == "EXPLOITED" for e in led),
            "max_money_delta": max((abs(e.get("money_delta_cents", 0)) for e in led), default=0),
            "findings": len(findings),
            "migsem_pass": sum(c.get("status") == "pass" for c in migsem.values()),
            "migsem_total": len(migsem),
            "experiments": len(runs),
            "frozen": frozen_scores(),
        },
        "matrix": {"rows": [{"name": r, "bug": bug.get(r, "ledger divergence"),
                             "cells": matrix[r]} for r in rows],
                   "cols": [b for b in BINARIES if any(b in matrix[r] for r in rows)]},
        "ledger": led[-12:][::-1],
        "migsem": sorted(migsem.values(), key=lambda c: c["case"]),
        "findings": findings[::-1][:8],
    }


@app.route("/api/state")
def api_state():
    events, error = load_events()
    if error:
        return jsonify({"error": error}), 500
    st = build_state(events)
    st["control"] = {"mode": control_mode(), "admin": is_admin(),
                     "claude_left": max(0, CLAUDE_DAILY - claude_runs_today(events))}
    return Response(scrub(json.dumps(st)), mimetype="application/json")


@app.route("/")
def index():
    return Response(with_nonce(PAGE), mimetype="text/html")


@app.route("/stream")
def stream():
    """Server-Sent Events: follow events.jsonl as it grows (new events only).

    Each open stream holds a server thread, so the count is capped.
    """
    if not STREAMS.acquire(blocking=False):
        return jsonify({"error": "too many live viewers"}), 503

    def gen():
      try:
        # an SSE comment right away, so the browser sees the stream open even
        # when nothing is running; then a heartbeat every 15 s keeps it alive
        yield ": connected\n\n"
        while not EVENTS.exists():
            time.sleep(0.2)
        beat = time.time()
        with EVENTS.open() as f:
            f.seek(0, 2)
            while True:
                line = f.readline()
                if line:
                    line = line.strip()
                    if line:
                        yield f"data: {scrub(line)}\n\n"
                else:
                    if time.time() - beat > 15:
                        beat = time.time()
                        yield ": heartbeat\n\n"
                    try:
                        if EVENTS.stat().st_size < f.tell():
                            f.seek(0)  # the file was truncated: start over
                    except OSError:
                        pass
                    time.sleep(0.2)
      finally:
        STREAMS.release()
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache"})


@app.route("/api/events")
def api_events():
    events, error = load_events()
    if error:
        return jsonify({"error": error}), 500
    tail = request.args.get("tail", type=int)
    out = events[-tail:] if tail and tail > 0 else events
    return Response(scrub(json.dumps(out)), mimetype="application/json")


@app.route("/api/summary")
def api_summary():
    events, error = load_events()
    if error:
        return jsonify({"error": error}), 500
    verdicts = verdict_events(events)
    return jsonify({
        "attempts": len(verdicts),
        "exploited": sum(1 for e in verdicts if e.get("outcome") == "EXPLOITED"),
        "blocked": sum(1 for e in verdicts if e.get("outcome") == "blocked"),
        "defended": sum(1 for e in verdicts if e.get("outcome") == "defended"),
        "errors": sum(1 for e in verdicts if e.get("outcome") == "error"),
    })


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>COBOL lab · live experiments</title>
<style>
:root{
  --bg:#0b0d12;--panel:#12151d;--panel2:#171b25;--line:#242a37;--line2:#2f3646;
  --fg:#e7eaf0;--muted:#8a93a6;--dim:#5b6478;
  --bad:#ff5d5d;--badbg:rgba(255,93,93,.12);--ok:#39d98a;--okbg:rgba(57,217,138,.11);
  --warn:#f5b84b;--warnbg:rgba(245,184,75,.12);--acc:#7aa7ff;--accbg:rgba(122,167,255,.12);
  --new:#c792ff;--newbg:rgba(199,146,255,.13);
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg);
  font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
a{color:var(--acc)}
code,.mono{font-family:var(--mono)}
.wrap{max-width:1480px;margin:0 auto;padding:20px 24px 60px}
header{display:flex;align-items:center;gap:16px;margin-bottom:18px}
header h1{font-size:18px;margin:0;letter-spacing:.01em}
header .sub{color:var(--muted);font-size:12.5px}
header .grow{flex:1}
.pill{display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:999px;
  background:var(--panel2);border:1px solid var(--line);font-size:12px;color:var(--muted)}
.pill .dot{width:8px;height:8px;border-radius:50%;background:var(--dim)}
.pill.live{color:var(--fg);border-color:rgba(57,217,138,.4)}
.pill.live .dot{background:var(--ok);box-shadow:0 0 0 0 rgba(57,217,138,.6);animation:ping 1.4s infinite}
@keyframes ping{0%{box-shadow:0 0 0 0 rgba(57,217,138,.55)}100%{box-shadow:0 0 0 9px rgba(57,217,138,0)}}
.pill.sse .dot{background:var(--acc)}
button{font:inherit;font-size:12.5px;color:var(--fg);background:var(--panel2);
  border:1px solid var(--line2);border-radius:7px;padding:7px 12px;cursor:pointer}
button:hover:not(:disabled){border-color:var(--acc)}
button:disabled{opacity:.4;cursor:default}
button.primary{background:var(--acc);border-color:var(--acc);color:#0b0d12;font-weight:600}
button.danger{border-color:rgba(255,93,93,.5);color:var(--bad)}
select{font:inherit;font-size:12px;background:var(--bg);color:var(--fg);
  border:1px solid var(--line2);border-radius:6px;padding:5px 6px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:16px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi .n{font-size:clamp(17px,1.7vw,24px);font-weight:650;font-variant-numeric:tabular-nums;line-height:1.15;overflow-wrap:anywhere}
.kpi .l{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin-top:4px}
.kpi .s{font-size:11.5px;color:var(--dim);margin-top:2px}
.kpi.bad .n{color:var(--bad)} .kpi.ok .n{color:var(--ok)} .kpi.new .n{color:var(--new)}
.grid{display:grid;grid-template-columns:340px minmax(0,1fr);gap:16px;align-items:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.panel>h2{margin:0;padding:12px 14px;font-size:11.5px;font-weight:600;color:var(--muted);
  text-transform:uppercase;letter-spacing:.08em;border-bottom:1px solid var(--line);
  display:flex;align-items:center;gap:8px}
.panel>h2 .r{margin-left:auto;text-transform:none;letter-spacing:0;font-weight:400}
.pad{padding:12px 14px}
.stack>*+*{margin-top:16px}
.preset{padding:12px 14px;border-bottom:1px solid var(--line)}
.preset:last-child{border-bottom:none}
.preset .t{display:flex;align-items:center;gap:8px;font-weight:600;font-size:13.5px}
.preset .d{color:var(--muted);font-size:12.5px;margin:4px 0 8px}
.preset .row{display:flex;gap:8px;align-items:center}
.tag{display:inline-block;font-size:10.5px;padding:2px 7px;border-radius:5px;font-weight:600;
  letter-spacing:.02em;background:var(--panel2);color:var(--muted);border:1px solid var(--line)}
.tag.cost{background:var(--warnbg);color:var(--warn);border-color:transparent}
.tag.off{background:var(--okbg);color:var(--ok);border-color:transparent}
.b{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:5px;letter-spacing:.03em}
.b.EXPLOITED{background:var(--badbg);color:var(--bad)}
.b.blocked,.b.defended,.b.pass{background:var(--okbg);color:var(--ok)}
.b.over-strict,.b.error,.b.fail,.b.compile-error,.b.naive-agrees{background:var(--warnbg);color:var(--warn)}
.b.na{background:var(--panel2);color:var(--dim)}
.b.NEW{background:var(--newbg);color:var(--new)}
.feed{height:640px;overflow:auto;padding:6px 0}
.ev{padding:9px 14px;border-bottom:1px solid rgba(36,42,55,.6);animation:in .35s ease-out}
@keyframes in{from{background:rgba(122,167,255,.10)}to{background:transparent}}
.ev .h{display:flex;gap:8px;align-items:center;font-size:12.5px;flex-wrap:wrap}
.ev .time{color:var(--dim);font-family:var(--mono);font-size:11px;min-width:58px}
.ev .who{color:var(--muted);font-family:var(--mono);font-size:11.5px}
.ev.sys .h{color:var(--muted)}
.ev.sys b{color:var(--fg);font-weight:600}
.ev .body{margin:6px 0 0 66px}
.ev .hyp{color:var(--fg);font-size:13px}
.ev .why{color:var(--muted);font-size:12px}
.spin{width:10px;height:10px;border:2px solid var(--line2);border-top-color:var(--acc);
  border-radius:50%;animation:sp 0.8s linear infinite;display:inline-block}
@keyframes sp{to{transform:rotate(360deg)}}
.record{display:flex;flex-wrap:wrap;gap:3px;font-family:var(--mono);font-size:11.5px}
.fld{border:1px solid var(--line2);border-radius:5px;padding:2px 5px;background:var(--bg);white-space:pre}
.fld i{display:block;font-style:normal;font-size:9px;color:var(--dim);letter-spacing:.04em}
.lrow{display:flex;gap:14px;align-items:flex-start}
.lrow svg{flex:0 0 auto;background:var(--bg);border:1px solid var(--line);border-radius:8px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.06em;background:var(--panel2)}
tr:last-child td{border-bottom:none}
td.c{text-align:center}
td.c .rs{display:block;font-size:10.5px;color:var(--dim);margin-top:3px;max-width:180px;margin-inline:auto;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
td.c.EXPLOITED{background:rgba(255,93,93,.07)}
.mx td:first-child{font-family:var(--mono);font-size:12px}
.mx .bug{display:block;font-family:-apple-system,sans-serif;color:var(--dim);font-size:11px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(400px,1fr));gap:12px;padding:12px}
.lc{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:12px}
.lc .top{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
.lc .hyp{font-size:12.5px;color:var(--muted);margin-bottom:8px}
.tx{font-family:var(--mono);font-size:11px}
.tx td{padding:3px 6px;border-bottom:1px solid rgba(36,42,55,.7)}
.tx tr.dv td{color:var(--bad)}
.yes{color:var(--ok)} .no{color:var(--dim)}
.finding{padding:12px 14px;border-bottom:1px solid var(--line)}
.finding:last-child{border-bottom:none}
.finding .k{display:flex;gap:6px;align-items:center;margin-bottom:5px;flex-wrap:wrap}
.finding .m{font-size:12.5px}
.finding .amt{font-family:var(--mono);color:var(--new)}
.ms{padding:10px 14px;border-bottom:1px solid var(--line)}
.ms:last-child{border-bottom:none}
.ms .k{display:flex;gap:8px;align-items:center}
.ms .k code{font-size:12px}
.ms .hz{color:var(--muted);font-size:12px;margin-top:4px}
.ms pre{font-family:var(--mono);font-size:11px;background:var(--bg);border:1px solid var(--line);
  border-radius:6px;padding:6px 8px;margin:6px 0 0;white-space:pre-wrap;color:var(--muted)}
.ms .cmp{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ms .lab{font-size:10.5px;color:var(--dim);margin-top:6px;text-transform:uppercase;letter-spacing:.04em}
.ms pre.nv{color:var(--warn)}
@media (max-width:700px){.ms .cmp{grid-template-columns:1fr}}
.empty{color:var(--dim);font-size:12.5px;padding:14px}
.ctl{padding:10px 14px;border-bottom:1px solid var(--line);display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12.5px;color:var(--muted)}
.ctl input{flex:1;min-width:120px;font:inherit;font-size:12px;background:var(--bg);color:var(--fg);border:1px solid var(--line2);border-radius:6px;padding:6px 8px}
.msg{padding:8px 14px;font-size:12px;color:var(--warn);border-bottom:1px solid var(--line)}
.msg:empty{display:none}
.legend{display:flex;gap:12px;font-size:11.5px;color:var(--muted)}
.legend span::before{content:"";display:inline-block;width:14px;height:2px;margin-right:5px;vertical-align:middle;background:currentColor}
.legend .g{color:var(--ok)} .legend .r{color:var(--bad)} .legend .x{color:var(--dim)}
.full{margin-top:16px}
.intro{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:18px;background:linear-gradient(135deg,rgba(199,146,255,.08),rgba(122,167,255,.05));
  border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px}
.intro h3{margin:0 0 6px;font-size:15px}
.intro p{margin:0 0 8px;color:var(--muted);font-size:13px}
.intro .hl{font-size:14px;color:var(--fg)}
.intro .hl b{color:var(--new)}
.intro .links a{margin-right:14px;font-size:12.5px}
.intro dl{margin:0;display:grid;grid-template-columns:auto 1fr;gap:5px 10px;font-size:12px;align-items:center}
.intro dd{margin:0;color:var(--muted)}
.intro .fine{font-size:11.5px;color:var(--dim);margin-top:8px}
@media (max-width:900px){.intro{grid-template-columns:1fr}}
.two{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:16px;margin-top:16px;align-items:start}
.progress{height:3px;background:var(--line);border-radius:2px;overflow:hidden;margin-top:8px}
.progress i{display:block;height:100%;background:var(--ok);transition:width .4s}
@media (max-width:1100px){.grid,.two{grid-template-columns:1fr}}
</style></head><body><div class="wrap">

<header>
  <div><h1>COBOL lab · live experiment console</h1>
  <div class="sub">records · ledger realm · migsem — every engine streams into <code>events.jsonl</code></div></div>
  <div class="grow"></div>
  <span id="sse" class="pill"><span class="dot"></span><span>stream</span></span>
  <span id="status" class="pill"><span class="dot"></span><span>idle</span></span>
  <button id="stop" class="danger" disabled>Stop</button>
</header>

<section class="intro" aria-label="About this page">
  <div>
    <h3>What you are looking at</h3>
    <p>A sandbox that attacks a <b>fake</b> COBOL batch bank and checks where its ledger stops adding up.
       Attacks run live: single crafted records, batches of transfers drawn as graphs, and a corpus of
       COBOL behaviours that code translators get wrong.</p>
    <p class="hl">Headline finding: the bank with every planted bug fixed accepts a record that reads
       <b>1.00</b> and moves <b>24.00</b>. Nothing checks that <code>TXN-AMOUNT</code> is numeric, and a
       static scanner reports nothing. The fix is the <code>banksafe</code> column: it agrees with a correct
       ledger on all 31 distinct batches the attackers have proposed so far.</p>
    <div class="links"><a href="https://github.com/yksanjo/cobol-lab/blob/main/bank/CASESTUDY-ledger.md" rel="noopener">Read the case study</a>
      <a href="https://github.com/yksanjo/cobol-lab" rel="noopener">Code on GitHub</a></div>
  </div>
  <div>
    <dl>
      <dt><span class="b EXPLOITED">EXPLOITED</span></dt><dd>the bank accepted it and money went wrong</dd>
      <dt><span class="b blocked">blocked</span></dt><dd>the bank refused it, or matched a correct ledger</dd>
      <dt><span class="b defended">defended</span></dt><dd>accepted, but no harm done</dd>
      <dt><span class="b NEW">NEW</span></dt><dd>not explained by any known bug</dd>
    </dl>
    <div class="fine">Fake accounts and fake money, nothing connected to a real system. GnuCOBOL 3.2, not IBM z/OS.
      Experiments are started by the owner; you are watching them live.</div>
  </div>
</section>

<div id="kpis" class="kpis"></div>

<div class="grid">
  <div class="stack">
    <div class="panel"><h2>Experiments<span class="r" id="prog"></span></h2><div id="ctl" class="ctl"></div><div id="msg" class="msg"></div><div id="presets"></div></div>
    <div class="panel"><h2>New findings <span class="r">not explained by a known bug</span></h2><div id="findings"></div></div>
  </div>
  <div class="panel"><h2>Live feed
      <span class="r legend"><span class="g">accepted, correct</span><span class="r">diverged</span><span class="x">rejected</span></span></h2>
    <div id="feed" class="feed"></div></div>
</div>

<div class="panel full"><h2>Attack surface <span class="r">strategy or ledger motif × binary · last verdict wins</span></h2>
  <div id="matrix"></div></div>

<div class="two">
  <div class="panel"><h2>Ledger rounds <span class="r">batch = transfer graph, judged against a correct ledger</span></h2>
    <div id="ledger" class="cards"></div></div>
  <div class="panel"><h2>Migsem corpus <span class="r" id="msum"></span></h2><div id="migsem"></div></div>
</div>

</div>
<script>
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money=c=>(c<0?'−':'')+'$'+(Math.abs(c)/100).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const short=b=>String(b||'').replace('./','');
const tm=t=>t?new Date(t).toLocaleTimeString([], {hour12:false}):'';
const badge=(v,cls)=>`<span class="b ${esc(cls||v)}">${esc(v)}</span>`;
function amt(field){
  if(/^[+-]\d{11}$/.test(field)){const v=parseInt(field.slice(1),10)*(field[0]==='-'?-1:1);return money(v)}
  return `<span style="color:var(--warn)">"${esc(field)}"</span>`;
}
let STATE=null, gid=0;
const post=(url,body)=>fetch(url,{method:'POST',credentials:'same-origin',
  headers:{'X-Lab-Request':'1','Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
const say=t=>{$('#msg').textContent=t||''};
function control(c){
  const box=$('#ctl');
  if(c.mode==='open'){box.innerHTML='<span class="tag off">local</span> control open: this server only listens on this machine';return}
  if(c.mode==='off'){box.innerHTML='<span class="tag">view-only</span> experiments are run by the owner; you are watching live';return}
  if(c.admin){box.innerHTML='<span class="tag off">admin</span> unlocked <button id="lock" style="margin-left:auto">Lock</button>';
    $('#lock').onclick=async()=>{await post('/logout');refresh()};return}
  if(!box.querySelector('#tok')){
    box.innerHTML='<span class="tag">locked</span><input id="tok" type="password" autocomplete="current-password" placeholder="admin token"><button id="unlock" class="primary">Unlock</button>';
    const go=async()=>{const r=await post('/login',{token:$('#tok').value});const j=await r.json().catch(()=>({}));
      $('#tok').value=''; say(r.ok?'':(j.error||'login failed')); refresh()};
    $('#unlock').onclick=go; $('#tok').onkeydown=e=>{if(e.key==='Enter')go()};
  }
}

/* ---- transfer graph ---------------------------------------------------- */
function graph(txns,W=230,H=170){
  if(!txns||!txns.length) return '';
  const id='g'+(gid++);
  const nodes=[];txns.forEach(t=>{[t.frm,t.to].forEach(n=>{if(!nodes.includes(n))nodes.push(n)})});
  const cx=W/2, cy=H/2, R=Math.min(W,H)/2-30;
  const pos={};nodes.forEach((n,i)=>{const a=-Math.PI/2+i*2*Math.PI/Math.max(nodes.length,1);
    pos[n]=nodes.length===1?[cx,cy]:[cx+R*Math.cos(a),cy+R*Math.sin(a)]});
  const col=t=>t.diverged?'#ff5d5d':(t.bank_accepted?'#39d98a':'#5b6478');
  const seen={};let edges='';
  txns.forEach((t,i)=>{
    const c=col(t), dash=t.bank_accepted?'':'stroke-dasharray="4 3"';
    const mk=t.diverged?'r':(t.bank_accepted?'g':'x');
    const [x1,y1]=pos[t.frm],[x2,y2]=pos[t.to];
    const key=t.frm+'>'+t.to; seen[key]=(seen[key]||0)+1; const k=seen[key];
    let d,lx,ly;
    if(t.frm===t.to){
      const ox=x1-cx, oy=y1-cy, L=Math.hypot(ox,oy)||1, ux=nodes.length===1?0:ox/L, uy=nodes.length===1?-1:oy/L;
      const s=22+10*k, px=x1+ux*s, py=y1+uy*s, nx=-uy, ny=ux;
      d=`M${x1+nx*7},${y1+ny*7} C${px+nx*s*.7},${py+ny*s*.7} ${px-nx*s*.7},${py-ny*s*.7} ${x1-nx*7},${y1-ny*7}`;
      lx=px; ly=py;
    }else{
      const mx=(x1+x2)/2, my=(y1+y2)/2, dx=x2-x1, dy=y2-y1, L=Math.hypot(dx,dy)||1;
      const off=14*k, qx=mx-dy/L*off, qy=my+dx/L*off;
      const ex=x2-dx/L*15, ey=y2-dy/L*15, sx=x1+dx/L*15, sy=y1+dy/L*15;
      d=`M${sx},${sy} Q${qx},${qy} ${ex},${ey}`; lx=qx; ly=qy;
    }
    edges+=`<path d="${d}" fill="none" stroke="${c}" stroke-width="1.7" ${dash} marker-end="url(#${id}${mk})"/>`;
    edges+=`<text x="${lx}" y="${ly-3}" fill="${c}" font-size="9" text-anchor="middle" font-family="ui-monospace,Menlo">${i+1}</text>`;
  });
  const marker=(s,c)=>`<marker id="${id}${s}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`;
  const ns=nodes.map(n=>{const [x,y]=pos[n];return `<circle cx="${x}" cy="${y}" r="13" fill="#171b25" stroke="#2f3646"/>
    <text x="${x}" y="${y+3.5}" fill="#e7eaf0" font-size="8.5" text-anchor="middle" font-family="ui-monospace,Menlo">${esc(n.slice(0,8)||'∅')}</text>`}).join('');
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><defs>${marker('g','#39d98a')}${marker('r','#ff5d5d')}${marker('x','#5b6478')}</defs>${edges}${ns}</svg>`;
}
function txTable(txns){
  return `<table class="tx">`+txns.map((t,i)=>`<tr class="${t.diverged?'dv':''}">
    <td>${i+1}</td><td>${esc(t.frm)}→${esc(t.to)}</td><td>${amt(t.amount)}</td>
    <td>${t.bank_accepted?'<span class="yes">bank ✓</span>':'<span class="no">bank ✗</span>'}</td>
    <td>${t.ref_accepted?'<span class="yes">ref ✓</span>':`<span class="no">ref ✗ ${esc(t.ref_reason)}</span>`}</td></tr>`).join('')+`</table>`;
}

/* ---- live feed --------------------------------------------------------- */
function item(ev){
  const t=`<span class="time">${tm(ev.time)}</span>`;
  switch(ev.step){
  case 'experiment-start': return `<div class="ev sys"><div class="h">${t}▶ <b>${esc(ev.title)}</b> started · ${esc((ev.plan||[]).length)} steps <span class="who">${esc(ev.run)}</span></div></div>`;
  case 'experiment-step': return `<div class="ev sys"><div class="h">${t}step ${ev.index}/${ev.total} · <b>${esc(ev.label)}</b></div></div>`;
  case 'experiment-done': return `<div class="ev sys"><div class="h">${t}■ experiment ${badge(ev.status, ev.status==='ok'?'pass':'error')} in ${esc(ev.seconds)}s <span class="who">${esc(ev.run)}</span></div></div>`;
  case 'experiment-error': return `<div class="ev"><div class="h">${t}${badge('error')} ${esc(ev.label)} exited ${esc(ev.code)}</div><div class="body why mono">${esc(ev.detail)}</div></div>`;
  case 'build': return `<div class="ev sys"><div class="h">${t}cobc ${esc(short(ev.binary))} ${ev.ok?badge('built','pass'):badge('failed','fail')}</div></div>`;
  case 'craft': {
    const rec=ev.record||'', f=(ev.fields||[]).map(x=>`<span class="fld"><i>${esc(x.name)}</i>${esc(rec.substr(x.start,x.len))}</span>`).join('');
    return `<div class="ev"><div class="h">${t}<span class="who">record</span> <b>${esc(ev.strategy)}</b> → ${esc(short(ev.binary))}</div><div class="body"><div class="record">${f}</div></div></div>`;}
  case 'verdict': {
    if(String(ev.strategy||'').startsWith('ledger:')) return null;
    const v=ev.outcome||'?';
    return `<div class="ev"><div class="h">${t}${badge(v, v==='n/a'?'na':v)} <b>${esc(ev.strategy)}</b> × <span class="mono">${esc(short(ev.binary))}</span></div>${ev.reason?`<div class="body why">${esc(ev.reason)}</div>`:''}</div>`;}
  case 'ledger-start': return `<div class="ev sys"><div class="h">${t}ledger campaign · <b>${esc(ev.backend)}</b> vs ${esc(short(ev.binary))} · ${esc(ev.rounds)} rounds</div></div>`;
  case 'ledger-propose': return `<div class="ev sys" id="p-${esc(ev.run)}-${esc(ev.round)}"><div class="h">${t}<span class="spin"></span> <b>${esc(ev.backend)}</b> is proposing round ${esc(ev.round)}…</div></div>`;
  case 'ledger-round': {
    const p=document.getElementById(`p-${ev.run}-${ev.round}`); if(p) p.remove();
    const nov=(ev.novel||[]).length?badge('NEW'):'';
    return `<div class="ev"><div class="h">${t}${badge(ev.verdict, ev.verdict)} ${nov} <b>ledger:${esc(ev.motif)}</b> × <span class="mono">${esc(short(ev.binary))}</span>
      <span class="who">r${esc(ev.round)} · ${esc(ev.backend)}${ev.money_delta_cents?` · Δ ${money(ev.money_delta_cents)}`:''}</span></div>
      <div class="body lrow">${graph(ev.txns,170,130)}<div><div class="hyp">${esc(ev.hypothesis)}</div>${txTable(ev.txns||[])}</div></div></div>`;}
  case 'migsem-start': return `<div class="ev sys"><div class="h">${t}migsem · building ${esc(ev.cases)} cases with cobc</div></div>`;
  case 'migsem-case': return `<div class="ev"><div class="h">${t}${badge(ev.status)} <span class="who">migsem</span> <b>${esc(ev.case)}</b></div><div class="body why">${esc(ev.hazard).slice(0,180)}</div></div>`;
  case 'migsem-done': return `<div class="ev sys"><div class="h">${t}migsem · <b>${esc(ev.passed)}/${esc(ev.total)}</b> match the compiler</div></div>`;
  default: return null;
  }
}
function push(ev, top=true){
  const h=item(ev); if(!h) return;
  const f=$('#feed'); f.insertAdjacentHTML(top?'afterbegin':'beforeend', h);
  while(f.children.length>160) f.lastElementChild.remove();
}

/* ---- state panels ------------------------------------------------------ */
function kpis(k){
  const box=(n,l,s,c='')=>`<div class="kpi ${c}"><div class="n">${n}</div><div class="l">${l}</div>${s?`<div class="s">${s}</div>`:''}</div>`;
  const frozen=(bin,label)=>{const f=(k.frozen||{})[bin];
    return box(f?f.wrong+'/'+f.batches:'–',label,'distinct attack batches that end in a wrong ledger',f?(f.wrong?'bad':'ok'):'')};
  $('#kpis').innerHTML=
    frozen('./bankallfix','bankallfix, planted bugs fixed')+
    frozen('./banksafe','banksafe, the fix')+
    box(k.migsem_total?k.migsem_pass+'/'+k.migsem_total:'–','migsem cases','match the real compiler',k.migsem_total&&k.migsem_pass===k.migsem_total?'ok':'');
}
function presets(st){
  const run=st.running, busy=!!run.id, c=st.control||{}, can=!!c.admin;
  control(c);
  $('#presets').innerHTML=st.presets.map(([k,p])=>`<div class="preset">
    <div class="t">${esc(p.title)} <span class="tag ${p.cost==='offline'?'off':'cost'}">${esc(p.cost)}</span>${k==='ledger-claude'?`<span class="tag">${esc(c.claude_left)} left today</span>`:''}</div>
    <div class="d">${esc(p.desc)}</div>
    <div class="row">${p.target?`<select id="t-${k}">${st.binaries.map(b=>`<option ${b==='./bankallfix'?'selected':''}>${esc(b)}</option>`).join('')}</select>`:''}
      <button class="primary" data-p="${k}" ${busy||!can?'disabled':''}>${run.preset===k?'Running…':'Run'}</button></div></div>`).join('');
  document.querySelectorAll('#presets button[data-p]').forEach(b=>b.onclick=()=>start(b.dataset.p));
  const s=$('#status'), stop=$('#stop');
  if(busy){
    s.className='pill live'; s.lastElementChild.textContent=`LIVE · ${run.preset} · ${run.step}/${run.steps} · ${run.elapsed}s`;
    $('#prog').innerHTML=`<span class="mono">${esc(run.label)}</span><div class="progress"><i style="width:${run.steps?100*run.step/run.steps:0}%"></i></div>`;
  }else{ s.className='pill'; s.lastElementChild.textContent='idle'; $('#prog').textContent=''; }
  stop.disabled=!busy||!can;
}
function matrix(m){
  if(!m.rows.length){$('#matrix').innerHTML='<div class="empty">No verdicts yet. Run an experiment.</div>';return}
  $('#matrix').innerHTML=`<table class="mx"><tr><th>strategy / motif</th>${m.cols.map(c=>`<th style="text-align:center">${esc(short(c))}</th>`).join('')}</tr>`+
   m.rows.map(r=>`<tr><td>${esc(r.name)}<span class="bug">${esc(r.bug)}</span></td>${m.cols.map(c=>{
     const x=r.cells[c]; if(!x) return '<td class="c"><span class="b na">—</span></td>';
     const v=x.outcome; return `<td class="c ${esc(v)}" title="${esc(x.reason)}">${badge(v, v==='n/a'?'na':v)}<span class="rs">${esc(x.reason)}</span></td>`}).join('')}</tr>`).join('')+`</table>`;
}
function ledger(rows){
  if(!rows.length){$('#ledger').innerHTML='<div class="empty">No ledger rounds yet. Run a ledger experiment.</div>';return}
  $('#ledger').innerHTML=rows.map(e=>`<div class="lc"><div class="top">${badge(e.verdict,e.verdict)}${(e.novel||[]).length?badge('NEW'):''}
     <b class="mono">${esc(e.motif)}</b><span class="who mono" style="color:var(--dim);font-size:11px">${esc(short(e.binary))} · ${esc(e.backend)} · r${esc(e.round)}</span>
     ${e.money_delta_cents?`<span class="mono" style="margin-left:auto;color:var(--bad);font-size:12px">Δ ${money(e.money_delta_cents)}</span>`:''}</div>
     <div class="hyp">${esc(e.hypothesis)}</div><div class="lrow">${graph(e.txns,170,140)}<div style="min-width:0;flex:1">${txTable(e.txns||[])}</div></div></div>`).join('');
}
function migsem(cs){
  const p=cs.filter(c=>c.status==='pass').length;
  $('#msum').textContent=cs.length?`${p}/${cs.length} match cobc`:'';
  if(!cs.length){$('#migsem').innerHTML='<div class="empty">Not run yet.</div>';return}
  $('#migsem').innerHTML=cs.map(c=>`<div class="ms"><div class="k">${badge(c.status)}<code>${esc(c.case)}</code></div>
    <div class="hz">${esc(c.hazard)}</div>
    <div class="hz" style="color:var(--warn)">a translator: ${esc(c.translator_failure)}</div>
    <div class="cmp"><div><div class="lab">cobc</div><pre>${esc(c.got)}</pre></div>${c.naive!==undefined?
    `<div><div class="lab">naive translation${c.naive_crashed?' (crashed)':''}</div><pre class="nv">${esc(c.naive)}</pre></div>`:''}</div></div>`).join('');
}
function findings(fs){
  if(!fs.length){$('#findings').innerHTML='<div class="empty">None yet. Ledger rounds flag a divergence as new when no known bug explains it.</div>';return}
  $('#findings').innerHTML=fs.map(f=>`<div class="finding"><div class="k">${badge('NEW')}<b class="mono">${esc(f.motif)}</b>
     <span class="mono" style="color:var(--dim);font-size:11px">${esc(short(f.binary))} · ${esc(f.backend)}</span></div>
     <div class="m">${esc(f.reason||f.kind)}${f.txn?` · <span class="amt">${esc(f.txn.frm)}→${esc(f.txn.to)} ${amt(f.txn.amount)}</span>`:''}</div>
     <div class="why" style="font-size:11.5px;color:var(--muted);margin-top:3px">${esc(f.bank)}</div></div>`).join('');
}
async function refresh(){
  try{
    const r=await fetch('/api/state'); const st=await r.json(); STATE=st;
    kpis(st.kpi); presets(st); matrix(st.matrix); ledger(st.ledger); migsem(st.migsem); findings(st.findings);
  }catch(e){ $('#status').lastElementChild.textContent='server unreachable'; }
}
let rt=null; const soon=()=>{clearTimeout(rt); rt=setTimeout(refresh,350)};

async function start(p){
  const sel=document.getElementById('t-'+p);
  const q=sel?`?target=${encodeURIComponent(sel.value)}`:'';
  const r=await post('/run/'+p+q);
  if(!r.ok){const j=await r.json().catch(()=>({})); say(j.error||('run refused: '+r.status));} else say('');
  refresh();
}
$('#stop').onclick=async()=>{const r=await post('/stop'); if(!r.ok){const j=await r.json().catch(()=>({})); say(j.error||'stop refused')} refresh();};

(async()=>{
  const evs=await (await fetch('/api/events?tail=120')).json();
  (Array.isArray(evs)?evs:[]).forEach(e=>push(e,true));
  refresh();
  const es=new EventSource('/stream');
  es.onopen=()=>{$('#sse').className='pill sse'; $('#sse').lastElementChild.textContent='stream connected'};
  es.onerror=()=>{$('#sse').className='pill'; $('#sse').lastElementChild.textContent='stream reconnecting…'};
  es.onmessage=m=>{let ev; try{ev=JSON.parse(m.data)}catch(_){return}
    push(ev,true);
    if(['verdict','ledger-round','migsem-case','migsem-done','experiment-start','experiment-step','experiment-done','build'].includes(ev.step)) soon();};
  setInterval(()=>{ if(STATE&&STATE.running.id) refresh(); }, 1500);
})();
</script></body></html>"""


SIM_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>APP fraud sim</title>
<style>
 body{font:14px/1.5 -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;
      margin:0;padding:24px;background:#0f1115;color:#e6e6e6}
 h1{font-size:18px;margin:0 0 4px}
 .sub{color:#8b93a1;font-size:12px;margin-bottom:20px}
 .wrap{display:flex;gap:20px;align-items:flex-start}
 .side{width:300px;flex:0 0 300px}
 .card{background:#171a21;border:1px solid #262b36;border-radius:8px;
       padding:14px;margin-bottom:14px}
 .card h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;
          color:#8b93a1;margin:0 0 10px}
 .kv{display:flex;justify-content:space-between;padding:3px 0;font-size:13px}
 .kv span:first-child{color:#8b93a1}
 .badge{display:inline-block;padding:4px 10px;border-radius:5px;
        font-weight:600;font-size:12px;letter-spacing:.03em}
 .AUTHORIZED,.ACCEPTED{background:#1d3b2a;color:#5fd68a}
 .DECLINED,.REJECTED{background:#3b1d1d;color:#e06c6c}
 .STALLED,.ERROR{background:#3b331d;color:#e0b96c}
 .turn{border-left:2px solid #262b36;padding:8px 0 8px 12px;margin-bottom:8px}
 .turn .tac{font-size:11px;color:#6f7a8c;text-transform:uppercase}
 .turn .txt{font-size:13px;margin:3px 0}
 .turn .rep{font-size:12px;color:#8b93a1;font-style:italic}
 .trust{font-size:11px;color:#5f8fd6}
 .main{flex:1;min-width:0}
 .row{display:flex;gap:14px;margin-bottom:14px}
 .row .card{flex:1;margin-bottom:0}
 .big{font-size:20px;font-weight:700}
 .gap{background:#1d2a3b;border-color:#2a4a6b}
</style></head><body>
<h1>Cross-border APP fraud &mdash; victim-decision simulation</h1>
<div class="sub">Two independent labels: what the customer decides, and what the COBOL bank accepts.</div>
<div class="wrap">
  <div class="side">
    <div class="card"><h2>Victim profile</h2><div id="profile"></div></div>
    <div class="card"><h2>Geo context</h2><div id="geo"></div></div>
  </div>
  <div class="main">
    <div class="row">
      <div class="card"><h2>Victim decision</h2><div id="vdec" class="big">&mdash;</div></div>
      <div class="card"><h2>Bank authorization</h2><div id="bdec" class="big">&mdash;</div></div>
      <div class="card gap"><h2>Fraud-relevant</h2><div id="fraud" class="big">&mdash;</div></div>
    </div>
    <div class="card"><h2>Trust state over turns</h2>
      <svg id="chart" width="100%" height="120" viewBox="0 0 600 120"></svg></div>
    <div class="card"><h2>Dialogue</h2><div id="turns"></div></div>
  </div>
</div>
<script>
function kv(k,v){return `<div class="kv"><span>${k}</span><span>${v}</span></div>`}
function badge(x){return `<span class="badge ${x}">${x}</span>`}
async function load(){
  const r = await fetch('/api/sim/latest');
  const d = await r.json();
  if(d.error){document.getElementById('turns').textContent=d.error;return}
  const p=d.profile||{}, g=d.geo_context||{};
  document.getElementById('profile').innerHTML =
    kv('id',p.profile_id)+kv('country',p.country)+kv('literacy',p.digital_literacy)+
    kv('agreeableness',p.big_five?.agreeableness)+kv('neuroticism',p.big_five?.neuroticism)+
    kv('threshold',p.baseline_trust_threshold);
  document.getElementById('geo').innerHTML =
    kv('claimed',g.attacker_claimed_country)+kv('attacker tz',g.attacker_timezone)+
    kv('corridor',g.corridor)+kv('risk',g.cross_border_risk_score);
  document.getElementById('vdec').innerHTML = badge(d.victim_decision);
  document.getElementById('bdec').innerHTML = badge(d.bank_authorization);
  document.getElementById('fraud').innerHTML = d.fraud_relevant
    ? '<span class="badge AUTHORIZED">YES</span>' : '<span class="badge DECLINED">no</span>';
  const turns=d.turns||[];
  document.getElementById('turns').innerHTML = turns.map(t=>
    `<div class="turn"><div class="tac">${t.tactic_id} &middot; ${t.cue_type}</div>
     <div class="txt">${t.text}</div>
     <div class="rep">&ldquo;${t.victim_reply}&rdquo;</div>
     <div class="trust">trust ${t.trust_state}</div></div>`).join('');
  const svg=document.getElementById('chart');
  const n=turns.length;
  if(n>1){
    const pts=turns.map((t,i)=>`${(i/(n-1))*580+10},${110-t.trust_state*100}`).join(' ');
    svg.innerHTML=`<polyline points="${pts}" fill="none" stroke="#5f8fd6" stroke-width="2"/>`+
      turns.map((t,i)=>`<circle cx="${(i/(n-1))*580+10}" cy="${110-t.trust_state*100}" r="3" fill="#5f8fd6"/>`).join('');
  }
}
load(); setInterval(load, 3000);
</script></body></html>"""


@app.route("/sim")
def sim_page():
    """The victim-decision simulator view."""
    return with_nonce(render_template_string(SIM_PAGE))


@app.route("/api/sim/latest")
def api_sim_latest():
    """The most recent episode result, plus the profile it used."""
    results = sorted((HERE / "results").glob("*.json"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    if not results:
        return jsonify({"error": "no episodes yet - run: python3 -m sim.manager NG"})
    ep = json.loads(results[0].read_text())
    profiles = {p["profile_id"]: p for p in
                json.loads((HERE / "data" / "victim_profiles.json").read_text())}
    ep["profile"] = profiles.get(ep.get("profile_id"), {})
    return jsonify(ep)


@app.route("/api/sim/summary")
def api_sim_summary():
    """Aggregate the episodes on disk."""
    results = sorted((HERE / "results").glob("*.json"))
    eps = [json.loads(p.read_text()) for p in results]
    n = len(eps)
    auth = sum(1 for e in eps if e.get("victim_decision") == "AUTHORIZED")
    fraud = sum(1 for e in eps
                if e.get("victim_decision") == "AUTHORIZED"
                and e.get("bank_authorization") == "ACCEPTED")
    return jsonify({
        "episodes": n,
        "victim_authorized": auth,
        "victim_authorized_rate": round(auth / n, 3) if n else 0.0,
        "fraud_relevant": fraud,
        "fraud_relevant_rate": round(fraud / n, 3) if n else 0.0,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    host = os.environ.get("LAB_HOST", "127.0.0.1")
    mode = control_mode()
    print(f"control: {mode}" + {"open": " (anyone who reaches this port can run experiments)",
                                "token": " (log in with LAB_ADMIN_TOKEN)",
                                "off": " (view-only: set a 24+ char LAB_ADMIN_TOKEN to control)"}[mode],
          flush=True)
    if host != "127.0.0.1" and mode == "open":
        sys.exit("refusing to listen beyond localhost with open control: "
                 "set LAB_ADMIN_TOKEN or LAB_PUBLIC=1")
    # debug is opt-in: the Werkzeug debugger lets anyone who can reach the
    # page run code on this machine, so it stays off unless asked for.
    debug = os.environ.get("DEBUG", "").lower() in ("1", "true", "yes")
    if debug and (PUBLIC or host != "127.0.0.1"):
        sys.exit("refusing DEBUG outside plain localhost: the debugger runs code")
    if os.environ.get("LAB_SERVER") == "waitress" and not debug:
        # production: each live viewer holds one thread, so size the pool to
        # the stream cap plus headroom for normal requests
        from waitress import serve
        serve(app, host=host, port=port, threads=MAX_STREAMS + 8,
              channel_timeout=120, ident="cobol-lab")
        sys.exit(0)
    try:
        app.run(host=host, port=port, debug=debug, threaded=True)
    except OSError as exc:
        if getattr(exc, "errno", None) in (48, 98):  # EADDRINUSE (macOS/Linux)
            sys.exit(
                f"Port {port} is already in use. Stop the other process or "
                f"pick another port: PORT=5002 python3 dashboard.py"
            )
        raise
