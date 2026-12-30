import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.check_release import check


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)

    def packages(self, version, name="agentlens-rewind", source_version=None):
        stem = f"agentlens_rewind-{version}"
        with zipfile.ZipFile(self.dist / f"{stem}-py3-none-any.whl", "w") as archive:
            archive.writestr(f"{stem}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n")
        with tarfile.open(self.dist / f"{stem}.tar.gz", "w:gz") as archive:
            data = f"Name: {name}\nVersion: {source_version or version}\n".encode()
            info = tarfile.TarInfo(f"{stem}/PKG-INFO")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))

    def test_preview_cannot_ship_as_stable(self):
        self.packages("0.1.0.dev3")
        check(self.dist, "0.1.0.dev3")
        for tag in ("v0.1.0", "v0.1.0.dev3", ""):
            with self.assertRaises(ValueError):
                check(self.dist, "0.1.0.dev3", tag)

    def test_release_requires_one_matching_pair(self):
        self.packages("1.2.3")
        check(self.dist, "1.2.3", "v1.2.3")
        with self.assertRaises(ValueError):
            check(self.dist, "1.2.3", "v1.2.4")
        (self.dist / "extra.whl").touch()
        with self.assertRaises(ValueError):
            check(self.dist, "1.2.3", "v1.2.3")

    def test_wrong_project_or_source_version(self):
        for options in ({"name": "agentlens"}, {"source_version": "1.2.2"}):
            self.packages("1.2.3", **options)
            with self.assertRaisesRegex(ValueError, "metadata"):
                check(self.dist, "1.2.3", "v1.2.3")
