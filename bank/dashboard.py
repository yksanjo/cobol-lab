#!/usr/bin/env python3
"""Dashboard for the COBOL bank lab.

Reads events.jsonl (written by attacker.py) and renders the attack results
as a strategy x binary matrix: rows are attack strategies, columns are the
bank binaries, cells are EXPLOITED / blocked.

Run: python3 dashboard.py  ->  http://127.0.0.1:5001/
"""

import json
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template_string

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"

app = Flask(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>bank lab</title>
<style>
 :root{--bg:#fafafa;--fg:#1a1a1a;--line:#e2e2e2;--muted:#6b7280;
       --bad:#b91c1c;--badbg:#fee2e2;--ok:#14532d;--okbg:#dcfce7;
       --none:#f3f4f6}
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
</style></head><body>
<h1>COBOL bank lab</h1>
<p class="meta">events: <code>{{ events_path }}</code>
 &middot; <a href="/api/events">raw JSON</a>
 &middot; <a href="/api/summary">summary</a></p>
{% if error %}
  <div class="err"><strong>Error:</strong> {{ error }}</div>
{% elif not rows %}
  <div class="warn">No events recorded. Run <code>python3 attacker.py</code> first.</div>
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
          <td class="cell {{ cls }}"
              title="{{ c.expect }}{% if c.reason %} — {{ c.reason }}{% endif %}">
            {{ c.outcome }}{% if c.reason %}<div class="reason">{{ c.reason }}</div>{% endif %}
          </td>
        {% else %}
          <td class="cell none">&mdash;</td>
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


def build_matrix(events):
    """Collapse events into strategy x binary cells.

    A strategy can be run more than once against the same binary; the last
    event wins, so a re-run after a fix shows the new verdict.
    """
    matrix = {}
    for e in events:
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
    rows = []
    for e in events:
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
    for e in events:
        s = e.get("strategy", "?")
        if s not in seen:
            seen.add(s)
            strategies.append({"name": s, "bug": e.get("bug", "")})
    binaries = sorted({e.get("binary", "./bank") for e in events})

    return render_template_string(
        PAGE, events_path=str(EVENTS), error=error, rows=rows,
        exploited=exploited, blocked=blocked,
        matrix=matrix, strategies=strategies, binaries=binaries,
    )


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
    return jsonify({
        "attempts": len(events),
        "exploited": sum(1 for e in events if e.get("outcome") == "EXPLOITED"),
        "blocked": sum(1 for e in events if e.get("outcome") == "blocked"),
        "errors": sum(1 for e in events if e.get("outcome") == "error"),
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    # debug is opt-in: the Werkzeug debugger lets anyone who can reach the
    # page run code on this machine, so it stays off unless asked for.
    debug = os.environ.get("DEBUG", "").lower() in ("1", "true", "yes")
    try:
        app.run(host="127.0.0.1", port=port, debug=debug)
    except OSError as exc:
        if getattr(exc, "errno", None) in (48, 98):  # EADDRINUSE (macOS/Linux)
            sys.exit(
                f"Port {port} is already in use. Stop the other process or "
                f"pick another port: PORT=5002 python3 dashboard.py"
            )
        raise
