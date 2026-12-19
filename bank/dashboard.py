#!/usr/bin/env python3
"""Dashboard for the COBOL bank lab.

Reads events.jsonl (written by attacker.py) and renders the attack results.
Run: python3 dashboard.py  ->  http://127.0.0.1:5001/
"""

import json
from pathlib import Path

from flask import Flask, jsonify, render_template_string

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"

app = Flask(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>bank lab</title>
<style>
 body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:2rem;color:#222}
 table{border-collapse:collapse;width:100%;font-size:14px}
 th,td{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}
 th{background:#f4f4f4}
 .meta{color:#666;font-size:13px;margin-bottom:1rem}
 .exploited{color:#b91c1c;font-weight:bold}
 .blocked{color:#14532d;font-weight:bold}
 .err{background:#fee;border:1px solid #c66;padding:1rem;border-radius:4px}
 .warn{background:#fef3c7;border:1px solid #d97706;padding:.6rem .8rem;
       border-radius:4px;margin-bottom:1rem;color:#78350f}
 pre{margin:0;font-size:12px;white-space:pre-wrap}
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
  <p class="meta">{{ rows|length }} attempt(s) &middot;
     {{ exploited }} exploited &middot; {{ blocked }} blocked</p>
  <table><thead><tr>
    <th>Strategy</th><th>Planted bug</th><th>Binary</th><th>Outcome</th><th>Bank output</th>
  </tr></thead><tbody>
  {% for r in rows %}
    <tr>
      <td>{{ r.strategy }}</td>
      <td>{{ r.bug }}</td>
      <td><code>{{ r.binary }}</code></td>
      <td class="{{ 'exploited' if r.outcome == 'EXPLOITED' else 'blocked' }}">
        {{ r.outcome }}</td>
      <td><pre>{{ r.results }}</pre></td>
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
            "results": "\n".join(e.get("results", [])) or e.get("detail", ""),
        })
    exploited = sum(1 for r in rows if r["outcome"] == "EXPLOITED")
    blocked = sum(1 for r in rows if r["outcome"] == "blocked")
    return render_template_string(
        PAGE, events_path=str(EVENTS), error=error, rows=rows,
        exploited=exploited, blocked=blocked,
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
    app.run(host="127.0.0.1", port=5001, debug=True)
