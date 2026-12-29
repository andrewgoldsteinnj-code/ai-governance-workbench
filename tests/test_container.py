"""Build the real image and check what Cloud Run will get. Skipped when Docker is not running."""
import shutil
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _docker_ready(), reason="Docker is not running")


def _run(*args, check=True, timeout=600):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=timeout)


@pytest.fixture(scope="module")
def image():
    tag = "workbench-contract-" + uuid.uuid4().hex[:8]
    try:
        _run("build", "-q", "-t", tag, str(ROOT))
    except subprocess.CalledProcessError as e:
        pytest.fail("image did not build: " + e.stderr[-500:])
    yield tag
    _run("rmi", "-f", tag, check=False)


@pytest.fixture()
def container(image):
    name = "wb-" + uuid.uuid4().hex[:8]
    # The settings deploy/gcp-cloudrun.sh sets, with a made-up audience. Cloud Run sets PORT itself.
    _run("run", "-d", "--name", name, "-e", "PORT=8080", "-e", "HOST=0.0.0.0", "-e", "WORKBENCH_AUTH=googleiam",
         "-e", "WORKBENCH_DB=/tmp/workbench.db", "-e", "WORKBENCH_SEED_DEMO=1",
         "-e", "WORKBENCH_REVIEWERS=riley.reviewer@example.test", "-e", "WORKBENCH_ALLOWED_USERS=riley.reviewer@example.test",
         "-e", "WORKBENCH_AUDIENCE=https://sample.example", "-p", "127.0.0.1::8080", image)
    yield name
    _run("rm", "-f", name, check=False)


def test_the_image_runs_as_a_non_root_user_and_holds_only_the_app(image):
    out = _run("run", "--rm", "--entrypoint", "sh", image, "-c", "id -u; ls /srv; find /srv -name '*.db' -o -name '.env*' | wc -l").stdout.split()
    assert out[0] != "0", "the container runs as root"
    assert out[1:-1] == ["workbench"], "only the workbench package should be in /srv: " + str(out)
    assert out[-1] == "0", "a database or env file is in the image"


def _wait_healthy(container):
    port = _run("port", container, "8080/tcp").stdout.strip().split(":")[-1]
    last = None
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                assert r.status == 200
                return port
        except OSError as e:
            last = e
            time.sleep(0.5)
    logs = _run("logs", container, check=False)
    pytest.fail(f"no health answer: {last}\n{logs.stdout[-400:]}{logs.stderr[-400:]}")


def test_the_container_serves_the_health_check_on_the_port_cloud_run_sets(container):
    assert _wait_healthy(container)


def test_a_request_with_no_google_token_is_not_served(container):
    import urllib.error
    port = _wait_healthy(container)
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3)
    assert e.value.code in (401, 403)
