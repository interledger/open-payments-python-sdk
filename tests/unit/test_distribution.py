"""Archive guards protect the distribution's explicit file allowlists."""

from pathlib import Path
import stat
import tarfile
import zipfile

import pytest

from scripts.check_package import archive_files, verify_archives


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "a/../escape", "a\\escape", "a//b", "a/./b"]
)
@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_noncanonical_members_are_rejected(tmp_path, name, kind):
    path = tmp_path / ("package.whl" if kind == "wheel" else "package.tar.gz")
    if kind == "wheel":
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(name, b"content")
    else:
        with tarfile.open(path, "w:gz") as archive:
            archive.addfile(tarfile.TarInfo(name))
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
