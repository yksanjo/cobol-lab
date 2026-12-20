#!/usr/bin/env python3
"""Dashboard for the COBOL bank lab.

Reads events.jsonl (written by attacker.py) and renders the attack results
as a strategy x binary matrix: rows are attack strategies, columns are the
bank binaries, cells are EXPLOITED / defended / blocked / n/a.

  EXPLOITED  the bank accepted and the harm happened
  defended   the bank accepted but the harm did not happen (e.g. the note
             came back untruncated) - not a REJECTED, so not "blocked"
  blocked    the bank really REJECTED the transaction
  n/a        the record layout did not match the binary

It also streams events live: a Run button starts attacker.py, and the page
follows events.jsonl as it grows via Server-Sent Events, so you can watch
each attempt (craft -> run -> result -> verdict) as it happens.

Run: python3 dashboard.py  ->  http://127.0.0.1:5001/
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from flask import Flask, Response, jsonify, render_template_string

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"

app = Flask(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>bank lab</title>
<style>
 :root{--bg:#fafafa;--fg:#1a1a1a;--line:#e2e2e2;--muted:#6b7280;
       --bad:#b91c1c;--badbg:#fee2e2;--ok:#14532d;--okbg:#dcfce7;
       --none:#f3f4f6;--accent:#2563eb}
 *{box-sizing:border-box}
 body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:0;
      padding:2rem;color:var(--fg);background:var(--bg)}
 h1{font-size:1.4rem;margin:0 0 .25rem}
 h2{font-size:1rem;margin:2rem 0 .5rem;color:var(--muted);
    text-transform:uppercase;letter-spacing:.05em}
 .meta{color:var(--muted);font-size:13px;margin:0 0 1.5rem}
 .meta a{color:inherit}
 .cards{display:flex;gap:1rem;flex-wrap:wrap;margin-bottom:1.5rem}
 .card{background:#fff;border:1px solid var(--line);border-radius:8px;
       padding:.75rem 1.1rem;min-width:110px}
 .card .n{font-size:1.6rem;font-weight:600;line-height:1.1}
 .card .l{font-size:11px;color:var(--muted);text-transform:uppercase;
          letter-spacing:.05em}
 .card.bad .n{color:var(--bad)}
 .card.ok .n{color:var(--ok)}
 table{border-collapse:separate;border-spacing:0;width:100%;
       font-size:13px;background:#fff;border:1px solid var(--line);
       border-radius:8px;overflow:hidden}
 th,td{padding:.55rem .7rem;text-align:left;border-bottom:1px solid var(--line)}
 th{background:#f4f4f5;font-weight:600;font-size:12px}
 tr:last-child td{border-bottom:none}
 td.cell{text-align:center;font-weight:600;font-size:12px}
 td.cell.bad{background:var(--badbg);color:var(--bad)}
 td.cell.ok{background:var(--okbg);color:var(--ok)}
 td.cell.none{background:var(--none);color:#9ca3af;font-weight:400}
 td.cell.pulse{animation:pulse .6s ease-out}
 @keyframes pulse{0%{box-shadow:0 0 0 0 var(--accent)}100%{box-shadow:0 0 0 8px transparent}}
 .bug{color:var(--muted);font-size:12px}
 .reason{font-weight:400;font-size:10px;color:var(--muted);margin-top:2px}
 .err{background:#fee;border:1px solid #c66;padding:1rem;border-radius:6px}
 .warn{background:#fef3c7;border:1px solid #d97706;padding:.6rem .8rem;
       border-radius:6px;margin-bottom:1rem;color:#78350f}
 details{margin-top:.4rem}
 summary{cursor:pointer;color:var(--muted);font-size:12px}
 pre{margin:.4rem 0 0;font-size:11px;white-space:pre-wrap;
     background:#f8f8f8;border:1px solid var(--line);border-radius:4px;
     padding:.5rem}
 .toolbar{display:flex;gap:.6rem;align-items:center;margin-bottom:1rem}
 button{font:inherit;font-size:13px;padding:.5rem .9rem;border-radius:6px;
        border:1px solid var(--line);background:#fff;cursor:pointer}
 button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
 button:disabled{opacity:.5;cursor:default}
 .live{font-size:12px;color:var(--muted)}
 .live.on{color:var(--ok)}
 .record{font-family:ui-monospace,Menlo,monospace;font-size:12px;
         display:flex;flex-wrap:wrap;gap:2px;margin:.4rem 0}
 .field{border:1px solid var(--line);border-radius:4px;padding:2px 4px;
        background:#fff;white-space:pre}
 .field .lbl{display:block;font-size:9px;color:var(--muted);
             text-transform:uppercase;letter-spacing:.03em}
 .field .val{display:block}
 .field.over{border-color:var(--bad);background:var(--badbg)}
 .field.under{border-color:#d97706;background:#fef3c7}
 .step{font-size:12px;color:var(--muted);margin:.2rem 0}
 .step b{color:var(--fg)}
 .delta{font-family:ui-monospace,Menlo,monospace;font-size:12px}
 .delta .up{color:var(--bad)}
 .delta .down{color:var(--ok)}
</style></head><body>
<h1>COBOL bank lab</h1>
<p class="meta">events: <code>{{ events_path }}</code>
 &middot; <a href="/api/events">raw JSON</a>
 &middot; <a href="/api/summary">summary</a></p>

<div class="toolbar">
  <button id="run" class="primary">Run attacks</button>
  <span id="live" class="live">idle</span>
</div>

<div id="liveview"></div>

{% if error %}
  <div class="err"><strong>Error:</strong> {{ error }}</div>
{% elif not rows %}
  <div class="warn">No events recorded. Click <b>Run attacks</b> or run
  <code>python3 attacker.py</code>.</div>
{% else %}
  <div class="cards">
    <div class="card"><div class="n">{{ rows|length }}</div><div class="l">attempts</div></div>
    <div class="card bad"><div class="n">{{ exploited }}</div><div class="l">exploited</div></div>
    <div class="card ok"><div class="n">{{ blocked }}</div><div class="l">blocked</div></div>
    <div class="card ok"><div class="n">{{ defended }}</div><div class="l">defended</div></div>
    <div class="card"><div class="n">{{ strategies|length }}</div><div class="l">strategies</div></div>
  </div>

  <h2>Strategy &times; binary</h2>
  <table><thead><tr>
    <th>Strategy</th><th>Planted bug</th>
    {% for b in binaries %}<th>{{ b }}</th>{% endfor %}
  </tr></thead><tbody>
  {% for s in strategies %}
    <tr>
      <td><strong>{{ s.name }}</strong></td>
      <td class="bug">{{ s.bug }}</td>
      {% for b in binaries %}
        {% set c = matrix[s.name][b] %}
        {% if c %}
          {% if c.outcome == 'EXPLOITED' %}
            {% set cls = 'bad' %}
          {% elif c.outcome == 'blocked' %}
            {% set cls = 'ok' %}
          {% elif c.outcome == 'defended' %}
            {% set cls = 'ok' %}
          {% else %}
            {% set cls = 'none' %}
          {% endif %}
          <td class="cell {{ cls }}" id="cell-{{ s.name }}-{{ b }}"
              title="{{ c.expect }}{% if c.reason %} — {{ c.reason }}{% endif %}">
            {{ c.outcome }}{% if c.reason %}<div class="reason">{{ c.reason }}</div>{% endif %}
          </td>
        {% else %}
          <td class="cell none" id="cell-{{ s.name }}-{{ b }}">&mdash;</td>
        {% endif %}
      {% endfor %}
    </tr>
  {% endfor %}
  </tbody></table>

  <h2>Attempts</h2>
  <table><thead><tr>
    <th>Strategy</th><th>Binary</th><th>Outcome</th><th>Bank output</th>
  </tr></thead><tbody>
  {% for r in rows %}
    <tr>
      <td>{{ r.strategy }}</td>
      <td><code>{{ r.binary }}</code></td>
      <td class="cell {{ 'bad' if r.outcome == 'EXPLOITED' else ('ok' if r.outcome in ('blocked', 'defended') else 'none') }}"
          style="text-align:left">{{ r.outcome }}{% if r.reason %}<div class="reason">{{ r.reason }}</div>{% endif %}</td>
      <td><details><summary>output</summary><pre>{{ r.results }}</pre></details></td>
    </tr>
  {% endfor %}
  </tbody></table>
{% endif %}

<script>
const liveview = document.getElementById('liveview');
const liveEl = document.getElementById('live');
const runBtn = document.getElementById('run');

function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}

// draw the raw record with one box per fixed-width field
function renderRecord(ev){
  const rec = ev.record || '';
  const fields = ev.fields || [];
  let html = '<div class="step"><b>craft</b> ' + esc(ev.strategy) +
             ' &rarr; ' + esc(ev.binary) + ' &middot; ' +
             rec.length + ' chars (expects ' + ev.expected_len + ')</div>';
  html += '<div class="record">';
  for (const f of fields){
    const val = rec.slice(f.start, f.start + f.len);
    let cls = 'field';
    if (val.length > f.len) cls += ' over';
    else if (val.length < f.len) cls += ' under';
    html += '<span class="' + cls + '"><span class="lbl">' + esc(f.name) +
            '</span><span class="val">' + esc(val) + '</span></span>';
  }
  html += '</div>';
  return html;
}

function renderChanges(changes){
  if (!changes || !changes.length) return '';
  let html = '<div class="delta">';
  for (const c of changes){
    const sign = c.delta > 0 ? '+' : '';
    const cls = c.delta > 0 ? 'up' : 'down';
    html += esc(c.account) + ': ' + c.before + ' &rarr; ' + c.after +
            ' <span class="' + cls + '">(' + sign + c.delta + ')</span><br>';
  }
  html += '</div>';
  return html;
}

function pulseCell(strategy, binary){
  const el = document.getElementById('cell-' + strategy + '-' + binary);
  if (!el) return;
  el.classList.remove('pulse');
  void el.offsetWidth;
  el.classList.add('pulse');
}

function handle(ev){
  if (ev.step === 'craft'){
    liveview.innerHTML = renderRecord(ev);
  } else if (ev.step === 'run'){
    liveview.innerHTML += '<div class="step"><b>run</b> ' + esc(ev.binary) + '</div>';
    pulseCell(ev.strategy, ev.binary);
  } else if (ev.step === 'result'){
    liveview.innerHTML += '<div class="step"><b>result</b></div>' +
      renderChanges(ev.changes);
  } else if (ev.step === 'verdict'){
    const cls = ev.outcome === 'EXPLOITED' ? 'bad' :
                ((ev.outcome === 'blocked' || ev.outcome === 'defended') ? 'ok' : 'none');
    liveview.innerHTML += '<div class="step"><b>verdict</b> ' +
      '<span class="cell ' + cls + '" style="padding:1px 6px;border-radius:4px">' +
      esc(ev.outcome) + '</span> ' + esc(ev.reason || '') + '</div>';
    const el = document.getElementById('cell-' + ev.strategy + '-' + ev.binary);
    if (el){
      el.className = 'cell ' + cls;
      el.innerHTML = esc(ev.outcome) +
        (ev.reason ? '<div class="reason">' + esc(ev.reason) + '</div>' : '');
    }
  }
}

// follow events.jsonl as it grows
const es = new EventSource('/stream');
es.onmessage = e => {
  try { handle(JSON.parse(e.data)); } catch (err) {}
};
es.onopen = () => { liveEl.textContent = 'live'; liveEl.classList.add('on'); };
es.onerror = () => { liveEl.textContent = 'disconnected'; liveEl.classList.remove('on'); };

runBtn.onclick = async () => {
  runBtn.disabled = true;
  liveEl.textContent = 'running...';
  liveview.innerHTML = '';
  await fetch('/run', {method: 'POST'});
  setTimeout(() => { runBtn.disabled = false; }, 1500);
};
</script>
</body></html>"""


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
    """Collapse verdict events into strategy x binary cells.

    A strategy can be run more than once against the same binary; the last
    event wins, so a re-run after a fix shows the new verdict.
    """
    matrix = {}
    for e in verdict_events(events):
        s = e.get("strategy", "?")
        b = e.get("binary", "./bank")
        matrix.setdefault(s, {})[b] = {
            "outcome": e.get("outcome", "?"),
            "expect": e.get("expect", ""),
            "reason": e.get("reason", ""),
        }
    return matrix


@app.route("/")
def index():
    events, error = load_events()
    verdicts = verdict_events(events)
    rows = []
    for e in verdicts:
        rows.append({
            "strategy": e.get("strategy", "?"),
            "bug": e.get("bug", ""),
            "binary": e.get("binary", "./bank"),
            "outcome": e.get("outcome", "?"),
            "reason": e.get("reason", ""),
            "results": "\n".join(e.get("results", [])) or e.get("detail", ""),
        })
    exploited = sum(1 for r in rows if r["outcome"] == "EXPLOITED")
    blocked = sum(1 for r in rows if r["outcome"] == "blocked")
    defended = sum(1 for r in rows if r["outcome"] == "defended")

    matrix = build_matrix(events)
    # stable order: strategies in first-seen order, binaries sorted
    strategies = []
    seen = set()
    for e in verdicts:
        s = e.get("strategy", "?")
        if s not in seen:
            seen.add(s)
            strategies.append({"name": s, "bug": e.get("bug", "")})
    binaries = sorted({e.get("binary", "./bank") for e in verdicts})

    return render_template_string(
        PAGE, events_path=str(EVENTS), error=error, rows=rows,
        exploited=exploited, blocked=blocked, defended=defended,
        matrix=matrix, strategies=strategies, binaries=binaries,
    )


@app.route("/stream")
def stream():
    """Server-Sent Events: follow events.jsonl as it grows.

    Starts at the end of the file, so only new events are streamed.
    """
    def gen():
        # wait for the file to exist
        while not EVENTS.exists():
            time.sleep(0.2)
        with EVENTS.open() as f:
            f.seek(0, 2)  # start at the end: only new events
            while True:
                line = f.readline()
                if line:
                    line = line.strip()
                    if line:
                        yield f"data: {line}\n\n"
                else:
                    # /run truncates the file to start a fresh run; when that
                    # happens our position is past the new EOF, so rewind to
                    # the start and pick up the new events.
                    try:
                        if EVENTS.stat().st_size < f.tell():
                            f.seek(0)
                    except OSError:
                        pass
                    time.sleep(0.2)
    return Response(gen(), mimetype="text/event-stream")


@app.route("/run", methods=["POST"])
def run():
    """Start attacker.py against every binary. No arguments from the browser.

    The page can only trigger this fixed command; it cannot pass strategy
    names or file paths, so a Run button is not a way to run arbitrary code.
    """
    # clear the previous run so the live view starts fresh
    EVENTS.write_text("")
    for binary in ("./bank", "./bankfix", "./banktrunc"):
        subprocess.Popen([sys.executable, str(HERE / "attacker.py"),
                          "--binary", binary, "--step"], cwd=HERE)
    return "", 204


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
    return render_template_string(SIM_PAGE)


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


@app.route("/api/events")
def api_events():
    events, error = load_events()
    if error:
        return jsonify({"error": error}), 500
    return jsonify(events)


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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    # debug is opt-in: the Werkzeug debugger lets anyone who can reach the
    # page run code on this machine, so it stays off unless asked for.
    debug = os.environ.get("DEBUG", "").lower() in ("1", "true", "yes")
    try:
        app.run(host="127.0.0.1", port=port, debug=debug, threaded=True)
    except OSError as exc:
        if getattr(exc, "errno", None) in (48, 98):  # EADDRINUSE (macOS/Linux)
            sys.exit(
                f"Port {port} is already in use. Stop the other process or "
                f"pick another port: PORT=5002 python3 dashboard.py"
            )
        raise
