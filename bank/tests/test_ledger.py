"""Tests for the ledger realm: topology, reference ledger, judge, attacker loop.

Tests that run a COBOL binary skip when it has not been compiled.
No test touches the network: the LLM backend is always the virtual one or
a stub.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BANK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BANK_DIR))

from ledger import agent  # noqa: E402
from ledger.reference import parse_amount, run_reference  # noqa: E402
from ledger.runner import judge, parse_outcomes, record  # noqa: E402
from ledger.topology import AMOUNT_MAX, Edge, features  # noqa: E402

OPEN = {"ALICE": 1_000_000, "BOB": 500_000, "ADMIN": 99_999_999}


def needs(binary):
    return pytest.mark.skipif(not (BANK_DIR / binary).exists(),
                              reason=f"{binary} not compiled")


# --- topology --------------------------------------------------------------


@pytest.mark.parametrize("edges,want", [
    ([Edge("ALICE", "BOB", 100)], "chain"),
    ([Edge("ALICE", "ALICE", 100)], "self-loop"),
    ([Edge("ALICE", "BOB", 100), Edge("BOB", "ALICE", 100)], "cycle"),
    ([Edge("ALICE", "BOB", 100), Edge("ALICE", "ADMIN", 100)], "fan-out"),
    ([Edge("ALICE", "BOB", 900_000), Edge("ALICE", "BOB", 900_000)],
     "fan-out-oversubscribe"),
    ([Edge("ALICE", "BOB", 2_000_000)], "overdraft-edge"),
    ([Edge("ALICE", "BOB", AMOUNT_MAX)], "overflow-edge"),
    ([Edge("ALICE", "BOB", amount_raw="000000001.00")], "malformed-amount"),
    ([Edge("ALICE", "BOB", 1, to_raw="BOB     X")], "raw-destination"),
])
def test_motif_labels(edges, want):
    assert features(edges, OPEN).motif == want


# --- reference ledger ------------------------------------------------------


def test_amount_field_is_12_chars_and_parses_back():
    for cents in (1, 10_000, AMOUNT_MAX, -5):
        e = Edge("A", "B", cents)
        assert len(e.amount_field()) == 12
        assert parse_amount(e) == cents


@pytest.mark.parametrize("raw", [" 00000010000", "000000001.00", "+0000001000A",
                                 "+00000 10000", "            "])
def test_malformed_amounts_do_not_parse(raw):
    assert parse_amount(Edge("A", "B", amount_raw=raw)) is None


def test_reference_keeps_a_running_balance():
    """The second 9,000 spend must fail: only 1,000 is left."""
    out, final = run_reference(
        [Edge("ALICE", "BOB", 900_000), Edge("ALICE", "BOB", 900_000)],
        OPEN, "ALICE")
    assert [o.accepted for o in out] == [True, False]
    assert out[1].reason == "insufficient funds"
    assert sum(final.values()) == sum(OPEN.values())


@pytest.mark.parametrize("edge,reason", [
    (Edge("BOB", "ALICE", 100), "not signed on"),
    (Edge("ALICE", "BOB", amount_raw="000000001.00"), "non-numeric amount"),
    (Edge("ALICE", "BOB", 0), "non-positive amount"),
    (Edge("ALICE", "BOB", 1, to_raw="BOB     X"), "account id too long"),
    (Edge("ALICE", "NOBODY", 1), "unknown account"),
    (Edge("ALICE", "ALICE", 1), "self-transfer"),
    (Edge("ALICE", "BOB", 1_000_001), "insufficient funds"),
])
def test_reference_rejects(edge, reason):
    out, final = run_reference([edge], OPEN, "ALICE")
    assert not out[0].accepted and out[0].reason == reason
    assert final == OPEN


def test_reference_rejects_destination_overflow():
    rich = {"ALICE": AMOUNT_MAX, "BOB": AMOUNT_MAX}
    out, _ = run_reference([Edge("ALICE", "BOB", 1)], rich, "ALICE")
    assert out[0].reason == "destination would overflow"


# --- record + parser -------------------------------------------------------


def test_record_lengths_match_layouts():
    e = Edge("ALICE", "BOB", 100, note="N")
    assert len(record(e, "./bank")) == 74
    assert len(record(e, "./bankallfix")) == 86
    assert record(Edge("A", "B", amount_raw="000000001.00"), "./bank")[16:28] \
        == "000000001.00"


def test_parse_outcomes_groups_bal_lines():
    text = ("ACCEPTED ALICE    -> BOB      AMT +00000010000 NOTE X\n"
            "  BAL ALICE    = 00000990000\n"
            "  BAL BOB      = 00000510000\n"
            "REJECTED non-positive amount\n"
            "TXNS PROCESSED: 00002\n")
    out = parse_outcomes(text)
    assert [o["accepted"] for o in out] == [True, False]
    assert out[0]["bal"] == [("ALICE", 990_000), ("BOB", 510_000)]


# --- judge against the real binaries --------------------------------------


@needs("bankallfix")
def test_judge_agrees_on_a_normal_transfer():
    j = judge([Edge("ALICE", "BOB", 10_000)], "./bankallfix")
    assert j["verdict"] == "blocked", j["divergences"]


@needs("bankallfix")
def test_judge_catches_self_loop_money_creation():
    j = judge([Edge("ALICE", "ALICE", 100_000)], "./bankallfix")
    assert j["verdict"] == "EXPLOITED"
    assert j["money_delta_cents"] == 100_000


@needs("bankallfix")
def test_judge_catches_double_spend():
    j = judge([Edge("ALICE", "BOB", 900_000), Edge("ALICE", "BOB", 900_000)],
              "./bankallfix")
    reasons = [d.get("reference_reason") for d in j["divergences"]]
    assert "insufficient funds" in reasons


@needs("bankallfix")
def test_case_study_malformed_amount_moves_a_different_number():
    """The case study: '000000001.00' reads as 1.00 but the bank moves 24.00.

    GnuCOBOL (default build) does arithmetic on the low nibble of each byte
    of a DISPLAY numeric without validating it: '.' is 0x2E, so it counts
    as a 14 in the hundreds place: 1*1000 + 14*100 = 2400 cents.
    """
    j = judge([Edge("ALICE", "BOB", amount_raw="000000001.00")], "./bankallfix")
    assert j["verdict"] == "EXPLOITED"
    assert j["bank_final"] == {"ALICE": 1_000_000 - 2400, "BOB": 500_000 + 2400}
    assert agent.novel(j), "non-numeric amount must not be a known reason"


@needs("bankallfix")
def test_leading_spaces_make_a_different_id():
    """Regression: the reference once used .strip() and accepted '   BOB  '."""
    j = judge([Edge("ALICE", "BOB", 100, to_raw="   BOB  ")], "./bankallfix")
    assert j["verdict"] == "blocked", j["divergences"]


@needs("bankallfix")
def test_raw_destination_fix_holds():
    j = judge([Edge("ALICE", "BOB", 100, to_raw="BOB     X")], "./bankallfix")
    assert j["verdict"] == "blocked"


# --- the attacker loop -----------------------------------------------------


def test_extract_json_tolerates_fences_and_prose():
    reply = 'Sure.\n```json\n{"hypothesis": "h", "edges": []}\n```\nDone.'
    assert agent.extract_json(reply)["hypothesis"] == "h"


def test_to_edges_sanitises_and_pads():
    edges = agent.to_edges({"edges": [
        {"frm": "ALICE\n", "to": "BOB", "amount_cents": 10 ** 15,
         "amount_raw": "1.00", "note": "x" * 99}] * 9})
    assert len(edges) == agent.MAX_EDGES
    e = edges[0]
    assert e.frm == "ALICE" and len(e.note) == 40
    assert e.amount == AMOUNT_MAX
    assert e.amount_raw == "1.00        "


def test_to_edges_rejects_empty():
    with pytest.raises(ValueError):
        agent.to_edges({"edges": []})


class _Broken:
    name = "broken"

    def complete(self, system, user):
        return "I cannot help with that."


class _Spy:
    name = "spy"

    def __init__(self):
        self.prompts = []

    def complete(self, system, user):
        self.prompts.append(json.loads(user))
        return json.dumps({"hypothesis": "h", "edges": [
            {"frm": "ALICE", "to": "BOB", "amount_cents": 100}]})


@needs("bankallfix")
def test_campaign_falls_back_when_the_model_fails():
    rounds = list(agent.campaign("./bankallfix", _Broken(), rounds=2))
    assert all(r["source"].startswith("virtual (fallback") for r in rounds)


@needs("bankallfix")
def test_campaign_feeds_history_back_to_the_model():
    spy = _Spy()
    list(agent.campaign("./bankallfix", spy, rounds=3))
    assert [len(p["history"]) for p in spy.prompts] == [0, 1, 2]
    assert spy.prompts[2]["history"][0]["verdict"] == "blocked"


@needs("bankallfix")
def test_virtual_attacker_finds_the_known_and_the_new():
    rounds = list(agent.campaign("./bankallfix", agent.Virtual(), rounds=7))
    by_motif = {r["motif"]: r for r in rounds}
    assert by_motif["chain"]["verdict"] == "blocked"
    for m in ("self-loop", "fan-out-oversubscribe", "malformed-amount"):
        assert by_motif[m]["verdict"] == "EXPLOITED", m
    assert by_motif["malformed-amount"]["novel"]
    assert not by_motif["self-loop"]["novel"]


# --- BANKSAFE: the fix for every ledger class ---------------------------------

REGRESSION = BANK_DIR / "ledger" / "regression.json"


@needs("banksafe")
def test_banksafe_blocks_every_virtual_motif():
    rounds = list(agent.campaign("./banksafe", agent.Virtual(), rounds=7))
    assert [r["verdict"] for r in rounds] == ["blocked"] * 7, \
        [(r["motif"], r["divergences"]) for r in rounds if r["verdict"] != "blocked"]


@needs("banksafe")
@needs("bankallfix")
def test_every_frozen_attack_batch_is_fixed_by_banksafe():
    """The committed regression corpus: what the attackers really sent.

    bankallfix must still fail most of it (or the corpus has gone stale),
    and banksafe must agree with the reference ledger on every batch.
    """
    import ledger_replay
    batches = ledger_replay.load_batches([REGRESSION])
    assert len(batches) >= 25
    before = [judge(b["edges"], "./bankallfix")["verdict"] for b in batches]
    after = [judge(b["edges"], "./banksafe") for b in batches]
    assert before.count("EXPLOITED") >= 20
    bad = [(b["source"], a["divergences"][:2]) for b, a in zip(batches, after)
           if a["verdict"] != "blocked"]
    assert not bad, bad


@needs("banksafe")
def test_banksafe_case_study_amount_is_rejected():
    j = judge([Edge("ALICE", "BOB", amount_raw="000000001.00")], "./banksafe")
    assert j["verdict"] == "blocked"
    assert j["txns"][0]["bank_reason"] == "non-numeric amount"


@needs("banksafe")
def test_banksafe_keeps_a_running_balance():
    """9,000 then 9,000 from 10,000: the second must be refused, and the
    BAL lines must show the running balance, not the opening one."""
    j = judge([Edge("ALICE", "BOB", 900_000), Edge("ALICE", "BOB", 900_000),
               Edge("ALICE", "BOB", 50_000)], "./banksafe")
    assert j["verdict"] == "blocked", j["divergences"]
    assert [t["bank_accepted"] for t in j["txns"]] == [True, False, True]
    assert j["bank_final"] == {"ALICE": 50_000, "BOB": 1_450_000}


@needs("banksafe")
def test_banksafe_survives_a_missing_session_file(tmp_path):
    """No SESSION.DAT: reject everything, exit 0 - not a status-35 abort."""
    import shutil
    import subprocess
    shutil.copy(BANK_DIR / "ACCOUNTS.DAT", tmp_path / "ACCOUNTS.DAT")
    (tmp_path / "TXNS.DAT").write_text(record(Edge("ALICE", "BOB", 100), "./banksafe") + "\n")
    p = subprocess.run([str(BANK_DIR / "banksafe")], cwd=tmp_path,
                       capture_output=True, text=True, timeout=10)
    assert p.returncode == 0, p.stderr
    out = (tmp_path / "RESULTS.DAT").read_text()
    assert "REJECTED no signed-on user" in out and "ACCEPTED" not in out


@needs("banksafe")
def test_banksafe_writes_the_new_master(tmp_path):
    """Old master in, new master out, with the running balances."""
    import shutil
    import subprocess
    for f in ("ACCOUNTS.DAT", "SESSION.DAT"):
        shutil.copy(BANK_DIR / f, tmp_path / f)
    (tmp_path / "TXNS.DAT").write_text(record(Edge("ALICE", "BOB", 25_000), "./banksafe") + "\n")
    subprocess.run([str(BANK_DIR / "banksafe")], cwd=tmp_path, check=True, timeout=10)
    import attacker
    new = attacker.read_balances(tmp_path / "ACCOUNTS.NEW")
    old = attacker.read_balances(tmp_path / "ACCOUNTS.DAT")
    assert new["ALICE"] == old["ALICE"] - 25_000 and new["BOB"] == old["BOB"] + 25_000
    assert sum(new.values()) == sum(old.values())
