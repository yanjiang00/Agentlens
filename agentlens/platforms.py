"""Host capabilities and conservative comparisons for resolved local paths."""

import sys
import unicodedata
from pathlib import Path

MACOS = sys.platform == "darwin"
LINUX = sys.platform == "linux"


def comparison_key(name):
    # Default APFS treats case and canonical Unicode variants as aliases.
    # Prefer excluding too much on a case-sensitive Mac volume.
    return unicodedata.normalize("NFD", name.casefold()) if MACOS else name


def within(path, directory):
    if MACOS:
        path = Path(comparison_key(str(path)))
        directory = Path(comparison_key(str(directory)))
    return path.is_relative_to(directory)
