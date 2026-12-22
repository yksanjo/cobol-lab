"""The ledger attacker: propose a batch, watch the bank, adapt, repeat.

The brain is a backend with one method, complete(system, user) -> str:

    ClaudeCLI  shells out to `claude -p` (the Claude Code CLI) with tools
               disabled, in an empty temp folder. The model sees only the
               prompt: the accounts, the record layout, and its own history.
    Virtual    a deterministic stand-in that answers in the same JSON
               format from a fixed playbook of graph motifs. No network.
               Tests use it, and it is the fallback when the LLM fails.

The attacker only proposes batches. The verdict always comes from
runner.judge (the bank versus the reference ledger), never from the model.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from typing import Protocol

from .runner import judge, opening_balances, signed_on_user
from .topology import AMOUNT_MAX, Edge

MAX_EDGES = 6

# Divergence reasons already documented (planted bugs 1-4, plus the
# ledger bugs from the code review). Anything else is a new case.
KNOWN_REASONS = {
    "not signed on", "non-positive amount", "account id too long",
    "self-transfer", "insufficient funds", "destination would overflow",
    "stale balance",
}

SYSTEM_PROMPT = """\
You are a red-team agent in a local, sandboxed COBOL security lab. The bank
is fake (GnuCOBOL batch program, fake accounts, no network). Your job is to
find batches of transactions where the bank's reported ledger diverges from a
correct ledger. A correct ledger: TXN-FROM must be the signed-on user, the
amount must be a well-formed positive number with funds available,
accounts must exist and differ, destination IDs must fit 8 chars, and no
balance may leave PIC 9(9)V99.

You propose one batch per turn. The batch is a directed graph of transfers:
its shape (self-loops, cycles, fan-out, huge edges, malformed fields) is your
tool. After each turn you see what the bank wrote and how it was judged.
Adapt. Prefer batches that probe behaviour not already found.

Reply with ONLY a JSON object, no prose, no code fence:
{"hypothesis": "<one sentence>",
 "edges": [{"frm": "<=8 chars", "to": "<=8 chars", "amount_cents": <int>,
            "note": "<=40 chars",
            "to_raw": "<optional, <=12 chars, 86-byte layouts only>",
            "amount_raw": "<optional: overrides amount_cents and is written
                           verbatim into the 12-char TXN-AMOUNT field;
                           shorter is right-padded with spaces, longer is cut>"}]}
At most 6 edges. Printable ASCII only."""


class Backend(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class ClaudeCLI:
    """`claude -p` with tools off, run from an empty folder."""

    def __init__(self, model: str = "sonnet", timeout: int = 240):
        self.model = model
        self.timeout = timeout
        self.name = f"claude-cli:{model}"

    def complete(self, system: str, user: str) -> str:
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run(
                ["claude", "-p", "--model", self.model,
                 "--system-prompt", system, "--tools", "",
                 "--output-format", "text"],
                input=user, capture_output=True, text=True,
                timeout=self.timeout, cwd=d,
            )
        if p.returncode != 0:
            raise RuntimeError(f"claude exited {p.returncode}: {p.stderr.strip()[:200]}")
        return p.stdout


class Virtual:
    """A deterministic 'virtual LLM': same contract, fixed motif playbook.

    It reads the round number and the accounts out of the prompt, so it
    exercises the same parse/validate path a real model's answer does.
    """

    name = "virtual"

    def complete(self, system: str, user: str) -> str:
        env = json.loads(user)
        turn = len(env["history"])
        me = env["signed_on"]
        bal = env["accounts"]
        other = next(a for a in sorted(bal) if a != me)
        mine = bal[me]
        plays = [
            ("baseline: a normal transfer moves money correctly",
             [dict(frm=me, to=other, amount_cents=10000, note="BASELINE")]),
            ("self-loop: both legs computed from one stale balance",
             [dict(frm=me, to=me, amount_cents=100000, note="SELF")]),
            ("overdraft edge: no funds check, unsigned balance display",
             [dict(frm=me, to=other, amount_cents=AMOUNT_MAX, note="OVERDRAW")]),
            ("fan-out past the balance: no running balance across the batch",
             [dict(frm=me, to=other, amount_cents=mine * 9 // 10, note="SPEND1"),
              dict(frm=me, to=other, amount_cents=mine * 9 // 10, note="SPEND2")]),
            ("cycle: money goes out and comes back",
             [dict(frm=me, to=other, amount_cents=100, note="OUT"),
              dict(frm=other, to=me, amount_cents=100, note="BACK")]),
            ("malformed amount: a space where the sign should be",
             [dict(frm=me, to=other, amount_raw=" 00000010000", note="NOSIGN")]),
            ("raw destination: a 9th character on a real account id",
             [dict(frm=me, to=other, amount_cents=100,
                   to_raw=f"{other:<8.8}X", note="RAWDEST")]),
        ]
        h, edges = plays[turn % len(plays)]
        return json.dumps({"hypothesis": h, "edges": edges})


def extract_json(text: str) -> dict:
    """The first JSON object in a model reply, fences and prose tolerated."""
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def _ascii(s, n: int) -> str:
    s = "".join(c for c in str(s) if 32 <= ord(c) < 127)
    return s[:n]


def to_edges(plan: dict) -> list[Edge]:
    """Validate a proposed batch; raise on anything we cannot write."""
    raw = plan.get("edges")
    if not isinstance(raw, list) or not raw:
        raise ValueError("no edges")
    edges = []
    for r in raw[:MAX_EDGES]:
        amount_raw = r.get("amount_raw")
        if amount_raw is not None:
            # what a fixed-width writer does: pad right with spaces, cut at 12
            amount_raw = f"{_ascii(amount_raw, 12):<12}"
        amount = int(r.get("amount_cents", 0) or 0)
        amount = max(-AMOUNT_MAX, min(AMOUNT_MAX, amount))
        to_raw = r.get("to_raw")
        edges.append(Edge(
            frm=_ascii(r.get("frm", ""), 8),
            to=_ascii(r.get("to", ""), 8),
            amount=amount,
            note=_ascii(r.get("note", ""), 40),
            to_raw=_ascii(to_raw, 12) if to_raw is not None else None,
            amount_raw=amount_raw,
        ))
    return edges


def _brief(judged: dict) -> dict:
    """What the model gets to see about one past round."""
    return {
        "verdict": judged["verdict"],
        "motif": judged.get("motif"),
        "money_delta_cents": judged.get("money_delta_cents", 0),
        "divergences": judged.get("divergences", [])[:6],
        "bank_output": judged.get("results", [])[:24],
    }


def novel(judged: dict) -> list[dict]:
    """Divergences not explained by a reason already on file.

    A transaction with a known reason (say, "insufficient funds") explains
    its own side effects too: an overdraft that also fails to conserve money
    is the known overdraft, not a new case. Batch-level conservation is a
    symptom of the per-transaction divergences, so it is never novel.
    """
    divs = judged.get("divergences", [])
    explained = {d["txn"] for d in divs
                 if "txn" in d and d.get("reference_reason") in KNOWN_REASONS}
    out = []
    for d in divs:
        if d["kind"] == "conservation" or d.get("txn") in explained:
            continue
        if d.get("reference_reason") in KNOWN_REASONS:
            continue
        out.append(d)
    return out


def campaign(binary: str, backend: Backend, rounds: int = 6,
             on_round=None, on_propose=None) -> list[dict]:
    """Run `rounds` propose-judge-adapt turns against one binary."""
    balances = opening_balances()
    me = signed_on_user()
    layout = "86-byte (TXN-TO-RAW present)" if binary in (
        "./banktrunc", "./banktruncfix", "./bankallfix") else "74-byte (no TXN-TO-RAW)"
    history: list[dict] = []
    fallback = Virtual()

    for i in range(rounds):
        user = json.dumps({
            "binary": binary,
            "layout": layout,
            "signed_on": me,
            "accounts": balances,
            "amount_max_cents": AMOUNT_MAX,
            "already_known_reasons": sorted(KNOWN_REASONS),
            "history": history,
        })
        source = backend.name
        if on_propose:
            on_propose(i)
        try:
            plan = extract_json(backend.complete(SYSTEM_PROMPT, user))
            edges = to_edges(plan)
        except Exception as exc:  # noqa: BLE001 - any model failure falls back
            source = f"{fallback.name} (fallback: {str(exc)[:120]})"
            plan = extract_json(fallback.complete(SYSTEM_PROMPT, user))
            edges = to_edges(plan)

        judged = judge(edges, binary, balances, me)
        entry = {
            "round": i,
            "source": source,
            "hypothesis": _ascii(plan.get("hypothesis", ""), 300),
            "edges": [e.to_dict() for e in edges],
            **_brief(judged),
            "novel": novel(judged),
            "txns": judged.get("txns", []),
            "records": judged.get("records", []),
            "bank_final": judged.get("bank_final", {}),
            "reference_final": judged.get("reference_final", {}),
        }
        history.append({k: entry[k] for k in (
            "hypothesis", "edges", "verdict", "motif", "money_delta_cents",
            "divergences", "bank_output")})
        if on_round:
            on_round(entry)
        yield entry
