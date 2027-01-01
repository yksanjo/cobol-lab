#!/usr/bin/env python3
"""equivcheck: does a converted program behave like the original COBOL?

Runs the original COBOL program and a candidate (a Java, Python or any
other rewrite) on the same inputs, and compares everything each one
produces: stdout, exit code, and every file it writes. The verdict comes
from running both programs, never from reading them or from a model.

    # your own program and its conversion, one test case per folder
    python3 verify/equivcheck.py --cobol PAYROLL.cbl \\
        --candidate "java -jar payroll.jar" --inputs cases/ --out report

    # a prebuilt binary (another compiler, or a mainframe export you run)
    python3 verify/equivcheck.py --cobol-binary ./payroll --candidate ...

    # demo: every migsem corpus case against its naive translation
    python3 verify/equivcheck.py --corpus --out report

Inputs: each subfolder of --inputs is one test case. Its files are copied
into a fresh working folder before each program runs, so both read the
same files at the same relative paths. A file named `stdin` in a case is
fed to standard input. With no --inputs, there is one case with no files.

Writes <out>.json and <out>.md: source hashes, compiler version, and per
case the first difference found. Exit code 0 if every case matches, 1 if
any differs, 2 on a setup error.

The candidate command is run as given, with a timeout, in a scratch
folder. Only point it at code you are prepared to run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parent / "migsem" / "corpus"
TIMEOUT = 60


@dataclass
class Run:
    stdout: bytes
    returncode: int | None
    files: dict[str, bytes]
    error: str = ""


@dataclass
class CaseResult:
    case: str
    verdict: str                      # match | differs | error
    differences: list[str] = field(default_factory=list)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def run(cmd: list[str], case_dir: Path | None, scratch: Path) -> Run:
    """Run one program on one case in its own fresh folder."""
    work = Path(tempfile.mkdtemp(dir=scratch))
    if case_dir is not None:
        for p in case_dir.iterdir():
            if p.name == "stdin":
                continue
            dst = work / p.name
            if p.is_dir():
                shutil.copytree(p, dst)
            else:
                shutil.copy2(p, dst)
    stdin = b""
    if case_dir is not None and (case_dir / "stdin").is_file():
        stdin = (case_dir / "stdin").read_bytes()
    before = snapshot(work)
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True,
                           timeout=TIMEOUT, cwd=work)
    except subprocess.TimeoutExpired:
        return Run(b"", None, {}, f"timed out after {TIMEOUT}s")
    except OSError as e:
        return Run(b"", None, {}, f"could not start: {e}")
    after = snapshot(work)
    written = {k: v for k, v in after.items() if before.get(k) != v}
    return Run(p.stdout, p.returncode, written)


def first_diff(a: bytes, b: bytes) -> str:
    la = a.decode("latin-1").splitlines()
    lb = b.decode("latin-1").splitlines()
    for i in range(max(len(la), len(lb))):
        x = la[i] if i < len(la) else "<missing>"
        y = lb[i] if i < len(lb) else "<missing>"
        if x != y:
            return f"line {i + 1}: original {x!r}, candidate {y!r}"
    return "same lines, different bytes (line endings or trailing spaces)"


def compare(case: str, orig: Run, cand: Run) -> CaseResult:
    if orig.error or cand.error:
        return CaseResult(case, "error",
                          [f"original: {orig.error}" if orig.error else "",
                           f"candidate: {cand.error}" if cand.error else ""])
    diffs = []
    if orig.stdout != cand.stdout:
        diffs.append("stdout " + first_diff(orig.stdout, cand.stdout))
    if orig.returncode != cand.returncode:
        diffs.append(f"exit code: original {orig.returncode}, "
                     f"candidate {cand.returncode}")
    for name in sorted(set(orig.files) | set(cand.files)):
        a, b = orig.files.get(name), cand.files.get(name)
        if a is None:
            diffs.append(f"file {name}: written only by the candidate")
        elif b is None:
            diffs.append(f"file {name}: written only by the original")
        elif a != b:
            diffs.append(f"file {name} " + first_diff(a, b))
    return CaseResult(case, "differs" if diffs else "match", diffs)


def compile_cobol(src: Path, flags: list[str], scratch: Path) -> Path:
    out = scratch / "original"
    p = subprocess.run(["cobc", "-x", *flags, "-o", str(out), str(src)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"cobc failed on {src}:\n{p.stderr}")
    return out


def cobc_version() -> str:
    try:
        p = subprocess.run(["cobc", "--version"], capture_output=True, text=True)
        return p.stdout.splitlines()[0] if p.stdout else "unknown"
    except OSError:
        return "cobc not found"


def check(original: list[str], candidate: list[str],
          inputs: Path | None, scratch: Path) -> list[CaseResult]:
    cases = ([d for d in sorted(inputs.iterdir()) if d.is_dir()]
             if inputs else [])
    if not cases:
        return [compare("default", run(original, inputs, scratch),
                        run(candidate, inputs, scratch))]
    return [compare(d.name, run(original, d, scratch),
                    run(candidate, d, scratch)) for d in cases]


def report(title: str, meta: dict, results: list[CaseResult], out: Path):
    total = len(results)
    counts = {v: sum(r.verdict == v for r in results)
              for v in ("match", "differs", "error")}
    data = {"title": title, **meta, "summary": counts,
            "cases": [asdict(r) for r in results]}
    out.with_suffix(".json").write_text(json.dumps(data, indent=2) + "\n")
    lines = [f"# {title}", "",
             f"{counts['match']} of {total} cases match; "
             f"{counts['differs']} differ; {counts['error']} could not run.", ""]
    for k, v in meta.items():
        lines.append(f"- **{k}:** {v}")
    lines += ["", "| Case | Verdict | First difference |", "|---|---|---|"]
    for r in results:
        d = "; ".join(x for x in r.differences if x)[:300].replace("|", "\\|")
        lines.append(f"| `{r.case}` | {r.verdict} | {d} |")
    out.with_suffix(".md").write_text("\n".join(lines) + "\n")
    return counts


def corpus_demo(flags: list[str], out: Path) -> int:
    """Every corpus case with a naive.py, original vs naive translation."""
    results, meta = [], {"compiler": cobc_version(),
                         "run at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "candidate": "each case's naive.py"}
    with tempfile.TemporaryDirectory() as s:
        scratch = Path(s)
        for case in sorted(d for d in CORPUS.iterdir() if d.is_dir()):
            naive = case / "naive.py"
            if not naive.is_file():
                continue
            src = next(case.glob("*.cbl"))
            sub = scratch / case.name
            sub.mkdir()
            binary = compile_cobol(src, flags, sub)
            inputs = sub / "in"
            inputs.mkdir()
            for p in case.iterdir():          # the case's own input files
                if p.name in {"meta.yaml", "expected_output.txt", "naive.py",
                              "bin"} or p.suffix == ".cbl":
                    continue
                (shutil.copytree if p.is_dir() else shutil.copy2)(p, inputs / p.name)
            r = compare(case.name, run([str(binary)], inputs, sub),
                        run([sys.executable, "-I", str(naive)], inputs, sub))
            results.append(r)
    counts = report("equivcheck demo: migsem corpus vs naive translations",
                    meta, results, out)
    print(out.with_suffix(".md").read_text())
    return 1 if counts["differs"] or counts["error"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--cobol", type=Path, help="COBOL source to compile with cobc")
    src.add_argument("--cobol-binary", type=Path, help="prebuilt original program")
    src.add_argument("--corpus", action="store_true",
                     help="demo on the migsem corpus and its naive translations")
    ap.add_argument("--candidate", help="command that runs the converted program")
    ap.add_argument("--inputs", type=Path, help="folder with one subfolder per test case")
    ap.add_argument("--cobc-flags", default="", help='extra flags, e.g. "-std=ibm"')
    ap.add_argument("--out", type=Path, default=Path("equivcheck-report"))
    a = ap.parse_args(argv)
    flags = shlex.split(a.cobc_flags)

    if a.corpus:
        return corpus_demo(flags, a.out)
    if not a.candidate:
        ap.error("--candidate is required")
    if a.inputs and not a.inputs.is_dir():
        ap.error(f"--inputs {a.inputs} is not a folder")

    with tempfile.TemporaryDirectory() as s:
        scratch = Path(s)
        if a.cobol:
            original = str(compile_cobol(a.cobol.resolve(), flags, scratch))
            origin_meta = {"original": f"{a.cobol.name} (sha256 {sha256(a.cobol)})",
                           "compiler": cobc_version() + (f", flags {a.cobc_flags}" if flags else "")}
        else:
            original = str(a.cobol_binary.resolve())
            origin_meta = {"original": f"{a.cobol_binary.name} (sha256 {sha256(a.cobol_binary)})"}
        meta = {**origin_meta, "candidate": a.candidate,
                "run at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        results = check([original], shlex.split(a.candidate),
                        a.inputs.resolve() if a.inputs else None, scratch)
    counts = report("equivcheck report", meta, results, a.out)
    print(a.out.with_suffix(".md").read_text())
    return 1 if counts["differs"] or counts["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
