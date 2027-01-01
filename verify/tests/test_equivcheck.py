"""equivcheck without a COBOL compiler: small scripts stand in for both
programs, so these tests run anywhere."""

import json
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import equivcheck  # noqa: E402


def script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def cases(root: Path, **files_per_case) -> Path:
    for name, files in files_per_case.items():
        d = root / name
        d.mkdir(parents=True)
        for fname, text in files.items():
            (d / fname).write_text(text)
    return root


READ_AND_WRITE = """
import sys
amount = open("TXN.DAT").read().strip()
open("OUT.DAT", "w").write("MOVED " + amount + "\\n")
print("DONE", amount)
"""


def test_identical_programs_match(tmp_path):
    orig = script(tmp_path / "orig", READ_AND_WRITE)
    cand = script(tmp_path / "cand", READ_AND_WRITE)
    inp = cases(tmp_path / "in", a={"TXN.DAT": "1.00"}, b={"TXN.DAT": "2.50"})
    out = tmp_path / "rep"
    code = equivcheck.main(["--cobol-binary", str(orig), "--candidate", str(cand),
                            "--inputs", str(inp), "--out", str(out)])
    assert code == 0
    data = json.loads(out.with_suffix(".json").read_text())
    assert data["summary"] == {"match": 2, "differs": 0, "error": 0}


def test_stdout_and_written_file_differences_are_reported(tmp_path):
    orig = script(tmp_path / "orig", READ_AND_WRITE)
    cand = script(tmp_path / "cand", READ_AND_WRITE.replace(
        '"MOVED " + amount', '"MOVED " + ("24.00" if amount == "1.00" else amount)'
    ).replace('print("DONE", amount)', 'print("DONE", amount.rstrip("0"))'))
    inp = cases(tmp_path / "in", a={"TXN.DAT": "1.00"}, b={"TXN.DAT": "3"})
    out = tmp_path / "rep"
    code = equivcheck.main(["--cobol-binary", str(orig), "--candidate", str(cand),
                            "--inputs", str(inp), "--out", str(out)])
    assert code == 1
    data = json.loads(out.with_suffix(".json").read_text())
    a, b = data["cases"]
    assert a["verdict"] == "differs"
    assert any(d.startswith("stdout line 1") for d in a["differences"])
    assert any(d.startswith("file OUT.DAT line 1") and "24.00" in d
               for d in a["differences"])
    assert b["verdict"] == "match"
    md = out.with_suffix(".md").read_text()
    assert "1 of 2 cases match; 1 differ" in md


def test_exit_code_and_missing_file(tmp_path):
    orig = script(tmp_path / "orig", 'open("R.DAT","w").write("x")\nraise SystemExit(16)\n')
    cand = script(tmp_path / "cand", "print()\n")
    out = tmp_path / "rep"
    assert equivcheck.main(["--cobol-binary", str(orig), "--candidate", str(cand),
                            "--out", str(out)]) == 1
    diffs = json.loads(out.with_suffix(".json").read_text())["cases"][0]["differences"]
    assert "exit code: original 16, candidate 0" in diffs
    assert "file R.DAT: written only by the original" in diffs


def test_stdin_is_fed_to_both(tmp_path):
    echo = "import sys\nprint(sys.stdin.read().upper())\n"
    orig = script(tmp_path / "orig", echo)
    cand = script(tmp_path / "cand", "import sys\nprint(sys.stdin.read())\n")
    inp = cases(tmp_path / "in", one={"stdin": "alice"})
    out = tmp_path / "rep"
    assert equivcheck.main(["--cobol-binary", str(orig), "--candidate", str(cand),
                            "--inputs", str(inp), "--out", str(out)]) == 1
    d = json.loads(out.with_suffix(".json").read_text())["cases"][0]["differences"][0]
    assert "'ALICE'" in d and "'alice'" in d


def test_a_candidate_that_cannot_start_is_an_error(tmp_path):
    orig = script(tmp_path / "orig", "print(1)\n")
    out = tmp_path / "rep"
    assert equivcheck.main(["--cobol-binary", str(orig), "--candidate",
                            str(tmp_path / "missing"), "--out", str(out)]) == 1
    assert json.loads(out.with_suffix(".json").read_text())["summary"]["error"] == 1
