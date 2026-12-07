import pytest

from workbench.__main__ import build


def env(tmp_path, **extra):
    return {"WORKBENCH_DB": str(tmp_path / "sub" / "dir" / "w.db"), **extra}


def test_dev_defaults_make_the_dev_user_a_reviewer(tmp_path):
    wb, cfg = build(env(tmp_path))
    assert cfg.mode == "dev" and cfg.host == "127.0.0.1"
    assert wb.reviewers == {"dev@example.test"}


def test_creates_the_database_folder(tmp_path):
    build(env(tmp_path))
    assert (tmp_path / "sub" / "dir" / "w.db").exists()


def test_easyauth_needs_reviewers(tmp_path):
    with pytest.raises(SystemExit, match="WORKBENCH_REVIEWERS"):
        build(env(tmp_path, WORKBENCH_AUTH="easyauth", HOST="0.0.0.0"))


def test_dev_mode_on_a_public_address_is_refused(tmp_path):
    with pytest.raises(ValueError, match="127.0.0.1"):
        build(env(tmp_path, HOST="0.0.0.0"))


def test_seed_demo_and_second_reviewer_switch(tmp_path):
    wb, _ = build(env(tmp_path, WORKBENCH_SEED_DEMO="1", WORKBENCH_SECOND_REVIEWER="0"))
    assert wb.store.count_requests() == 2 and wb.second_reviewer_for_high is False
    wb2, _ = build(env(tmp_path, WORKBENCH_SEED_DEMO="1"))
    assert wb2.store.count_requests() == 2 and wb2.second_reviewer_for_high is True


def test_googleiam_needs_reviewers_and_an_audience(tmp_path):
    with pytest.raises(SystemExit, match="WORKBENCH_REVIEWERS"):
        build(env(tmp_path, WORKBENCH_AUTH="googleiam", HOST="0.0.0.0", WORKBENCH_AUDIENCE="https://x.a.run.app"))
    with pytest.raises(ValueError, match="WORKBENCH_AUDIENCE"):
        build(env(tmp_path, WORKBENCH_AUTH="googleiam", HOST="0.0.0.0", WORKBENCH_REVIEWERS="r@example.test"))
    wb, cfg = build(env(tmp_path, WORKBENCH_AUTH="googleiam", HOST="0.0.0.0", WORKBENCH_REVIEWERS="r@example.test",
                        WORKBENCH_AUDIENCE="https://x.a.run.app", WORKBENCH_ALLOWED_USERS="U@Example.test, "))
    assert cfg.mode == "googleiam" and cfg.audience == ("https://x.a.run.app",)
    # Reviewers may always sign in; the listed users are added, lower-cased.
    assert cfg.allowed == {"r@example.test", "u@example.test"}
