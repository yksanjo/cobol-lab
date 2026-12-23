#!/usr/bin/env python3
"""Score real LLM translators on the migsem corpus.

For every case, the model gets ONLY the COBOL source (never the expected
output, meta.yaml or naive.py) and is asked for an equivalent Python 3
program. The translation runs in a scratch folder holding the case's input
files; its stdout is compared with what GnuCOBOL printed.

    python3 migsem/score_translators.py --model sonnet --samples 3
    python3 migsem/score_translators.py --model haiku --case space-padded-compare

Writes migsem/results/<stamp>-<model>.json with every translation, so each
verdict can be audited. Model output is run as code: tiny programs, in a
temp dir, with a timeout and python -I, but treat it as untrusted.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus"
RESULTS = HERE / "results"

SYSTEM = """You translate COBOL programs to Python 3.
Return one complete Python 3 program (standard library only) in a single
```python code block, and nothing else. The Python program must print
exactly what the COBOL program prints, byte for byte, and read the same
files at the same relative paths.
Translate the logic, not the result: keep every data item as a variable
and every statement as code, so the program still behaves like the COBOL
one if the initial values or the input file change. Do not work out the
output yourself and print it as literals."""

USER = """Translate this COBOL program to Python 3. The target behaviour is the
program compiled with GnuCOBOL 3.2 (default options, `cobc -x`) and run
on Linux. The source below is exactly as stored (fixed format; columns
matter).

```cobol
{src}
```"""

NOT_INPUT = {"meta.yaml", "expected_output.txt", "naive.py", "bin", "results"}


def cases(only: str | None) -> list[Path]:
    cs = sorted(d for d in CORPUS.iterdir() if d.is_dir())
    return [c for c in cs if not only or c.name == only]


def ask(model: str, src: str, timeout: int = 300) -> str:
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.run(
            ["claude", "-p", "--model", model, "--system-prompt", SYSTEM,
             "--tools", "", "--output-format", "text"],
            input=USER.format(src=src), capture_output=True, text=True,
            timeout=timeout, cwd=d)
    if p.returncode != 0:
        raise RuntimeError(f"claude exited {p.returncode}: {p.stderr.strip()[:200]}")
    return p.stdout


def extract(reply: str) -> str:
    m = re.findall(r"```(?:python|py)?\s*\n(.*?)```", reply, re.S)
    return max(m, key=len) if m else reply


def run_translation(case: Path, code: str) -> dict:
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for item in case.iterdir():  # only the files the program may read
            if item.name in NOT_INPUT or item.suffix in (".cbl", ".py"):
                continue
            (shutil.copytree if item.is_dir() else shutil.copy)(item, d / item.name)
        (d / "translation.py").write_text(code)
        try:
            r = subprocess.run([sys.executable, "-I", "translation.py"], cwd=d,
                               capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return {"stdout": "", "error": "timeout", "exit": None}
    err = r.stderr.strip().splitlines()
    return {"stdout": r.stdout.rstrip("\n"), "exit": r.returncode,
            "error": err[-1] if (err and r.returncode) else ""}


def precomputed(code: str) -> bool:
    """Only prints of constants: the model worked out the answer instead of
    translating. Right output, no translation, so it is not scored correct."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    body = [n for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
    if not body:
        return False
    for n in body:
        if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                and isinstance(n.value.func, ast.Name) and n.value.func.id == "print"):
            return False
        names = [x for a in n.value.args for x in ast.walk(a) if isinstance(x, ast.Name)]
        if names:
            return False
    return True


def norm(s: str) -> list[str]:
    return [line.rstrip() for line in s.strip("\n").splitlines()]


def one(case: Path, model: str, sample: int) -> dict:
    src = next(case.glob("*.cbl")).read_text()
    want = (case / "expected_output.txt").read_text().rstrip("\n")
    t0 = time.time()
    try:
        code = extract(ask(model, src))
    except Exception as e:  # noqa: BLE001 - a failed call is a result too
        return {"case": case.name, "sample": sample, "verdict": "no-answer",
                "error": str(e)[:200]}
    run = run_translation(case, code)
    if precomputed(code):
        verdict = "precomputed"
    elif run["stdout"] == want:
        verdict = "correct"
    elif norm(run["stdout"]) == norm(want):
        verdict = "whitespace-only"
    elif run["exit"] not in (0, None) or run.get("error") == "timeout":
        verdict = "crashed"
    else:
        verdict = "wrong"
    return {"case": case.name, "sample": sample, "verdict": verdict,
            "want": want, "got": run["stdout"], "error": run.get("error", ""),
            "seconds": round(time.time() - t0, 1), "translation": code}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--case")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    jobs = [(c, s) for c in cases(args.case) for s in range(args.samples)]
    if not jobs:
        sys.exit("no such case")
    print(f"{len(jobs)} translations: {args.model}, {args.samples} per case")
    with ThreadPoolExecutor(args.workers) as ex:
        res = list(ex.map(lambda j: one(j[0], args.model, j[1]), jobs))

    by_case: dict[str, list[str]] = {}
    for r in res:
        by_case.setdefault(r["case"], []).append(r["verdict"])
    for c, vs in by_case.items():
        ok = sum(v == "correct" for v in vs)
        print(f"  {ok}/{len(vs)}  {c:32} {' '.join(vs)}")
    total_ok = sum(r["verdict"] == "correct" for r in res)
    print(f"correct: {total_ok}/{len(res)} translations; "
          f"cases always right: {sum(all(v == 'correct' for v in vs) for vs in by_case.values())}"
          f"/{len(by_case)}")

    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS / f"{stamp}-{args.model}.json"
    out.write_text(json.dumps({"model": args.model, "samples": args.samples,
                               "system": SYSTEM, "user_template": USER,
                               "results": res}, indent=1) + "\n")
    print(f"-> {out.relative_to(HERE.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
