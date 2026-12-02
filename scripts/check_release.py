"""Check a release candidate and record the distributions awaiting approval."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


REPOSITORY = "interledger/open-payments-python-sdk"
PROJECT = "open-payments-sdk"
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
JOBS = {"audit"} | {
    f"test ({system}-latest, {version})"
    for system in ("ubuntu", "windows")
    for version in ("3.10", "3.11", "3.12", "3.13")
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def github_get(path):
    require(path.startswith(f"/repos/{REPOSITORY}/"), "Unexpected GitHub endpoint")
    token = os.environ.get("GITHUB_TOKEN")
    require(bool(token), "GitHub read token is required")
    request = Request(
        "https://api.github.com" + path,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "open-payments-sdk-release",
        },
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        raise ValueError(f"GitHub release checks failed (HTTP {error.code})") from None


def check_ci(commit, get):
    prefix = f"/repos/{REPOSITORY}/actions"
    runs = get(
        f"{prefix}/workflows/test.yml/runs?head_sha={commit}"
        "&branch=main&event=push&per_page=100"
    )["workflow_runs"]
    candidates = [
        run
        for run in runs
        if run.get("head_sha") == commit
        and run.get("head_branch") == "main"
        and run.get("event") == "push"
        and run.get("head_repository", {}).get("full_name") == REPOSITORY
    ]
    require(bool(candidates), "No main-branch CI run for the release commit")
    run = max(candidates, key=lambda value: (value["run_number"], value["run_attempt"]))
    require(
        run["status"] == "completed" and run["conclusion"] == "success",
        "The latest candidate CI run must complete successfully",
    )
    run_id = run["id"]
    require(type(run_id) is int and run_id > 0, "Invalid CI run ID")
    response = get(f"{prefix}/runs/{run_id}/jobs?filter=latest&per_page=100")
    jobs = response["jobs"]
    require(
        response["total_count"] == len(jobs) == len(JOBS)
        and {job["name"] for job in jobs} == JOBS
        and all(
            job["status"] == "completed" and job["conclusion"] == "success"
            for job in jobs
        ),
        "All nine candidate CI jobs must pass without skips",
    )
    return run_id


def check_environment(get):
    prefix = f"/repos/{REPOSITORY}/environments/pypi"
    environment = get(prefix)
    require(environment.get("name") == "pypi", "PyPI environment is required")
    require(
        any(
            rule.get("type") == "required_reviewers" and rule.get("reviewers")
            for rule in environment.get("protection_rules", [])
        ),
        "Configure required reviewers for the PyPI environment",
    )
    policy = environment.get("deployment_branch_policy") or {}
    require(
        policy.get("custom_branch_policies") is True
        and policy.get("protected_branches") is False,
        "Restrict the PyPI environment to the main branch",
    )
    policies = get(prefix + "/deployment-branch-policies?per_page=100")
    branches = policies["branch_policies"]
    require(
        policies["total_count"] == len(branches) == 1
        and branches[0].get("name") == "main"
        and branches[0].get("type") == "branch",
        "The only PyPI deployment rule must be branch main",
    )


def check_candidate(environment, project, checkout_commit, clean, get):
    require(
        environment.get("GITHUB_REPOSITORY") == REPOSITORY
        and environment.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and environment.get("GITHUB_REF") == "refs/heads/main",
        "Release preparation must be dispatched from this repository's main branch",
    )
    commit = environment.get("RELEASE_COMMIT", "")
    version = environment.get("RELEASE_VERSION", "")
    require(bool(SHA.fullmatch(commit)), "Use the full lowercase release commit SHA")
    require(
        commit == environment.get("GITHUB_SHA") == checkout_commit,
        "Release commit must match the dispatched main-branch checkout",
    )
    require(clean, "Release checkout must be clean")
    require(bool(VERSION.fullmatch(version)), "Use a stable major.minor.patch version")
    metadata = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    require(
        metadata["name"] == PROJECT and metadata["version"] == version,
        "Release name/version must match project metadata",
    )
    publish = environment.get("RELEASE_PUBLISH")
    require(publish in ("true", "false"), "Explicit publication choice is required")
    run_id = check_ci(commit, get)
    if publish == "true":
        check_environment(get)
    return run_id


def record_distributions(directory, commit, version, run_id, ci_run_id):
    require(bool(SHA.fullmatch(commit)), "Invalid release commit")
    require(bool(VERSION.fullmatch(version)), "Invalid release version")
    require(run_id.isdecimal() and int(run_id) > 0, "Invalid release run ID")
    require(ci_run_id > 0, "Invalid CI run ID")
    require(not directory.is_symlink(), "Distribution directory must not be a link")
    stem = f"open_payments_sdk-{version}"
    names = {f"{stem}-py3-none-any.whl", f"{stem}.tar.gz"}
    paths = list(directory.iterdir())
    require(
        {path.name for path in paths} == names
        and all(path.is_file() and not path.is_symlink() for path in paths),
        "Expected exactly the checked wheel and sdist",
    )
    return {
        "project": PROJECT,
        "version": version,
        "commit": commit,
        "run_id": run_id,
        "ci_run_id": ci_run_id,
        "files": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(paths)
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("candidate")
    manifest = commands.add_parser("manifest")
    manifest.add_argument("--dist-dir", type=Path, required=True)
    manifest.add_argument("--ci-run-id", type=int, required=True)
    args = parser.parse_args()
    if args.command == "candidate":
        project = Path(__file__).resolve().parents[1]
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=project, text=True
        ).strip()
        clean = not subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=project,
            text=True,
        ).strip()
        run_id = check_candidate(os.environ, project, commit, clean, github_get)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"ci_run_id={run_id}\n")
        print(
            f"Candidate CI passed: https://github.com/{REPOSITORY}/actions/runs/{run_id}"
        )
    else:
        record = record_distributions(
            args.dist_dir,
            os.environ["RELEASE_COMMIT"],
            os.environ["RELEASE_VERSION"],
            os.environ["GITHUB_RUN_ID"],
            args.ci_run_id,
        )
        path = args.dist_dir.parent / "release.json"
        with path.open("x", encoding="utf-8", newline="\n") as output:
            output.write(json.dumps(record, indent=2) + "\n")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"manifest_sha256={digest}\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            output.write(
                f"## {PROJECT} {record['version']}\n\n"
                f"Commit: `{record['commit']}`\n\n"
                f"CI: https://github.com/{REPOSITORY}/actions/runs/{record['ci_run_id']}\n\n"
                "Review these exact artifacts before approving the pypi environment.\n\n"
                "| File | SHA-256 |\n| --- | --- |\n"
            )
            for name, value in record["files"].items():
                output.write(f"| `{name}` | `{value}` |\n")
            output.write(f"| `release.json` | `{digest}` |\n")
        print("Recorded the checked distributions and approval hashes")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError) as error:
        print(f"Release check failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
