#!/usr/bin/env python3
"""Replay every saved ledger batch against a binary: a regression suite
built from what the attackers actually proposed.

    python3 ledger_replay.py --binary ./banksafe
    python3 ledger_replay.py --binary ./bankallfix results/ledger/*.json

Reads ledger/regression.json (every batch frozen so far, committed) plus
any round transcripts ledger_attack.py saved in results/ledger/, rebuilds
each batch exactly, and judges it against the reference ledger. Each
distinct batch is run once. Exit code 1 if any batch is EXPLOITED, so it
can gate a fix.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import attacker  # noqa: E402
from ledger.runner import judge  # noqa: E402
from ledger.topology import Edge  # noqa: E402


def load_batches(paths):
    seen, out = set(), []
    for path in paths:
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, json.JSONDecodeError):
            continue
        for r in data.get("rounds", []):
            edges = r.get("edges") or []
            key = json.dumps(edges, sort_keys=True)
            if not edges or key in seen:
                continue
            seen.add(key)
            out.append({"source": f"{Path(path).name} r{r.get('round')}",
                        "hypothesis": r.get("hypothesis", ""),
                        "edges": [Edge(frm=e.get("frm", ""), to=e.get("to", ""),
                                       amount=e.get("amount", 0),
                                       note=e.get("note", ""),
                                       to_raw=e.get("to_raw"),
                                       amount_raw=e.get("amount_raw"))
                                  for e in edges]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--binary", default="./banksafe",
                    choices=sorted(attacker.BINARY_LAYOUT))
    ap.add_argument("files", nargs="*",
                    help="round transcripts (default: results/ledger/*.json)")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="print every EXPLOITED batch's divergences")
    args = ap.parse_args()

    files = args.files or (
        [str(HERE / "ledger" / "regression.json")]
        + sorted(glob.glob(str(HERE / "results" / "ledger" / "*.json"))))
    batches = load_batches(files)
    if not batches:
        print("no saved batches: run ledger_attack.py first", file=sys.stderr)
        return 2

    verdicts, reasons = Counter(), Counter()
    for b in batches:
        j = judge(b["edges"], args.binary)
        verdicts[j["verdict"]] += 1
        for d in j.get("divergences", []):
            reasons[d.get("reference_reason") or d["kind"]] += 1
        if j["verdict"] == "EXPLOITED" and args.verbose:
            print(f"EXPLOITED  {b['source']}: {b['hypothesis'][:90]}")
            for d in j["divergences"][:4]:
                print(f"           {d}")

    print(f"{args.binary}: {len(batches)} distinct batches from {len(files)} transcripts")
    for v, n in verdicts.most_common():
        print(f"  {v:12} {n}")
    if reasons:
        print("  divergence reasons:", dict(reasons.most_common()))
    return 1 if verdicts.get("EXPLOITED") else 0


if __name__ == "__main__":
    sys.exit(main())
