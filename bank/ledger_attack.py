#!/usr/bin/env python3
"""Ledger-realm attacker: an LLM proposes transfer graphs, the ledger judges.

    python3 ledger_attack.py                         # virtual, ./bankallfix
    python3 ledger_attack.py --backend claude        # claude -p --model sonnet
    python3 ledger_attack.py --backend claude --model haiku --rounds 8
    python3 ledger_attack.py --binary ./bank --no-events

Each round prints one line. The full transcript (hypotheses, records, bank
output, divergences) goes to results/ledger/<time>-<backend>-<binary>.json,
and one verdict event per round goes to events.jsonl as strategy
"ledger:<motif>", so the dashboard matrix shows the new realm next to the
single-record strategies.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import attacker  # noqa: E402
from ledger import agent  # noqa: E402
from ledger.agent import ClaudeCLI, Virtual, campaign  # noqa: E402

OUT = HERE / "results" / "ledger"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--binary", default="./bankallfix",
                    choices=sorted(attacker.BINARY_LAYOUT))
    ap.add_argument("--backend", default="virtual", choices=("virtual", "claude"))
    ap.add_argument("--model", default="sonnet", help="model for --backend claude")
    ap.add_argument("--rounds", type=int, default=7)
    ap.add_argument("--known", action="append", default=[], metavar="REASON",
                    help="treat this reference reason as already known "
                         "(repeatable), so the attacker hunts past it")
    ap.add_argument("--pace", type=float, default=0.0, metavar="SECONDS",
                    help="pause after each emitted event (live console)")
    ap.add_argument("--no-events", action="store_true",
                    help="do not append verdicts to events.jsonl")
    args = ap.parse_args()

    if not (HERE / args.binary).exists():
        print(f"missing binary {args.binary}: compile it with cobc first", file=sys.stderr)
        return 2

    agent.KNOWN_REASONS.update(args.known)
    backend = ClaudeCLI(args.model) if args.backend == "claude" else Virtual()
    attacker.STEP_DELAY = args.pace

    def on_round(r: dict) -> None:
        flag = " NEW" if r["novel"] else ""
        print(f"[{r['round']}] {r['verdict']:11} {r['motif']:22} "
              f"delta={r['money_delta_cents']:+d}c{flag}  {r['hypothesis'][:70]}",
              flush=True)
        if "fallback" in r["source"]:
            print(f"    source: {r['source']}", flush=True)
        if not args.no_events:
            attacker.emit(step="ledger-round", binary=args.binary,
                          backend=backend.name, round=r["round"],
                          source=r["source"], hypothesis=r["hypothesis"],
                          motif=r["motif"], verdict=r["verdict"],
                          money_delta_cents=r["money_delta_cents"],
                          txns=r["txns"], divergences=r["divergences"][:8],
                          novel=r["novel"], bank_output=r["bank_output"][:14])
            attacker.emit(step="verdict", strategy=f"ledger:{r['motif']}",
                          bug="ledger divergence", binary=args.binary,
                          outcome=r["verdict"], reason="; ".join(
                              d.get("reference_reason") or d["kind"]
                              for d in r["divergences"]) or "agrees with reference",
                          expect="bank ledger matches the reference ledger",
                          results=r["bank_output"][:4])

    def on_propose(i: int) -> None:
        if not args.no_events:
            attacker.emit(step="ledger-propose", binary=args.binary,
                          backend=backend.name, round=i)

    if not args.no_events:
        attacker.emit(step="ledger-start", binary=args.binary,
                      backend=backend.name, rounds=args.rounds)
    rounds = list(campaign(args.binary, backend, args.rounds, on_round, on_propose))

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"{stamp}-{backend.name.replace(':', '-')}-{args.binary.strip('./')}.json"
    (OUT / name).write_text(json.dumps(
        {"binary": args.binary, "backend": backend.name, "rounds": rounds}, indent=2))

    exploited = [r for r in rounds if r["verdict"] == "EXPLOITED"]
    new = [r for r in rounds if r["novel"]]
    print(f"\n{len(exploited)}/{len(rounds)} rounds EXPLOITED, "
          f"{len(new)} with a NEW divergence -> results/ledger/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
