"""BANKSAFE's file handling, and a differential run against the reference.

test_ledger.py checks the transfer rules. These tests check the files around
them: a bad master must stop the batch, one input line must give exactly one
outcome, and ACCOUNTS.NEW must exist only when the batch completed.

BANKSAFE.cbl is compiled fresh for this module, so a stale ./banksafe binary
cannot pass or fail these tests.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BANK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BANK_DIR))

from ledger.reference import run_reference  # noqa: E402
from ledger.runner import parse_outcomes, record  # noqa: E402
from ledger.topology import AMOUNT_MAX, Edge  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("cobc"), reason="needs GnuCOBOL")

ABORT_RC = 16


def acct(ident, cents, name="Test"):
    return f"{ident:<8}{name:<20}{cents:011d}"


def txn(frm="ALICE", to="BOB", cents=100, **kw):
    return record(Edge(frm, to, cents, **kw), "./banksafe")


MASTER = [acct("ALICE", 1_000_000), acct("BOB", 500_000)]


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    out = tmp_path_factory.mktemp("build") / "banksafe"
    subprocess.run(["cobc", "-x", "-o", str(out), str(BANK_DIR / "BANKSAFE.cbl")],
                   check=True, capture_output=True, timeout=60)
    return out


@pytest.fixture
def bank(exe, tmp_path):
    """Run one batch. Pass None for a file to leave it out."""
    def run(txns=(), master=MASTER, session=("ALICE",), env=None):
        for name, lines in (("ACCOUNTS.DAT", master), ("TXNS.DAT", txns),
                            ("SESSION.DAT", session)):
            if lines is not None:
                (tmp_path / name).write_text("".join(x + "\n" for x in lines))
        p = subprocess.run([str(exe)], cwd=tmp_path, capture_output=True,
                           text=True, timeout=30, env=env)
        res, new = tmp_path / "RESULTS.DAT", tmp_path / "ACCOUNTS.NEW"
        p.results = res.read_text() if res.is_file() else ""
        p.outcomes = parse_outcomes(p.results)
        p.new = new.read_text().splitlines() if new.is_file() else None
        return p
    return run


def assert_aborted(p, reason):
    assert p.returncode == ABORT_RC, (p.returncode, p.stderr, p.results)
    assert reason in p.stderr
    assert f"BATCH ABORTED {reason}" in p.results
    assert p.new is None, "an aborted batch must not leave a new master"


# --- a bad master stops the batch -------------------------------------------


@pytest.mark.parametrize("master,reason", [
    (None, "cannot open ACCOUNTS.DAT"),
    ([], "no accounts in ACCOUNTS.DAT"),
    (MASTER + [acct(f"C{i}", 1) for i in range(499)], "too many accounts"),
    (MASTER + [acct("BOB", 700)], "duplicate account id"),
    (MASTER + [acct("", 700)], "blank account id"),
    ([MASTER[0], f"{'BOB':<8}{'Bob':<20}0000000A.00"], "balance not numeric"),
    (MASTER + ["CAROL   Carol"], "balance not numeric"),
    ([MASTER[0] + "99", MASTER[1]], "bad account record"),
    # Split at column 39, the tail is a complete, valid-looking account.
    (MASTER + [acct("CAROL", 1) + acct("MALLORY", 99)], "bad account record"),
    ([MASTER[0], acct("BOB", 5, name="B\x01b")], "bad account record"),
])
def test_bad_master_aborts(bank, master, reason):
    assert_aborted(bank([txn()], master=master), reason)


def test_abort_names_the_bad_line(bank):
    p = bank([txn()], master=MASTER + [acct("BOB", 700)])
    assert "line 000000003" in p.stderr


def test_a_full_table_of_500_accounts_is_fine(bank):
    master = MASTER + [acct(f"C{i}", i) for i in range(498)]
    p = bank([txn("ALICE", "C497", 100)], master=master)
    assert p.returncode == 0, p.stderr
    assert len(p.new) == 500
    assert p.new[-1] == acct("C497", 597)


def test_missing_transaction_file_aborts(bank):
    assert_aborted(bank(None), "cannot open TXNS.DAT")


def test_empty_transaction_file_is_a_quiet_day(bank):
    p = bank([])
    assert p.returncode == 0 and p.new == MASTER


def test_abort_removes_a_stale_new_master(bank, tmp_path):
    """Yesterday's ACCOUNTS.NEW must not pass for today's."""
    (tmp_path / "ACCOUNTS.NEW").write_text(acct("ALICE", 1) + "\n")
    assert_aborted(bank([txn()], master=None), "cannot open ACCOUNTS.DAT")


def test_unwritable_new_master_aborts(bank, tmp_path):
    (tmp_path / "ACCOUNTS.NEW").mkdir()
    assert_aborted(bank([txn()]), "cannot open ACCOUNTS.NEW")


def test_unwritable_results_aborts(bank, tmp_path):
    (tmp_path / "RESULTS.DAT").mkdir()
    p = bank([txn()])
    assert p.returncode == ABORT_RC and p.new is None
    assert "cannot open RESULTS.DAT" in p.stderr


@pytest.mark.parametrize("count,extra,limit,blamed", [
    (3000, 0, 50_000, "RESULTS.DAT"),   # fails on a WRITE
    (1, 0, 100, "RESULTS.DAT"),         # fails on the last flush, in CLOSE
    (1, 498, 10_000, "ACCOUNTS.NEW"),   # same two cases for the new master
    (1, 50, 1_000, "ACCOUNTS.NEW"),
])
def test_failed_write_aborts(exe, tmp_path, count, extra, limit, blamed):
    """A full disk, simulated with a file size limit."""
    import resource
    for name, lines in (("ACCOUNTS.DAT", MASTER + [acct(f"C{i}", 1) for i in range(extra)]),
                        ("SESSION.DAT", ["ALICE"]),
                        ("TXNS.DAT", [txn(cents=1)] * count)):
        (tmp_path / name).write_text("".join(x + "\n" for x in lines))
    # restore_signals=False keeps SIGXFSZ ignored, so write() fails instead
    p = subprocess.run(
        [str(exe)], cwd=tmp_path, capture_output=True, text=True, timeout=30,
        restore_signals=False,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)))
    assert p.returncode == ABORT_RC, (p.returncode, p.stderr)
    assert f"cannot write {blamed}" in p.stderr
    assert not (tmp_path / "ACCOUNTS.NEW").exists()


# --- one line, one outcome ---------------------------------------------------


@pytest.mark.parametrize("split", ["1", "0"])
@pytest.mark.parametrize("bad,reason", [
    # GnuCOBOL 3.2 hands the tail of an overlong line to the next READ, so
    # this one line used to be two transactions, the second one valid.
    (txn("BOB", "ALICE", 1) + txn("ALICE", "BOB", 5_000), "record too long"),
    (txn() + "JUNK", "record too long"),
    (txn() * 5, "record too long"),
    (txn(note="a\x01b") + txn(), "record too long"),
    (txn(note="a\x01b"), "invalid character in record"),
])
def test_bad_line_is_one_rejection(bank, bad, reason, split):
    p = bank([bad, txn(cents=200)], env={**os.environ, "COB_LS_SPLIT": split})
    assert p.returncode == 0, p.stderr
    assert [o["accepted"] for o in p.outcomes] == [False, True]
    assert p.outcomes[0]["reason"] == reason
    assert p.new == [acct("ALICE", 999_800), acct("BOB", 500_200)]


def test_overlong_last_line_without_newline(bank, tmp_path):
    (tmp_path / "TXNS.DAT").write_text(txn() + "\n" + txn() + "JUNK")
    p = bank(None)
    assert [o["accepted"] for o in p.outcomes] == [True, False]
    assert "TXNS PROCESSED: 000000002" in p.results


def test_overlong_session_signs_nobody_on(bank):
    """'ALICE   X' is not ALICE; the 8-byte record used to cut it to her."""
    p = bank([txn()], session=["ALICE   X"])
    assert p.returncode == 0
    assert p.outcomes[0]["reason"] == "no signed-on user"


def test_count_does_not_wrap_at_100000(bank):
    p = bank([txn("BOB", "ALICE")] * 100_001)
    assert "TXNS PROCESSED: 000100001" in p.results


# --- differential: random batches against the reference ledger ---------------


def random_edge(rng, ids):
    cents = rng.choice([0, 1, 99, rng.randrange(1, 3_000_000), AMOUNT_MAX, -5])
    raw = None
    if rng.random() < 0.15:
        raw = "".join(rng.choice("0123456789+-. A") for _ in range(12))
    return Edge(rng.choice(["ALICE"] * 6 + ids), rng.choice(ids + ["NOBODY"]),
                cents, amount_raw=raw,
                to_raw="BOB     X" if rng.random() < 0.05 else None)


@pytest.mark.parametrize("seed", range(20))
def test_random_batch_matches_the_reference(bank, seed):
    rng = random.Random(seed)
    ids = ["ALICE", "BOB", "CAROL", "DAVE", "RICH"]
    opening = {i: rng.randrange(0, 5_000_000) for i in ids}
    opening["ALICE"] = rng.choice([50_000_000, AMOUNT_MAX])
    opening["RICH"] = AMOUNT_MAX - rng.randrange(0, 1_000_000)
    edges = [random_edge(rng, ids) for _ in range(300)]

    p = bank([record(e, "./banksafe") for e in edges],
             master=[acct(i, b) for i, b in opening.items()])
    want, final = run_reference(edges, opening, "ALICE")

    assert p.returncode == 0, p.stderr
    assert [o["accepted"] for o in p.outcomes] == [w.accepted for w in want]
    for got, w in zip(p.outcomes, want):
        if w.accepted:
            assert [b for _, b in got["bal"]] == [w.from_after, w.to_after]
    assert any(w.accepted for w in want)
    assert p.new == [acct(i, b) for i, b in final.items()]
    assert sum(final.values()) == sum(opening.values())
