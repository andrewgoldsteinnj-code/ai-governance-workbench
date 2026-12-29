"""Deploy-on-merge pipeline checks (DECISIONS D8). Nothing here calls Google Cloud."""
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIPELINE = (ROOT / "cloudbuild.yaml").read_text()
SETUP = (ROOT / "deploy" / "gcp-cloudbuild-setup.sh").read_text()
GUARD = ROOT / "deploy" / "cloudbuild_guard.py"
GUARD_SH = ROOT / "deploy" / "cloudbuild-guard.sh"


def step_ids():
    return re.findall(r"^\s+- id: (\S+)", PIPELINE, re.M)


def test_tests_and_guard_run_before_the_deploy():
    ids = step_ids()
    assert ids == ["tests", "secrets", "deps", "guard-before-read", "guard-before", "build", "push", "deploy",
                   "guard-after-read", "guard-after"]


def test_pipeline_only_changes_the_code():
    deploy = PIPELINE.split("- id: deploy")[1].split("- id:")[0]
    for flag in ("--allow-unauthenticated", "--no-invoker-iam-check", "--set-env-vars", "--update-env-vars",
                 "--remove-env-vars", "--clear-env-vars", "--source", "--service-account", "--ingress"):
        assert flag not in deploy, flag
    assert "--max-instances=1" in deploy
    assert "add-iam-policy-binding" not in PIPELINE and "set-iam-policy" not in PIPELINE


def test_pipeline_logs_and_image_tag():
    assert "logging: CLOUD_LOGGING_ONLY" in PIPELINE
    assert ":${COMMIT_SHA}" in PIPELINE


def test_setup_trigger_is_main_only_without_approval_step():
    # D10: the merge is the review. Only main deploys, and the guard still runs on every build.
    assert "--branch-pattern '^main$'" in SETUP
    create = SETUP.split("gcloud builds triggers create github", 1)[1].split("\nfi", 1)[0]
    assert "--require-approval" not in create
    assert "--build-config cloudbuild.yaml" in SETUP


def test_setup_makes_no_keys_and_no_broad_roles():
    assert "keys create" not in SETUP
    for role in ("roles/owner", "roles/editor", "roles/run.admin", "roles/iam.serviceAccountTokenCreator",
                 "roles/storage.admin"):
        assert role not in SETUP, role
    # Secret Manager rights go only to Google's Cloud Build agent, never to workbench-ci.
    grants = re.findall(r'--member "([^"]+)"[^\n]*\n?[^\n]*--role (roles/secretmanager[.\w]*)', SETUP)
    assert grants == [("serviceAccount:service-${NUM}@gcp-sa-cloudbuild.iam.gserviceaccount.com", "roles/secretmanager.admin")]


def test_setup_conditional_policies_need_condition_none():
    assert "--role roles/iam.serviceAccountUser --condition=None" in SETUP
    project_roles = re.findall(r"for role in ([^;]+);", SETUP)
    assert project_roles == ["roles/logging.logWriter roles/serviceusage.serviceUsageConsumer"]


def test_setup_keeps_the_budget_gate_and_strict_mode():
    assert "set -euo pipefail" in SETUP
    assert "budget alert" in SETUP and '[ "$ok" = "yes" ]' in SETUP


def test_scripts_parse():
    for name in ("gcp-cloudbuild-setup.sh", "cloudbuild-guard.sh"):
        subprocess.run(["bash", "-n", str(ROOT / "deploy" / name)], check=True)


def service(auth="googleiam", allowed="a@example.test", scale="1", iam_disabled=None):
    notes = {} if iam_disabled is None else {"run.googleapis.com/invoker-iam-disabled": iam_disabled}
    env = [{"name": "WORKBENCH_AUTH", "value": auth}, {"name": "WORKBENCH_ALLOWED_USERS", "value": allowed}]
    return {"metadata": {"annotations": notes},
            "spec": {"template": {"metadata": {"annotations": {"autoscaling.knative.dev/maxScale": scale}},
                                  "spec": {"containers": [{"env": env}]}}}}


PRIVATE = {"bindings": [{"role": "roles/run.invoker", "members": ["user:a@example.test"]}]}


def run_guard(tmp_path, svc, policy):
    (tmp_path / "s.json").write_text(json.dumps(svc))
    (tmp_path / "p.json").write_text(json.dumps(policy))
    return subprocess.run([sys.executable, "-I", str(GUARD), str(tmp_path / "s.json"), str(tmp_path / "p.json")],
                          capture_output=True, text=True)


def test_guard_passes_a_private_googleiam_service(tmp_path):
    r = run_guard(tmp_path, service(), PRIVATE)
    assert r.returncode == 0, r.stderr


def test_guard_refuses_public_iam(tmp_path):
    for who in ("allUsers", "allAuthenticatedUsers"):
        policy = {"bindings": [{"role": "roles/run.invoker", "members": ["user:a@example.test", who]}]}
        r = run_guard(tmp_path, service(), policy)
        assert r.returncode == 1 and who in r.stderr


def test_guard_refuses_invoker_check_off(tmp_path):
    r = run_guard(tmp_path, service(iam_disabled="true"), PRIVATE)
    assert r.returncode == 1 and "Invoker check is turned off" in r.stderr


def test_guard_refuses_dev_mode_empty_allowlist_and_scale(tmp_path):
    assert run_guard(tmp_path, service(auth="dev"), PRIVATE).returncode == 1
    assert run_guard(tmp_path, service(allowed=""), PRIVATE).returncode == 1
    assert run_guard(tmp_path, service(scale="5"), PRIVATE).returncode == 1
    assert run_guard(tmp_path, service(scale=None), PRIVATE).returncode == 1


def test_guard_refuses_an_empty_description(tmp_path):
    assert run_guard(tmp_path, {}, {}).returncode == 1


def fake_gcloud(tmp_path, name, svc, policy, describe_fails=False):
    """Runs the read step with a fake gcloud, then the Python check on what it wrote, as the pipeline does."""
    work = tmp_path / name
    bindir = work / "bin"
    bindir.mkdir(parents=True)
    (work / "s.json").write_text(json.dumps(svc))
    (work / "p.json").write_text(json.dumps(policy))
    describe = "exit 1" if describe_fails else f"cat {work}/s.json"
    script = bindir / "gcloud"
    script.write_text("#!/usr/bin/env bash\n"
                      f'case "$*" in *get-iam-policy*) cat {work}/p.json;; *describe*) {describe};; *) exit 2;; esac\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
    out = work / "guard"
    read = subprocess.run(["bash", str(GUARD_SH), "ai-workbench", "us-central1", "p", str(out)],
                          capture_output=True, text=True, env=env)
    if read.returncode:
        return read
    return subprocess.run([sys.executable, "-I", str(GUARD), str(out / "service.json"), str(out / "policy.json")],
                          capture_output=True, text=True)


def test_guard_steps_with_fake_gcloud(tmp_path):
    assert fake_gcloud(tmp_path, "ok", service(), PRIVATE).returncode == 0
    public = {"bindings": [{"role": "roles/run.invoker", "members": ["allUsers"]}]}
    r = fake_gcloud(tmp_path, "public", service(), public)
    assert r.returncode == 1 and "allUsers" in r.stderr
    r = fake_gcloud(tmp_path, "missing", service(), PRIVATE, describe_fails=True)
    assert r.returncode == 1 and "not found" in r.stderr


def test_python_runs_only_in_python_images():
    """Google's slim gcloud image has no python3 (first real run, Dec 7)."""
    for block in PIPELINE.split("- id: ")[1:]:
        if "cloudsdktool" in block:
            assert "python" not in block, block.splitlines()[0]
    assert "python" not in GUARD_SH.read_text().split("set -euo pipefail")[1]


def test_every_image_is_pinned_by_digest():
    images = re.findall(r"^\s+name: (\S+)", PIPELINE, re.M)
    images.append(re.search(r"^FROM (\S+)", (ROOT / "Dockerfile").read_text(), re.M).group(1))
    assert len(images) >= 9
    for image in images:
        assert re.search(r"@sha256:[0-9a-f]{64}$", image), image


def test_scans_run_before_anything_is_built_or_deployed():
    ids = step_ids()
    assert ids.index("secrets") < ids.index("build") and ids.index("deps") < ids.index("build")
    assert "gitleaks" in PIPELINE and "--redact" in PIPELINE
    osv = (ROOT / "deploy" / "cloudbuild-osv.sh").read_text()
    assert "sha256sum -c" in osv and "set -euo pipefail" in osv
    subprocess.run(["bash", "-n", str(ROOT / "deploy" / "cloudbuild-osv.sh")], check=True)
