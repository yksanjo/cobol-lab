#!/usr/bin/env python3
"""Scaffold, inspect and bless migsem corpus cases.

    python3 migsem/new_case.py new  <case-id> <PROGID>   # folder, program, meta, naive stub
    python3 migsem/new_case.py show <case-id>            # build + run: COBOL output and naive output
    python3 migsem/new_case.py bless <case-id>           # write what the compiler printed as expected

The rule: expected output comes from the compiler, never from memory.
`show` prints it; read it, and only `bless` once it really shows the hazard.
`bless` refuses if naive.py prints the same thing, because then the case
does not demonstrate a translator failure.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

CORPUS = Path(__file__).resolve().parent / "corpus"

COBOL_TEMPLATE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {progid}.
      *--------------------------------------------------------------
      * migsem case {case}: ONE hazard, under 30 lines, DISPLAY only.
      *--------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-X         PIC 9(3) VALUE 0.
       PROCEDURE DIVISION.
           DISPLAY "X: " WS-X
           STOP RUN.
"""

NAIVE_TEMPLATE = '''\
"""What a straightforward line-by-line translation of {progid}.cbl does.

Write it the way a translator (human or model) plausibly would, not as a
straw man. It must print a different answer than the COBOL program.
"""

print("X: 000")
'''

META_TEMPLATE = """\
construct_id: {case}
group: ""
star: false
hazard: >-
  TODO one paragraph: what COBOL does, byte for byte.
expected_failure_type: >-
  TODO what a translator does instead, and why.
dialect: fixed-format
cobc_version: "{cobc}"
source_file: {progid}.cbl
expected_output_file: expected_output.txt
expected_output: ""
naive_file: naive.py
naive_output: ""
build_command: "cobc -x -o bin/{exe} {progid}.cbl"
run_command: "./bin/{exe}"
flag_variants: >-
  TODO what -std=ibm, -debug or other flags change (run them, do not guess).
not_verified: >-
  IBM Enterprise COBOL on z/OS. Untested here.
zos_verified: ""
"""


def cobc_version() -> str:
    out = subprocess.run(["cobc", "--version"], capture_output=True, text=True).stdout
    return out.splitlines()[0].strip() if out else "unknown"


def case_dir(case: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", case):
        sys.exit(f"case id must be kebab-case: {case!r}")
    return CORPUS / case


def build_and_run(d: Path) -> tuple[str, str]:
    src = next(d.glob("*.cbl"))
    with tempfile.TemporaryDirectory() as t:
        exe = Path(t) / "case"
        c = subprocess.run(["cobc", "-x", "-o", str(exe), str(src)],
                           capture_output=True, text=True)
        if c.returncode != 0:
            sys.exit(f"compile failed:\n{c.stderr}")
        r = subprocess.run([str(exe)], cwd=d, capture_output=True, text=True, timeout=20)
    return r.stdout.rstrip("\n"), r.stderr.strip()


def run_naive(d: Path) -> tuple[str, str]:
    if not (d / "naive.py").exists():
        return "", "no naive.py"
    r = subprocess.run([sys.executable, "-I", "naive.py"], cwd=d,
                       capture_output=True, text=True, timeout=20)
    err = r.stderr.strip().splitlines()
    return r.stdout.rstrip("\n"), (err[-1] if err else "")


def yaml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def cmd_new(case: str, progid: str) -> None:
    d = case_dir(case)
    if d.exists():
        sys.exit(f"{d} already exists")
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", progid):
        sys.exit("PROGID: upper case, at most 8 characters")
    d.mkdir(parents=True)
    (d / f"{progid}.cbl").write_text(COBOL_TEMPLATE.format(progid=progid, case=case))
    (d / "naive.py").write_text(NAIVE_TEMPLATE.format(progid=progid))
    (d / "meta.yaml").write_text(META_TEMPLATE.format(
        case=case, progid=progid, exe=progid.lower(), cobc=cobc_version()))
    print(f"created {d}: edit {progid}.cbl, naive.py, meta.yaml; then `show`, then `bless`")


def cmd_show(case: str) -> tuple[str, str]:
    d = case_dir(case)
    if not d.is_dir():
        sys.exit(f"no such case: {case}")
    got, err = build_and_run(d)
    naive, naive_err = run_naive(d)
    print("COBOL stdout:\n" + "\n".join("  | " + l for l in got.splitlines()))
    if err:
        print("COBOL stderr:\n" + "\n".join("  ! " + l for l in err.splitlines()))
    print("naive stdout:\n" + "\n".join("  | " + l for l in naive.splitlines()))
    if naive_err:
        print(f"naive stderr: {naive_err}")
    print("differs:", got != naive)
    return got, naive


def cmd_bless(case: str) -> None:
    d = case_dir(case)
    got, naive = cmd_show(case)
    if got == naive:
        sys.exit("refusing: naive.py prints the same as COBOL, so no hazard is shown")
    meta = (d / "meta.yaml").read_text()
    if "TODO" in meta:
        sys.exit("refusing: meta.yaml still has TODO fields")
    (d / "expected_output.txt").write_text(got + "\n")
    for key, val in (("expected_output", got), ("naive_output", naive)):
        meta = re.sub(rf"^{key}: .*$", lambda _m, k=key, v=val: f"{k}: {yaml_str(v)}",
                      meta, count=1, flags=re.M)
    (d / "meta.yaml").write_text(meta)
    print(f"blessed {case}")


def main(argv: list[str]) -> None:
    if len(argv) >= 3 and argv[0] == "new":
        cmd_new(argv[1], argv[2])
    elif len(argv) == 2 and argv[0] == "show":
        cmd_show(argv[1])
    elif len(argv) == 2 and argv[0] == "bless":
        cmd_bless(argv[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
