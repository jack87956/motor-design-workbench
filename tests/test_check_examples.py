import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts.check_examples import inspect_case


ROOT = Path(__file__).resolve().parents[1]


def test_freshness(tmp_path):
    case = tmp_path/"task_01_reverse"
    out = case/"output"/"1"
    out.mkdir(parents=True)
    for mode, fp, expected in [("mock","v",False), ("real","old",False), ("real","v",True)]:
        (out/"run_meta.json").write_text(json.dumps(dict(mode=mode, code_fingerprint=fp,status="complete",version="1")))
        assert inspect_case(case,"v")[0] == expected


def test_delivered_examples_pass_archive_check():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "check_examples.py")],
        cwd=ROOT, capture_output=True, text=True, encoding="utf8", check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "task_11_reverse_plug_braking" in result.stdout


@pytest.mark.parametrize(("case_name", "filename"), [
    ("task_01_reverse", "validation.json"),
    ("task_07_tank_level_control", "bom.csv"),
])
@pytest.mark.parametrize("missing", [False, True], ids=["modified", "missing"])
def test_archive_check_rejects_modified_or_missing_delivery(tmp_path, case_name, filename, missing):
    case = tmp_path / case_name
    shutil.copytree(ROOT / "examples" / case_name, case)
    assert inspect_case(case, None)[0]
    file, = (case / "output").glob(f"*/{filename}")
    if missing:
        file.unlink()
    else:
        with file.open("ab") as stream:
            stream.write(b"\nchanged")
    assert not inspect_case(case, None)[0]
