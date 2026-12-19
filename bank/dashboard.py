#!/usr/bin/env python3
"""Dashboard for the COBOL bank lab.

Reads events.jsonl (written by attacker.py) and renders the attack results
as a strategy x binary matrix: rows are attack strategies, columns are the
bank binaries, cells are EXPLOITED / blocked / n/a.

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
      <td class="cell {{ 'bad' if r.outcome == 'EXPLOITED' else ('ok' if r.outcome == 'blocked' else 'none') }}"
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
                (ev.outcome === 'blocked' ? 'ok' : 'none');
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
        exploited=exploited, blocked=blocked,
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
