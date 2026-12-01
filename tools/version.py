import hashlib
import platform
import subprocess
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(root=ROOT):
    digest = hashlib.sha256()
    for pattern in ("agent/*.py","tools/*.py","agent_rules.md","data/*.json","knowledge/*.md","app.py","run_task.py"):
        for file in sorted(root.glob(pattern)):
            digest.update(file.relative_to(root).as_posix().encode() + b"\0" + sha(file).encode())
    return digest.hexdigest()


def git(*args):
    try:
        return subprocess.check_output(["git",*args],cwd=ROOT,stderr=subprocess.DEVNULL,
                                       text=True,timeout=3).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def snapshot():
    status = git("status","--porcelain")
    return dict(code_fingerprint=fingerprint(), git_commit=git("rev-parse","HEAD"),
                git_dirty=None if status is None else bool(status),
                rules_sha256=sha(ROOT/"agent_rules.md"), catalog_sha256=sha(ROOT/"data/catalog.json"),
                schematics_sha256=sha(ROOT/"tools/schematics.py"), python_version=platform.python_version(),
                openai_version=version("openai"))
