import csv
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = [p for p in ROOT.rglob("*.md") if ".git" not in p.parts and ".pytest_cache" not in p.parts]
TEXT_FILES = DOCS + list((ROOT / "workbench").glob("*.py")) + [ROOT / "deploy" / "azure-appservice.sh", ROOT / "deploy" / "gcp-cloudrun.sh"]


def test_no_em_dashes():
    bad = [str(p.relative_to(ROOT)) for p in TEXT_FILES if chr(0x2014) in p.read_text(encoding="utf-8")]
    assert not bad, bad


def test_relative_links_resolve():
    broken = []
    for p in DOCS:
        for t in re.findall(r"\]\(([^)#\s]+)\)", p.read_text(encoding="utf-8")):
            if "://" not in t and not (p.parent / t).exists():
                broken.append(f"{p.relative_to(ROOT)} -> {t}")
    assert not broken, broken


def test_readme_names_reviewer_and_limits():
    text = (ROOT / "README.md").read_text()
    assert "Built with Claude Code, reviewed by Andrew Goldstein" in text
    assert "## Known limits" in text
    assert "Partly run on Azure" in text


def test_vendored_files_name_their_source():
    first = (ROOT / "workbench" / "vendor_risk.py").read_text().splitlines()[0]
    assert re.match(r"# Vendored from andrewgoldsteinnj-code/ai-vendor-risk@[0-9a-f]{7,}", first)


def test_vendored_questions_and_examples_agree():
    ids = [r["id"] for r in csv.DictReader(open(ROOT / "workbench" / "data" / "questions.csv", encoding="utf-8"))]
    assert len(ids) == 34 and len(set(ids)) == 34
    for name in ("scout", "clearpath"):
        rows = list(csv.DictReader(open(ROOT / "workbench" / "data" / "examples" / f"{name}-answers.csv", encoding="utf-8")))
        assert [r["id"] for r in rows] == ids


SCRIPT = ROOT / "deploy" / "azure-appservice.sh"


def test_deploy_script_has_a_budget_gate_and_the_free_plan():
    text = SCRIPT.read_text()
    assert "--sku F1" in text
    assert "budget alert" in text and '[ "$ok" = "yes" ]' in text
    assert text.index("budget alert") < text.index("az group create")
    assert "set -euo pipefail" in text


def test_deploy_script_never_prints_or_stores_the_secret():
    text = SCRIPT.read_text()
    assert "unset SECRET" in text
    for line in text.splitlines():
        if line.strip().startswith(("echo", "printf")):
            assert "SECRET" not in line, line
    assert not re.search(r"(password|secret|key)\s*=\s*['\"][^'\"$]{8,}", text, re.I)


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_deploy_script_parses():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True).returncode == 0


def test_setup_guide_covers_the_budget_before_the_script():
    text = (ROOT / "docs" / "azure-setup.md").read_text()
    assert text.index("Step 2: set the $10 budget") < text.index("Step 4: run the script")
    assert "doesn't stop it" in text


GCP = ROOT / "deploy" / "gcp-cloudrun.sh"


def test_gcp_script_is_private_capped_and_gated():
    text = GCP.read_text()
    assert "--no-allow-unauthenticated" in text and "--allow-unauthenticated" not in text.replace("--no-allow-unauthenticated", "")
    assert "--max-instances 1" in text and "--min-instances 0" in text
    assert "set -euo pipefail" in text
    assert text.index("budget alert") < text.index("gcloud services enable") < text.index("gcloud run deploy")
    assert '[ "$ok" = "yes" ]' in text
    assert "allUsers" not in text and "allAuthenticatedUsers" not in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_gcp_script_parses():
    assert subprocess.run(["bash", "-n", str(GCP)], capture_output=True).returncode == 0


def test_gcp_guide_says_untested_and_budget_first():
    text = (ROOT / "docs" / "gcp-setup.md").read_text()
    assert "has **not been run against a real Google Cloud project end to end" in text
    assert text.index("Step 2: set the $10 budget") < text.index("Step 4: run the script")
    assert "doesn't stop it" in text


def test_dockerfile_runs_as_a_non_root_user_with_no_secrets():
    text = (ROOT / "Dockerfile").read_text()
    assert "USER app" in text and "COPY workbench" in text
    assert not re.search(r"(?im)^(ENV|ARG)\s+\w*(SECRET|TOKEN|KEY|PASSWORD)", text)
