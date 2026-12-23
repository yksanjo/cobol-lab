#!/usr/bin/env python3
"""Run the migsem corpus and stream one event per case to events.jsonl.

Same check as migsem/check.sh (build with cobc, run, compare stdout to
expected_output.txt), but each case is emitted live so the experiment
console can show it as it happens. Builds go to a temp folder, not bin/.

Usage: python3 migsem_run.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import attacker

CORPUS = Path(__file__).resolve().parent.parent / "migsem" / "corpus"


def meta_field(meta: str, key: str) -> str:
    """One top-level scalar from meta.yaml (folded > values included)."""
    lines = meta.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"{key}:"):
            v = line.split(":", 1)[1].strip()
            if v in (">-", ">", "|"):
                body = []
                for nxt in lines[i + 1:]:
                    if nxt and not nxt.startswith(" "):
                        break
                    body.append(nxt.strip())
                return " ".join(b for b in body if b)
            return v.strip('"')
    return ""


def run_case(case: Path, build: Path) -> dict:
    src = next(case.glob("*.cbl"))
    meta = (case / "meta.yaml").read_text() if (case / "meta.yaml").exists() else ""
    want = (case / "expected_output.txt").read_text().rstrip("\n")
    exe = build / case.name
    out = {"case": case.name, "hazard": meta_field(meta, "hazard"),
           "translator_failure": meta_field(meta, "expected_failure_type"),
           "want": want}
    c = subprocess.run(["cobc", "-x", "-o", str(exe), str(src)],
                       capture_output=True, text=True)
    if c.returncode != 0:
        return {**out, "status": "compile-error", "got": c.stderr.strip()[:400]}
    r = subprocess.run([str(exe)], cwd=case, capture_output=True, text=True, timeout=20)
    # expected_output.txt is the program's stdout. stderr is kept but not
    # compared: a runtime can add its own noise there (Debian's GnuCOBOL on
    # a Pi prints a libxml version warning on every run).
    got = r.stdout.rstrip("\n")
    res = {**out, "status": "pass" if got == want else "fail", "got": got,
           "stderr": r.stderr.strip()[:400]}
    # naive.py: a plausible line-by-line translation. It must print
    # something else, or the case no longer demonstrates its hazard.
    if (case / "naive.py").exists():
        n = subprocess.run([sys.executable, "-I", "naive.py"], cwd=case,
                           capture_output=True, text=True, timeout=20)
        err = n.stderr.strip().splitlines()
        res["naive"] = n.stdout.rstrip("\n") or (err[-1] if err else "")
        res["naive_crashed"] = n.returncode != 0
        if res["status"] == "pass" and n.stdout.rstrip("\n") == want:
            res["status"] = "naive-agrees"
    return res


def main() -> int:
    attacker.STEP_DELAY = 0.3  # paced, so the console shows cases arriving
    cases = sorted(d for d in CORPUS.iterdir() if d.is_dir())
    attacker.emit(step="migsem-start", cases=len(cases))
    passed = 0
    with tempfile.TemporaryDirectory() as d:
        for case in cases:
            res = run_case(case, Path(d))
            passed += res["status"] == "pass"
            attacker.emit(step="migsem-case", **res)
            print(f"{res['status'].upper():13} {case.name}")
    attacker.emit(step="migsem-done", passed=passed, total=len(cases))
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
