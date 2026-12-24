"""The migsem corpus: every case builds, matches what the compiler printed
when it was blessed, and (where it has one) its naive translation differs."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pytest

BANK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BANK_DIR))

import migsem_run  # noqa: E402

CASES = sorted(d for d in migsem_run.CORPUS.iterdir() if d.is_dir())
REQUIRED = ("construct_id", "hazard", "expected_failure_type", "cobc_version",
            "source_file", "expected_output_file")


def test_corpus_is_growing():
    assert len(CASES) >= 16


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_meta_is_complete(case):
    meta = (case / "meta.yaml").read_text()
    for key in REQUIRED:
        assert migsem_run.meta_field(meta, key), f"{case.name}: {key} missing"
    assert "TODO" not in meta
    assert migsem_run.meta_field(meta, "construct_id") == case.name
    assert (case / migsem_run.meta_field(meta, "source_file")).exists()
    src = (case / migsem_run.meta_field(meta, "source_file")).read_text()
    # fixed format: nothing past column 72 except where that is the hazard
    if case.name != "column-72-source-limit":
        assert all(len(l) <= 72 for l in src.splitlines()), case.name


@pytest.mark.skipif(not shutil.which("cobc"), reason="needs GnuCOBOL")
@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_matches_compiler_and_naive_differs(case):
    with tempfile.TemporaryDirectory() as d:
        res = migsem_run.run_case(case, Path(d))
    assert res["status"] == "pass", (res.get("got"), res.get("want"))
    if (case / "naive.py").exists():
        assert res["naive"] != res["want"]
