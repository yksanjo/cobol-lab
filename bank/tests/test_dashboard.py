"""Tests for the live experiment console. No experiment is actually started."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BANK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BANK_DIR))

flask = pytest.importorskip("flask")

import dashboard  # noqa: E402
import migsem_run  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    events = tmp_path / "events.jsonl"
    rows = [
        {"step": "verdict", "strategy": "negative-amount", "binary": "./bank",
         "outcome": "EXPLOITED", "reason": ""},
        {"step": "verdict", "strategy": "negative-amount", "binary": "./bankfix",
         "outcome": "blocked", "reason": "non-positive amount"},
        {"step": "ledger-round", "binary": "./bankallfix", "backend": "virtual",
         "round": 5, "motif": "malformed-amount", "verdict": "EXPLOITED",
         "money_delta_cents": 0, "hypothesis": "<script>x</script>",
         "txns": [{"frm": "ALICE", "to": "BOB", "amount": " 00000010000",
                   "bank_accepted": True, "ref_accepted": False,
                   "ref_reason": "non-numeric amount", "diverged": True}],
         "novel": [{"kind": "accepted-should-reject", "txn": 0,
                    "reference_reason": "non-numeric amount"}]},
        {"step": "verdict", "strategy": "ledger:malformed-amount",
         "binary": "./bankallfix", "outcome": "EXPLOITED"},
        {"step": "migsem-case", "case": "sign-loss", "status": "pass"},
        {"step": "experiment-done", "run": "x", "status": "ok"},
    ]
    events.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    monkeypatch.setattr(dashboard, "EVENTS", events)
    monkeypatch.setattr(dashboard, "ADMIN_TOKEN", "")
    monkeypatch.setattr(dashboard, "PUBLIC", False)
    dashboard._HITS.clear()
    return dashboard.app.test_client()


H = {"X-Lab-Request": "1"}
TOKEN = "t" * 32  # a test value, not a real credential


def test_pages_and_apis_respond(client):
    for url in ("/", "/api/state", "/api/events", "/api/summary", "/sim"):
        assert client.get(url).status_code == 200, url


def test_state_collapses_everything(client):
    s = client.get("/api/state").get_json()
    k = s["kpi"]
    assert (k["record_attempts"], k["record_exploited"]) == (2, 1)
    assert (k["ledger_rounds"], k["ledger_exploited"]) == (1, 1)
    assert (k["migsem_pass"], k["migsem_total"], k["experiments"]) == (1, 1, 1)
    assert k["findings"] == 1
    rows = [r["name"] for r in s["matrix"]["rows"]]
    assert rows == ["negative-amount", "ledger:malformed-amount"]
    assert s["findings"][0]["txn"]["amount"] == " 00000010000"


def test_presets_keep_their_order(client):
    names = [p[0] for p in client.get("/api/state").get_json()["presets"]]
    assert names == list(dashboard.PRESETS)


def test_events_tail(client):
    assert len(client.get("/api/events?tail=2").get_json()) == 2


def test_run_only_accepts_whitelisted_presets_and_targets(client):
    assert client.post("/run/rm-rf", headers=H).status_code == 404
    assert client.post("/run/records?target=/bin/sh", headers=H).status_code == 400
    assert client.post("/run/ledger-virtual?target=../x", headers=H).status_code == 400


def test_run_refuses_a_second_experiment(client):
    assert dashboard.RUN_LOCK.acquire(blocking=False)
    try:
        assert client.post("/run/records", headers=H).status_code == 409
    finally:
        dashboard.RUN_LOCK.release()


def test_stop_when_idle_is_harmless(client):
    r = client.post("/stop", headers=H)
    assert r.status_code == 200 and r.get_json() == {"stopped": False}


def test_every_preset_builds_runnable_steps():
    for name, p in dashboard.PRESETS.items():
        steps = p["steps"]("./bankallfix")
        assert steps, name
        for label, cmd in steps:
            assert (BANK_DIR / cmd[1]).exists(), (name, cmd)


def test_page_escapes_model_text():
    """Model output is rendered through esc(); the page must define it and
    never drop hypothesis text in raw."""
    assert "const esc=" in dashboard.PAGE
    assert "${esc(ev.hypothesis)}" in dashboard.PAGE
    assert "${ev.hypothesis}" not in dashboard.PAGE


def test_migsem_meta_field_reads_folded_values():
    meta = "a: plain\nb: >-\n  one\n  two\nc: \"q\"\n"
    assert migsem_run.meta_field(meta, "a") == "plain"
    assert migsem_run.meta_field(meta, "b") == "one two"
    assert migsem_run.meta_field(meta, "c") == "q"
    assert migsem_run.meta_field(meta, "z") == ""


# --- access control ---------------------------------------------------------


def test_control_calls_need_the_page_header(client):
    """A cross-site form cannot set X-Lab-Request, so it is refused."""
    assert client.post("/stop").status_code == 403
    assert client.post("/run/records").status_code == 403


def test_cross_origin_is_refused(client):
    r = client.post("/stop", headers={**H, "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_token_mode_locks_control_until_login(client, monkeypatch):
    monkeypatch.setattr(dashboard, "ADMIN_TOKEN", TOKEN)
    assert client.get("/api/state").get_json()["control"]["mode"] == "token"
    assert client.post("/stop", headers=H).status_code == 401
    assert client.post("/login", headers=H, json={"token": "nope"}).status_code == 401
    assert client.post("/login", headers=H, json={"token": TOKEN}).status_code == 200
    assert client.get("/api/state").get_json()["control"]["admin"] is True
    assert client.post("/stop", headers=H).status_code == 200
    client.post("/logout", headers=H)
    assert client.post("/stop", headers=H).status_code == 401


def test_login_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(dashboard, "ADMIN_TOKEN", TOKEN)
    codes = [client.post("/login", headers=H, json={"token": "x"}).status_code
             for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
    # even the right token is refused while limited
    assert client.post("/login", headers=H, json={"token": TOKEN}).status_code == 429


def test_public_without_a_strong_token_is_view_only(client, monkeypatch):
    monkeypatch.setattr(dashboard, "PUBLIC", True)
    monkeypatch.setattr(dashboard, "ADMIN_TOKEN", "short")
    c = client.get("/api/state").get_json()["control"]
    assert c == {**c, "mode": "off", "admin": False}
    assert client.post("/run/records", headers=H).status_code == 403
    assert client.post("/login", headers=H, json={"token": "short"}).status_code == 400


def test_claude_budget(client, monkeypatch):
    if "ledger-claude" not in dashboard.PRESETS:
        pytest.skip("claude CLI not on this machine")
    monkeypatch.setattr(dashboard, "CLAUDE_DAILY", 0)
    r = client.post("/run/ledger-claude", headers=H)
    assert r.status_code == 429 and "budget" in r.get_json()["error"]


def test_security_headers_and_script_nonce(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert f'<script nonce="{nonce}">' in r.get_data(as_text=True)
    assert "<script>" not in r.get_data(as_text=True)
    assert "frame-ancestors 'none'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert client.get("/api/state").headers["Cache-Control"] == "no-store"


def test_home_path_never_leaves_the_server(client, tmp_path, monkeypatch):
    home = str(Path.home())
    ev = tmp_path / "e.jsonl"
    ev.write_text(json.dumps({"step": "build", "binary": "./bank", "ok": False,
                              "detail": f"{home}/cobol-lab/bank/BANK.cbl: error"}) + "\n")
    monkeypatch.setattr(dashboard, "EVENTS", ev)
    body = client.get("/api/events").get_data(as_text=True)
    assert home not in body and "~/cobol-lab" in body


def test_claude_preset_off_when_disabled(monkeypatch):
    """LAB_CLAUDE=0 (or no claude CLI) removes the preset entirely."""
    import importlib
    monkeypatch.setenv("LAB_CLAUDE", "0")
    d = importlib.reload(dashboard)
    try:
        assert "ledger-claude" not in d.PRESETS
        c = d.app.test_client()
        assert c.post("/run/ledger-claude", headers=H).status_code == 404
    finally:
        monkeypatch.delenv("LAB_CLAUDE")
        importlib.reload(dashboard)
