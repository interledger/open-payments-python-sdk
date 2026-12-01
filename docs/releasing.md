# Preparing a Python SDK release

Use a fresh checkout of the exact reviewed commit. The release candidate must pass the eight Ubuntu/Windows Python 3.10–3.13 test jobs and dependency audit in the [CI workflow](../.github/workflows/test.yml). Review the [change log](../CHANGELOG.md), [migration guide](migration.md), platform support and any live-provider verification separately.

Maintainers select the release version, approve the artifacts and authorize publication. Read the SDK version from `[project].version` in `pyproject.toml` or `poetry version --short`. Check the [PyPI project](https://pypi.org/project/open-payments-sdk/) and [GitHub releases](https://github.com/interledger/open-payments-python-sdk/releases) before choosing a version. Confirm publishing rights; an absent public listing does not establish ownership or reserve a name. Version changes, Git tags, GitHub releases and package uploads are separate maintainer actions.

## Prepare tooling

Use Python 3.12 for these release checks, matching the optional-component CI job. Start a shell without an active virtual environment. Create a separate tooling environment beside the checkout and expose its commands without activating it. Poetry creates the SDK's own `.venv`.

On macOS or Linux:

```bash
python -m venv ../open-payments-release-tools
../open-payments-release-tools/bin/python -m pip install "poetry==2.5.2" "poetry-plugin-export==1.10.2" "pip-audit==2.10.1"
export PATH="$(pwd)/../open-payments-release-tools/bin:$PATH"
export POETRY_VIRTUALENVS_CREATE=true
export POETRY_VIRTUALENVS_IN_PROJECT=true
```

On Windows PowerShell:

```powershell
python -m venv ../open-payments-release-tools
../open-payments-release-tools/Scripts/python.exe -m pip install "poetry==2.5.2" "poetry-plugin-export==1.10.2" "pip-audit==2.10.1"
$release_tools = (Resolve-Path ../open-payments-release-tools/Scripts).Path
$env:PATH = "$release_tools;$env:PATH"
$env:POETRY_VIRTUALENVS_CREATE = "true"
$env:POETRY_VIRTUALENVS_IN_PROJECT = "true"
```

Run the remaining commands from the checkout root. `python` below is the tooling interpreter; `poetry run python` is the project interpreter. Use fresh sibling output directories for each candidate; the directory-creation commands deliberately fail if a previous output directory exists.

```bash
poetry env use python
poetry install --with examples,live --no-interaction
poetry run python -c "import sys; print(sys.executable); print(sys.version); assert sys.version_info[:2] == (3, 12); assert sys.prefix != sys.base_prefix"
poetry check --lock
poetry version --short
```

The printed project interpreter should be inside this checkout's `.venv`. Keep local wallet configuration and signing keys outside the release checkout.

## Verify source and dependencies

```bash
poetry run python scripts/sync_specs.py --check
poetry run python -m black --check src/open_payments_sdk typings scripts/check_package.py tests/typing tests/unit/test_distribution.py
poetry run python -m pyflakes src/open_payments_sdk typings scripts/check_package.py tests/typing tests/unit/test_distribution.py
poetry run python -m mypy
poetry run python -m mypy.stubtest rfc3986_validator --mypy-config-file pyproject.toml
poetry run python -m pytest -ra
```

These tests run offline, including installed optional components. Provider/browser tests remain skipped without their explicit flags; see [running tests](../README.md#running-tests). Review their results separately before making live interoperability claims.

Audit every locked dependency group and current runtime resolution, as CI does:

```bash
python -c "from pathlib import Path; Path('../open-payments-audit').mkdir(exist_ok=False)"
poetry export --all-groups --format pylock.toml --output ../open-payments-audit/pylock.toml
pip-audit --locked --strict --progress-spinner off ../open-payments-audit
pip-audit --strict --progress-spinner off .
```

Resolve audit failures and rerun affected checks before proceeding.

## Build and inspect distributions

```bash
python -c "from pathlib import Path; Path('../open-payments-dist').mkdir(exist_ok=False)"
poetry run python -m build --outdir ../open-payments-dist
poetry run python scripts/check_package.py --dist-dir ../open-payments-dist
python -c "from pathlib import Path; import hashlib; [print(hashlib.sha256(p.read_bytes()).hexdigest(), p.name) for p in sorted(Path('../open-payments-dist').iterdir()) if p.is_file()]"
```

The build frontend uses an isolated backend environment, builds the sdist and then builds the wheel from that sdist. The checker verifies complete archive contents and source bytes, package metadata, licenses, README, bundled specifications and the typing marker. It installs the wheel and runtime dependencies in a separate temporary environment, verifies imports and mocked behavior, and checks valid and invalid consumer typing outside the checkout. Dependency downloads and isolated build tooling require network access; the consumer runtime probe blocks network connections.

Retain the exact source commit, SDK version, both artifact names and SHA-256 digests with the test and audit results. Confirm both artifacts contain only intended release material. If example container inputs changed, build and inspect them separately using synthetic configuration; see the [Docker example](../examples/peer-to-peer/README.md#run-with-docker-compose). Keep its explicit file allowlist current when adding SDK modules or resources.

## Publish after maintainer approval

Obtain approval for the exact commit, version and recorded artifact hashes. Configure the authorized maintainer's credentials using [Poetry's publishing documentation](https://python-poetry.org/docs/repositories/#publishable-repositories). Publish the already checked files:

```bash
poetry publish --repository pypi --dist-dir ../open-payments-dist --no-interaction
```

This command uploads to PyPI. Run it only for the approved release. It omits `--build` so publication uses the reviewed artifacts. A rebuild requires fresh verification and artifact approval. PyPI does not allow reusing distribution filenames from an earlier upload; see the [PyPI file-name policy](https://docs.pypi.org/publishing/troubleshooting/).

After upload, compare the published file digests with the recorded hashes. Create the approved version tag and GitHub release against the same source commit, using the corresponding change notes. Update installation instructions to name a PyPI release only after confirming its files are available.
