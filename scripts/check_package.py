"""Check built archives and an installed SDK outside the checkout."""

import argparse
from collections import Counter
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path, PurePath, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile

from packaging.requirements import Requirement

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


PACKAGE = "open_payments_sdk"
DATA_FILES = {
    "py.typed",
    "process/README.md",
    "_specs/manifest.json",
    "_specs/auth-server.yaml",
    "_specs/resource-server.yaml",
    "_specs/wallet-address-server.yaml",
}
SDIST_FILES = {
    "README.md",
    "LICENSE",
    "PKG-INFO",
    "pyproject.toml",
    "typings/README.md",
    "typings/rfc3986_validator.pyi",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def member_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    require(
        bool(name)
        and "\\" not in name
        and "\0" not in name
        and not path.is_absolute()
        and ".." not in path.parts
        and str(path) == name.rstrip("/"),
        "Noncanonical archive path",
    )
    return path


def archive_files(path: Path) -> dict[str, bytes]:
    files = {}
    seen = set()
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                name = str(member_path(entry.orig_filename))
                require(name not in seen, "Duplicate archive member")
                seen.add(name)
                require(not stat.S_ISLNK(entry.external_attr >> 16), "Archive link")
                if not entry.is_dir():
                    files[name] = archive.read(entry)
    else:
        with tarfile.open(path) as archive:
            for entry in archive.getmembers():
                name = str(member_path(entry.name))
                require(name not in seen, "Duplicate archive member")
                seen.add(name)
                require(entry.isfile() or entry.isdir(), "Nonregular archive member")
                if entry.isfile():
                    stream = archive.extractfile(entry)
                    require(stream is not None, "Unreadable archive member")
                    files[name] = stream.read()
    return files


def verify_archives(project: Path, directory: Path) -> tuple[Path, dict[str, bytes]]:
    wheels = list(directory.glob("*.whl"))
    sdists = list(directory.glob("*.tar.gz"))
    require(len(wheels) == len(sdists) == 1, "Expected one wheel and one sdist")
    wheel, sdist = wheels[0], sdists[0]
    source = project / "src" / PACKAGE
    modules = {
        path.relative_to(source).as_posix()
        for path in source.rglob("*.py")
        if not any(part.startswith(".") for part in path.relative_to(source).parts)
    }
    expected = {
        f"{PACKAGE}/{name}": (source / name).read_bytes()
        for name in modules | DATA_FILES
    }
    require(expected[f"{PACKAGE}/py.typed"] == b"", "Typing marker must be empty")
    config = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    project_metadata = config["project"]
    distribution = project_metadata["name"].replace("-", "_")
    stem = f"{distribution}-{project_metadata['version']}"
    info = f"{stem}.dist-info"
    wheel_files = archive_files(wheel)
    info_files = {
        f"{info}/{name}" for name in ("METADATA", "WHEEL", "RECORD", "licenses/LICENSE")
    }
    require(set(wheel_files) == set(expected) | info_files, "Unexpected wheel contents")
    require(
        all(wheel_files[name] == data for name, data in expected.items()),
        "Wheel source mismatch",
    )
    sdist_files = archive_files(sdist)
    expected_sdist = {f"{stem}/src/{name}": data for name, data in expected.items()}
    expected_sdist.update(
        {
            f"{stem}/{name}": (project / name).read_bytes()
            for name in SDIST_FILES - {"PKG-INFO"}
        }
    )
    metadata = wheel_files[f"{info}/METADATA"]
    expected_sdist[f"{stem}/PKG-INFO"] = metadata
    require(
        sdist_files == expected_sdist, "Unexpected sdist contents or source mismatch"
    )
    message = BytesParser(policy=policy.default).parsebytes(metadata)
    require(message["Metadata-Version"] == "2.4", "Unexpected metadata version")
    for header, field in (
        ("Name", "name"),
        ("Version", "version"),
        ("Requires-Python", "requires-python"),
    ):
        require(message[header] == project_metadata[field], f"Incorrect {header}")
    require(
        message.get_all("Classifier") == project_metadata["classifiers"],
        "Incorrect classifiers",
    )
    require(
        "Typing :: Typed" in message.get_all("Classifier", []),
        "Missing typed classifier",
    )
    require(
        message["License-Expression"] == project_metadata["license"],
        "Incorrect license",
    )
    require(message.get_all("License-File") == ["LICENSE"], "Incorrect license file")
    require(
        wheel_files[f"{info}/licenses/LICENSE"] == (project / "LICENSE").read_bytes(),
        "License mismatch",
    )
    require(
        {Requirement(value) for value in message.get_all("Requires-Dist", [])}
        == {Requirement(value) for value in project_metadata["dependencies"]},
        "Incorrect runtime dependencies",
    )
    require(
        message["Description-Content-Type"] == "text/markdown", "Incorrect README type"
    )
    require(
        metadata.split(b"\n\n", 1)[1]
        == (project / "README.md").read_text(encoding="utf-8").encode("utf-8") + b"\n",
        "README mismatch",
    )
    return wheel, expected


def run(
    command: list[str], cwd: Path, env: dict[str, str], expected_status: int = 0
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True)
    if result.returncode != expected_status:
        diagnostics = "\n".join(
            line for line in result.stderr.splitlines() if not line.startswith("LOG:")
        )
        raise RuntimeError(result.stdout + diagnostics)
    return result


def verify_type_source(
    diagnostics: str, installed: PurePath, checkout: PurePath
) -> None:
    diagnostics = os.path.normcase(diagnostics)
    require(
        os.path.normcase(str(installed / "__init__.py")) in diagnostics,
        "SDK types not loaded from installed wheel",
    )
    require(
        os.path.normcase(str(checkout)) not in diagnostics,
        "Checkout shadows installed SDK",
    )


def verify_consumer(project: Path, wheel: Path, expected: dict[str, bytes]) -> None:
    with tempfile.TemporaryDirectory(prefix="open-payments-consumer-") as temporary:
        work = Path(temporary).resolve()
        environment = work / "venv"
        venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt").create(environment)
        python = environment / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for key in ("PYTHONPATH", "MYPYPATH", "VIRTUAL_ENV"):
            env.pop(key, None)
        wheels = work / "wheels"
        print("Downloading runtime wheels using the project installer", flush=True)
        run(
            [
                sys.executable,
                "-m",
                "pip",
                "--isolated",
                "download",
                "--index-url",
                "https://pypi.org/simple",
                "--only-binary=:all:",
                "--timeout",
                "60",
                "--no-cache-dir",
                "--disable-pip-version-check",
                "--dest",
                str(wheels),
                str(wheel),
            ],
            work,
            env,
        )
        print("Installing built wheel in a separate environment", flush=True)
        run(
            [
                str(python),
                "-m",
                "pip",
                "--isolated",
                "install",
                "--no-index",
                "--find-links",
                str(wheels),
                "--no-compile",
                "--no-cache-dir",
                "--disable-pip-version-check",
                str(wheel),
            ],
            work,
            env,
        )
        query = run(
            [
                str(python),
                "-c",
                "import sysconfig; print(sysconfig.get_paths()['purelib'])",
            ],
            work,
            env,
        )
        site = Path(query.stdout.strip()).resolve()
        require(
            site.is_relative_to(environment.resolve()), "Wrong consumer environment"
        )
        for name, data in expected.items():
            require((site / name).read_bytes() == data, "Installed SDK source mismatch")
        for name in ("consumer.py", "invalid_consumer.py"):
            shutil.copyfile(project / "tests/typing" / name, work / name)
        run(
            [
                str(python),
                "-W",
                "error",
                str(work / "consumer.py"),
                str(site / PACKAGE),
            ],
            work,
            env,
        )
        args = [
            sys.executable,
            "-m",
            "mypy",
            "--config-file=",
            "--strict",
            "--verbose",
            "--no-incremental",
            "--show-error-codes",
            "--no-pretty",
            "--python-executable",
            str(python),
        ]
        for name, status in (("consumer.py", 0), ("invalid_consumer.py", 1)):
            result = run([*args, str(work / name)], work, env, status)
            verify_type_source(result.stderr, site / PACKAGE, project / "src" / PACKAGE)
            if status:
                errors = [
                    line for line in result.stdout.splitlines() if ": error:" in line
                ]
                codes = Counter(re.search(r"\[([^\]]+)\]$", line)[1] for line in errors)
                require(
                    codes == Counter({"arg-type": 10, "assignment": 2}),
                    "Unexpected negative type-check results: " + result.stdout,
                )
        print("Installed runtime and default type contracts passed", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    wheel, expected = verify_archives(project, args.dist_dir.resolve())
    print("Wheel and sdist contents, metadata and source bytes verified", flush=True)
    verify_consumer(project, wheel, expected)


if __name__ == "__main__":
    main()
