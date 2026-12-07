"""Repo template checks (DECISIONS D1)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = list((ROOT / ".github" / "workflows").glob("*.yml"))


def test_actions_pinned_to_full_sha():
    for wf in WORKFLOWS:
        for ref in re.findall(r"uses:\s*([^\s#]+)", wf.read_text()):
            assert re.search(r"@[0-9a-f]{40}$", ref), f"{wf.name}: {ref} is not SHA-pinned"


def test_workflow_token_is_read_only():
    for wf in WORKFLOWS:
        text = wf.read_text()
        assert re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", text, re.M), wf.name
        assert "write" not in text.split("jobs:")[0], wf.name


def test_codeowners_covers_sensitive_paths():
    text = (ROOT / ".github" / "CODEOWNERS").read_text()
    for path in ("/.github/", "/tests/", "/.claude/"):
        assert re.search(rf"^{re.escape(path)}\s+@\S+", text, re.M), path


def test_dev_requirements_pinned():
    for line in (ROOT / "requirements-dev.txt").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            assert "==" in line, line


def test_no_secret_files_tracked():
    bad = [p for p in ROOT.rglob("*") if ".git" not in p.parts and (p.name.startswith(".env") or p.suffix in {".pem", ".key"})]
    assert not bad, bad


def test_database_and_zip_files_are_ignored():
    ignore = (ROOT / ".gitignore").read_text()
    for pattern in ("*.db", "*.zip"):
        assert pattern in ignore


def test_runtime_code_uses_only_the_standard_library():
    import sys
    stdlib = set(sys.stdlib_module_names)
    for path in (ROOT / "workbench").glob("*.py"):
        for line in path.read_text().splitlines():
            m = re.match(r"\s*(?:from|import)\s+([A-Za-z_][\w]*)", line)
            if m and not line.lstrip().startswith("from ."):
                assert m.group(1) in stdlib or m.group(1) == "workbench", f"{path.name}: {line.strip()}"
