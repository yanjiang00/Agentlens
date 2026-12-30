"""Check the exact pair of distributions before staging them for publication."""

import argparse
import re
import tarfile
import zipfile
from email.parser import BytesHeaderParser
from pathlib import Path

from agentlens import __version__

STABLE_TAG = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def check(directory, version, tag=None):
    if tag is not None and (tag != f"v{version}" or not STABLE_TAG.fullmatch(tag)):
        raise ValueError(f"Expected a stable tag matching the package version {version}, got {tag!r}")
    stem = f"agentlens_rewind-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    source = directory / f"{stem}.tar.gz"
    if set(directory.iterdir()) != {wheel, source}:
        raise ValueError(f"Expected only {wheel.name} and {source.name} in {directory}")

    def verify(headers):
        meta = BytesHeaderParser().parsebytes(headers)
        if meta["Name"] != "agentlens-rewind" or meta["Version"] != version:
            raise ValueError(f"Expected agentlens-rewind {version} in distribution metadata")

    with zipfile.ZipFile(wheel) as archive:
        verify(archive.read(f"{stem}.dist-info/METADATA"))
    with tarfile.open(source) as archive:
        info = archive.getmember(f"{stem}/PKG-INFO")
        if not info.isfile():
            raise ValueError("Invalid source metadata")
        verify(archive.extractfile(info).read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", help="require a matching stable release tag")
    args = parser.parse_args()
    check(args.directory, __version__, args.tag)
    print(f"Verified agentlens-rewind {__version__} distributions")
