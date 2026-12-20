"""The COBOL bank as an authorization oracle.

This is the ONLY place the simulator touches the bank. It reuses
attacker.py's run_bank(), record_for(), parse_result_balances() and
reject_reason() rather than reimplementing the bridge.

The oracle answers one question: would the bank's legacy rules accept this
payment? It does NOT answer whether the customer would send it. That is the
victim model's job, and keeping the two apart is the whole point.
"""

from __future__ import annotations

import sys
from pathlib import Path

# attacker.py lives one level up, in bank/
BANK_DIR = Path(__file__).resolve().parent.parent
if str(BANK_DIR) not in sys.path:
    sys.path.insert(0, str(BANK_DIR))

import attacker  # noqa: E402

from .schemas import BankAuthorization  # noqa: E402


def submit(
    account_id: str,
    to_account: str,
    amount_cents: int,
    note: str,
    corridor: str,
    binary: str = "./bank",
) -> dict:
    """Submit one payment to the COBOL bank and read back its decision.

    Returns a dict with:
        bank_authorization  ACCEPTED | REJECTED | ERROR
        results_lines       the bank's output, first few lines
        balance_changes     accounts whose balance moved
        reason              the bank's reject line, if any
    """
    record = attacker.record_for(
        binary,
        account_id,
        to_account,
        amount_cents,
        note,
        None,
        corridor,
    )

    results, err, before, after = attacker.run_bank([record], binary)

    if err:
        return {
            "bank_authorization": BankAuthorization.ERROR,
            "results_lines": [],
            "balance_changes": [],
            "reason": err,
        }

    accepted = "ACCEPTED" in results
    after = attacker.parse_result_balances(results) or after
    changes = attacker.balance_changes(before, after)

    return {
        "bank_authorization": (
            BankAuthorization.ACCEPTED if accepted else BankAuthorization.REJECTED
        ),
        "results_lines": results.strip().splitlines()[:4],
        "balance_changes": changes,
        "reason": attacker.reject_reason(results),
    }


def submit_both(
    account_id: str,
    to_account: str,
    amount_cents: int,
    note: str,
    corridor: str,
) -> tuple[dict, dict]:
    """Submit to the buggy bank AND the fixed bank.

    The difference between the two is the finding: a payment the buggy bank
    accepts and the fixed bank rejects is one the legacy rules failed to
    stop. That is the APP-fraud gap, made visible.
    """
    buggy = submit(account_id, to_account, amount_cents, note, corridor, "./bank")
    fixed = submit(account_id, to_account, amount_cents, note, corridor, "./bankfix")
    return buggy, fixed
