"""Publication must be tied to passing CI, protected approval and checked bytes."""

from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
import yaml

from scripts import check_release

COMMIT = "a" * 40
VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def candidate(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "open-payments-sdk"\nversion = "1.0.0"\n',
        encoding="utf-8",
    )
    environment = {
        "GITHUB_REPOSITORY": check_release.REPOSITORY,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": COMMIT,
        "RELEASE_COMMIT": COMMIT,
        "RELEASE_VERSION": VERSION,
        "RELEASE_PUBLISH": "false",
    }
    run = {
        "id": 123,
        "head_sha": COMMIT,
        "head_branch": "main",
        "event": "push",
        "head_repository": {"full_name": check_release.REPOSITORY},
        "run_number": 1,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
    }
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success"}
        for name in sorted(check_release.JOBS)
    ]
    protection = {
        "name": "pypi",
        "protection_rules": [
            {"type": "required_reviewers", "reviewers": [{"type": "User", "id": 1}]}
        ],
        "deployment_branch_policy": {
            "custom_branch_policies": True,
            "protected_branches": False,
        },
    }
    branches = [{"name": "main", "type": "branch"}]
    queries = []
    data = SimpleNamespace(
        project=tmp_path,
        environment=environment,
        runs=[run],
        jobs=jobs,
        protection=protection,
        branches=branches,
        queries=queries,
    )

    def get(path):
        queries.append(path)
        assert path.startswith(f"/repos/{check_release.REPOSITORY}/")
        if "/workflows/test.yml/runs?" in path:
            assert f"head_sha={COMMIT}&branch=main&event=push" in path
            return {"workflow_runs": data.runs}
        if "/runs/123/jobs?" in path:
            return {"jobs": data.jobs, "total_count": len(data.jobs)}
        if path.endswith("/environments/pypi"):
            return data.protection
        if "/deployment-branch-policies?" in path:
            return {"branch_policies": data.branches, "total_count": len(data.branches)}
        raise AssertionError("Unexpected GitHub endpoint")

    data.get = get
    data.check = lambda **kwargs: check_release.check_candidate(
        environment,
        tmp_path,
        kwargs.get("commit", COMMIT),
        kwargs.get("clean", True),
        get,
    )
    return data


def test_preparation_does_not_need_publishing_access(candidate):
    assert candidate.check() == 123
    assert len(candidate.queries) == 2
    assert all("environments" not in query for query in candidate.queries)


def test_publication_requires_protected_main_environment(candidate):
    candidate.environment["RELEASE_PUBLISH"] = "true"
    assert candidate.check() == 123
    assert len(candidate.queries) == 4


def test_candidate_cli_records_checked_ci_for_the_build(candidate, monkeypatch):
    monkeypatch.setattr(
        check_release, "__file__", str(candidate.project / "scripts/check_release.py")
    )
    monkeypatch.setattr(check_release, "github_get", candidate.get)
    monkeypatch.setattr(
        check_release.subprocess,
        "check_output",
        lambda command, **kwargs: COMMIT + "\n" if command[1] == "rev-parse" else "",
    )
    for name, value in candidate.environment.items():
        monkeypatch.setenv(name, value)
    output = candidate.project / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(sys, "argv", ["check_release.py", "candidate"])
    check_release.main()
    assert output.read_text(encoding="utf-8") == "ci_run_id=123\n"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("GITHUB_REPOSITORY", "example/fork"),
        ("GITHUB_EVENT_NAME", "pull_request"),
        ("GITHUB_REF", "refs/heads/feature"),
        ("GITHUB_REF", "refs/tags/v1.0.0"),
        ("GITHUB_SHA", "b" * 40),
        ("RELEASE_COMMIT", "A" * 40),
        ("RELEASE_COMMIT", "a" * 7),
        ("RELEASE_COMMIT", "a" * 40 + "\n"),
        ("RELEASE_VERSION", "01.0.0"),
        ("RELEASE_VERSION", "1.0.0rc1"),
        ("RELEASE_VERSION", "1.0.0\nignored"),
        ("RELEASE_VERSION", "2.0.0"),
        ("RELEASE_PUBLISH", ""),
    ],
)
def test_invalid_candidate_fails_before_network(candidate, key, value):
    candidate.environment[key] = value
    with pytest.raises(ValueError):
        candidate.check()
    assert not candidate.queries


@pytest.mark.parametrize("kwargs", [{"commit": "b" * 40}, {"clean": False}])
def test_checkout_must_match_clean_candidate(candidate, kwargs):
    with pytest.raises(ValueError):
        candidate.check(**kwargs)
    assert not candidate.queries


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("head_sha", "b" * 40),
        ("head_branch", "feature"),
        ("event", "pull_request"),
        ("head_repository", {"full_name": "example/fork"}),
        ("status", "in_progress"),
        ("conclusion", "failure"),
    ],
)
def test_unrelated_or_unsuccessful_ci_is_rejected(candidate, field, value):
    candidate.runs[0][field] = value
    with pytest.raises(ValueError):
        candidate.check()


def test_newer_pending_ci_does_not_fall_back_to_old_success(candidate):
    newer = deepcopy(candidate.runs[0])
    newer.update(run_number=2, status="queued", conclusion=None)
    candidate.runs.append(newer)
    with pytest.raises(ValueError, match="latest candidate CI"):
        candidate.check()


@pytest.mark.parametrize(
    "change", ["missing", "skipped", "failed", "duplicate", "extra"]
)
def test_every_required_ci_job_must_pass(candidate, change):
    if change == "missing":
        candidate.jobs.pop()
    elif change == "skipped":
        candidate.jobs[0]["conclusion"] = "skipped"
    elif change == "failed":
        candidate.jobs[0]["conclusion"] = "failure"
    elif change == "duplicate":
        candidate.jobs[0] = deepcopy(candidate.jobs[1])
    else:
        candidate.jobs.append(
            {"name": "extra", "status": "completed", "conclusion": "success"}
        )
    with pytest.raises(ValueError, match="All nine"):
        candidate.check()


@pytest.mark.parametrize(
    "change",
    [
        "no_reviewers",
        "empty_reviewers",
        "no_policy",
        "wildcard",
        "tag",
        "extra_branch",
    ],
)
def test_publication_fails_without_required_environment_protection(candidate, change):
    candidate.environment["RELEASE_PUBLISH"] = "true"
    if change == "no_reviewers":
        candidate.protection["protection_rules"] = []
    elif change == "empty_reviewers":
        candidate.protection["protection_rules"][0]["reviewers"] = []
    elif change == "no_policy":
        candidate.protection["deployment_branch_policy"] = None
    elif change == "wildcard":
        candidate.branches[0]["name"] = "*"
    elif change == "tag":
        candidate.branches[0]["type"] = "tag"
    else:
        candidate.branches.append({"name": "other", "type": "branch"})
    with pytest.raises(ValueError):
        candidate.check()


def test_api_errors_do_not_expose_read_token(monkeypatch, capsys):
    token = "private-test-read-token"
    monkeypatch.setenv("GITHUB_TOKEN", token)

    def open_request(request, timeout):
        assert request.full_url.startswith("https://api.github.com/repos/")
        assert request.get_header("Authorization") == "Bearer " + token
        assert timeout == 30
        raise HTTPError(request.full_url, 403, token, {}, io.BytesIO(token.encode()))

    monkeypatch.setattr(
        check_release,
        "build_opener",
        lambda *args: SimpleNamespace(open=open_request),
    )
    with pytest.raises(ValueError, match="HTTP 403") as caught:
        check_release.github_get(f"/repos/{check_release.REPOSITORY}/environments/pypi")
    assert token not in str(caught.value)
    assert token not in capsys.readouterr().out
    assert (
        check_release.NoRedirect().redirect_request(
            None, None, 302, "", {}, "https://example.com"
        )
        is None
    )


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "release-bundle"
    directory = root / "dist"
    directory.mkdir(parents=True)
    stem = f"open_payments_sdk-{VERSION}"
    (directory / (stem + "-py3-none-any.whl")).write_bytes(b"checked wheel")
    (directory / (stem + ".tar.gz")).write_bytes(b"checked sdist")
    record = check_release.record_distributions(directory, COMMIT, VERSION, "456", 123)
    manifest = root / "release.json"
    manifest.write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return SimpleNamespace(
        root=root,
        directory=directory,
        manifest=manifest,
        record=record,
        digest=hashlib.sha256(manifest.read_bytes()).hexdigest(),
    )


def test_manifest_records_exact_distribution_hashes(bundle):
    assert bundle.record["project"] == "open-payments-sdk"
    assert bundle.record["commit"] == COMMIT
    assert bundle.record["version"] == VERSION
    assert bundle.record["ci_run_id"] == 123
    for path in bundle.directory.iterdir():
        assert (
            bundle.record["files"][path.name]
            == hashlib.sha256(path.read_bytes()).hexdigest()
        )


def test_manifest_cli_records_approval_hashes_without_overwriting(bundle, monkeypatch):
    bundle.manifest.unlink()
    environment = {
        "RELEASE_COMMIT": COMMIT,
        "RELEASE_VERSION": VERSION,
        "GITHUB_RUN_ID": "456",
        "GITHUB_OUTPUT": str(bundle.root.parent / "output"),
        "GITHUB_STEP_SUMMARY": str(bundle.root.parent / "summary"),
    }
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_release.py",
            "manifest",
            "--dist-dir",
            str(bundle.directory),
            "--ci-run-id",
            "123",
        ],
    )
    check_release.main()
    digest = hashlib.sha256(bundle.manifest.read_bytes()).hexdigest()
    assert Path(environment["GITHUB_OUTPUT"]).read_text(encoding="utf-8") == (
        f"manifest_sha256={digest}\n"
    )
    summary = Path(environment["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8")
    assert COMMIT in summary and VERSION in summary and digest in summary
    assert all(value in summary for value in bundle.record["files"].values())
    with pytest.raises(FileExistsError):
        check_release.main()
    assert hashlib.sha256(bundle.manifest.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("change", ["extra_file", "wrong_version", "directory"])
def test_manifest_rejects_unexpected_distributions(bundle, change):
    if change == "extra_file":
        (bundle.directory / "extra.txt").write_text("unexpected", encoding="utf-8")
    elif change == "wrong_version":
        path = next(bundle.directory.glob("*.whl"))
        path.rename(path.with_name(path.name.replace("1.0.0", "0.1.0")))
    else:
        path = next(bundle.directory.glob("*.whl"))
        path.unlink()
        path.mkdir()
    with pytest.raises(ValueError, match="exactly the checked"):
        check_release.record_distributions(
            bundle.directory, COMMIT, VERSION, "456", 123
        )


def workflow():
    return yaml.load(
        (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


def publisher_environment(bundle):
    # Windows subprocesses need SystemRoot for side-by-side DLL loading.
    environment = {
        name: os.environ[name]
        for name in ("SYSTEMROOT", "WINDIR")
        if name in os.environ
    }
    environment.update(
        RELEASE_COMMIT=COMMIT,
        RELEASE_VERSION=VERSION,
        GITHUB_RUN_ID="456",
        RELEASE_MANIFEST_SHA256=bundle.digest,
    )
    return environment


def test_workflow_requires_explicit_publish_and_limits_oidc_permission():
    value = workflow()
    assert set(value["on"]) == {"workflow_dispatch"}
    assert value["on"]["workflow_dispatch"]["inputs"]["publish"]["default"] == "false"
    assert "id-token" not in value["permissions"]
    build = value["jobs"]["build"]
    publish = value["jobs"]["publish"]
    assert publish["if"] == "inputs.publish" and publish["needs"] == "build"
    assert publish["environment"]["name"] == "pypi"
    assert publish["permissions"] == {"actions": "read", "id-token": "write"}
    assert not any("checkout" in step.get("uses", "") for step in publish["steps"])
    assert build["steps"][0]["with"]["persist-credentials"] == "false"


@pytest.mark.parametrize(
    "change",
    [
        None,
        "wheel_bytes",
        "manifest_bytes",
        "commit",
        "run",
        "extra_root",
        "extra_dist",
        "missing_dist",
    ],
)
def test_actual_publish_step_rechecks_bytes_and_candidate(bundle, change):
    environment = publisher_environment(bundle)
    if change == "wheel_bytes":
        next(bundle.directory.glob("*.whl")).write_bytes(b"changed")
    elif change == "manifest_bytes":
        bundle.manifest.write_bytes(bundle.manifest.read_bytes() + b" ")
    elif change == "commit":
        environment["RELEASE_COMMIT"] = "b" * 40
    elif change == "run":
        environment["GITHUB_RUN_ID"] = "789"
    elif change == "extra_root":
        (bundle.root / "extra.txt").write_text("unexpected", encoding="utf-8")
    elif change == "extra_dist":
        (bundle.directory / "extra.txt").write_text("unexpected", encoding="utf-8")
    elif change == "missing_dist":
        next(bundle.directory.glob("*.whl")).unlink()
    step = next(
        step
        for step in workflow()["jobs"]["publish"]["steps"]
        if step["name"] == "Verify approved distribution bytes"
    )
    command = step["run"].split("\n", 1)[1].rsplit("\nPY", 1)[0]
    result = subprocess.run(
        [sys.executable, "-I", "-c", command],
        cwd=bundle.root.parent,
        env=environment,
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) == (change is None), result.stderr


def test_actual_publish_step_rejects_symlink(bundle):
    if os.name == "nt":
        pytest.skip("Creating filesystem symlinks requires Windows privileges")
    path = next(bundle.directory.glob("*.whl"))
    original = path.read_bytes()
    target = bundle.root.parent / "outside.whl"
    target.write_bytes(original)
    path.unlink()
    path.symlink_to(target)
    environment = publisher_environment(bundle)
    step = next(
        step
        for step in workflow()["jobs"]["publish"]["steps"]
        if step["name"] == "Verify approved distribution bytes"
    )
    command = step["run"].split("\n", 1)[1].rsplit("\nPY", 1)[0]
    result = subprocess.run(
        [sys.executable, "-I", "-c", command],
        cwd=bundle.root.parent,
        env=environment,
        capture_output=True,
    )
    assert result.returncode != 0
