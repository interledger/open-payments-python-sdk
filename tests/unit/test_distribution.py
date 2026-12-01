"""Archive guards protect the distribution's explicit file allowlists."""

import ntpath
from pathlib import Path, PureWindowsPath
import stat
import tarfile
import zipfile

import pytest

from scripts.check_package import archive_files, verify_archives, verify_type_source


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "a/../escape", "a\\escape", "a//b", "a/./b"]
)
@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_noncanonical_members_are_rejected(tmp_path, name, kind):
    path = tmp_path / ("package.whl" if kind == "wheel" else "package.tar.gz")
    if kind == "wheel":
        with zipfile.ZipFile(path, "w") as archive:
            entry = zipfile.ZipInfo()
            # Keep malformed fixture names unchanged when writing on Windows.
            entry.filename = name
            archive.writestr(entry, b"content")
    else:
        with tarfile.open(path, "w:gz") as archive:
            archive.addfile(tarfile.TarInfo(name))
    with pytest.raises(ValueError, match="Noncanonical"):
        archive_files(path)


@pytest.mark.parametrize(
    ("name", "normalized"), [("a\\escape", "a/escape"), ("a\0escape", "a")]
)
def test_original_zip_names_are_checked_before_normalization(
    tmp_path, monkeypatch, name, normalized
):
    path = tmp_path / "package.whl"
    with zipfile.ZipFile(path, "w") as archive:
        entry = zipfile.ZipInfo()
        entry.filename = name
        archive.writestr(entry, b"content")
    monkeypatch.setattr(zipfile.os, "sep", "\\")
    with zipfile.ZipFile(path) as archive:
        entry = archive.infolist()[0]
        assert entry.orig_filename == name
        assert entry.filename == normalized
    with pytest.raises(ValueError, match="Noncanonical"):
        archive_files(path)


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_links_are_rejected(tmp_path, kind):
    path = tmp_path / ("package.whl" if kind == "wheel" else "package.tar.gz")
    if kind == "wheel":
        with zipfile.ZipFile(path, "w") as archive:
            entry = zipfile.ZipInfo("link")
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(entry, b"target")
    else:
        with tarfile.open(path, "w:gz") as archive:
            entry = tarfile.TarInfo("link")
            entry.type = tarfile.SYMTYPE
            entry.linkname = "target"
            archive.addfile(entry)
    with pytest.raises(ValueError, match="Archive link|Nonregular"):
        archive_files(path)


def test_duplicate_wheel_members_are_rejected(tmp_path):
    path = tmp_path / "package.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("file", b"first")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("file", b"second")
    with pytest.raises(ValueError, match="Duplicate"):
        archive_files(path)


def test_duplicate_sdist_members_are_rejected(tmp_path):
    path = tmp_path / "package.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("package/file"))
        archive.addfile(tarfile.TarInfo("package/file"))
    with pytest.raises(ValueError, match="Duplicate"):
        archive_files(path)


def test_unexpected_wheel_content_is_rejected(tmp_path):
    project = Path(__file__).resolve().parents[2]
    with zipfile.ZipFile(tmp_path / "package.whl", "w") as archive:
        archive.writestr("unexpected-working-file.md", b"private working content")
    (tmp_path / "package.tar.gz").touch()
    with pytest.raises(ValueError, match="Unexpected wheel contents"):
        verify_archives(project, tmp_path)


def test_windows_type_source_accepts_equivalent_directory_spelling(monkeypatch):
    monkeypatch.setattr("scripts.check_package.os.path.normcase", ntpath.normcase)
    verify_type_source(
        "LOG: Parsing C:\\Temp\\venv\\lib\\site-packages\\open_payments_sdk\\__init__.py",
        PureWindowsPath("C:/Temp/venv/Lib/site-packages/open_payments_sdk"),
        PureWindowsPath("D:/checkout/src/open_payments_sdk"),
    )


def test_windows_type_source_rejects_checkout_with_different_spelling(monkeypatch):
    monkeypatch.setattr("scripts.check_package.os.path.normcase", ntpath.normcase)
    with pytest.raises(ValueError, match="Checkout shadows"):
        verify_type_source(
            "LOG: Parsing C:/Temp/venv/Lib/site-packages/open_payments_sdk/__init__.py\n"
            "LOG: Parsing d:/CHECKOUT/src/open_payments_sdk/client.py",
            PureWindowsPath("C:/Temp/venv/Lib/site-packages/open_payments_sdk"),
            PureWindowsPath("D:/checkout/src/open_payments_sdk"),
        )


def test_type_source_rejects_a_different_environment():
    with pytest.raises(ValueError, match="SDK types not loaded"):
        verify_type_source(
            "LOG: Parsing /other/venv/open_payments_sdk/__init__.py",
            Path("/consumer/venv/open_payments_sdk"),
            Path("/checkout/src/open_payments_sdk"),
        )
