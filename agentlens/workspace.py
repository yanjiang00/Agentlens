"""POSIX workspace access. All file operations are relative to open directories."""

import fnmatch
import hashlib
import os
import secrets
import stat
from contextlib import contextmanager
from dataclasses import dataclass

from . import platforms

MAX_BYTES = 10 * 1024**2
MAX_FILES = 10_000
DIR_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
EXCLUSIONS = (
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".cache", "build", "dist", ".ssh", ".aws", ".env", ".env.*", "*.pem",
    "*.key", "id_rsa", "id_ed25519", ".agentlens-tmp-*",
)


class Refused(Exception):
    """The operation could not be completed safely."""


@dataclass(frozen=True)
class Version:
    digest: str
    size: int
    mode: int


def digest(data):
    return hashlib.sha256(data).hexdigest()


def excluded(name, patterns=EXCLUSIONS):
    if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
        return True
    if not platforms.MACOS:
        return False
    # Keep literal glob matches above. Normalization can change the length of
    # a single character matched by '?' or a character class.
    key = platforms.comparison_key(name)
    return any(fnmatch.fnmatchcase(key, platforms.comparison_key(pattern)) for pattern in patterns)


def validate(path):
    parts = path.split("/")
    if any(p in {"", ".", ".."} or excluded(p) or "\0" in p for p in parts):
        raise Refused(f"Invalid or excluded workspace path {path!r}")
    return parts


def check_spelling(directory, name):
    # A case-only rename can leave the old spelling resolvable on APFS.
    # Never apply a recovery to an alias of the recorded entry.
    if platforms.MACOS and name not in os.listdir(directory):
        try:
            os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        raise Refused(f"Workspace entry spelling changed at {name!r}")


@contextmanager
def parent(root, path):
    *parts, name = validate(path)
    fd = os.dup(root)
    try:
        for part in parts:
            check_spelling(fd, part)
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        check_spelling(fd, name)
        yield fd, name
    finally:
        os.close(fd)


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mode, info.st_nlink,
            info.st_mtime_ns, info.st_ctime_ns)


def read_file(directory, name):
    """Return a version, bytes and a change stamp. Only ENOENT means absence."""
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None, None, None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Refused(f"Expected a regular file with one link at {name!r}")
    if info.st_size > MAX_BYTES:
        raise Refused(f"File too large at {name!r} (limit {MAX_BYTES} bytes)")

    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        if stamp(os.fstat(stream.fileno())) != stamp(info):
            raise Refused(f"File changed before reading {name!r}")
        data = stream.read(MAX_BYTES + 1)
        final = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if len(data) != info.st_size or stamp(final) != stamp(info):
            raise Refused(f"File changed while reading {name!r}")
    return Version(digest(data), len(data), info.st_mode & 0o777), data, stamp(info)


def scan(root, save, extra_exclusions=()):
    versions, skipped = {}, {}

    def visit(directory, prefix):
        initial = stamp(os.fstat(directory))
        for name in sorted(os.listdir(directory)):
            path = prefix + name
            if excluded(name):
                skipped[path] = "excluded by name"
                continue
            if excluded(name, extra_exclusions):
                skipped[path] = "excluded by local rule"
                continue
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                child = os.open(name, DIR_FLAGS, dir_fd=directory)
                try:
                    visit(child, path + "/")
                finally:
                    os.close(child)
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                skipped[path] = "link or special file"
            else:
                if len(versions) >= MAX_FILES:
                    raise Refused(f"Workspace exceeds {MAX_FILES} files")
                version, data, _ = read_file(directory, name)
                if version is None:
                    raise Refused(f"File disappeared during capture at {path!r}")
                save(version, data)
                versions[path] = version
        if stamp(os.fstat(directory)) != initial:
            raise Refused(f"Directory changed during capture at {prefix or '.'!r}")

    visit(root, "")
    return versions, skipped


def replace(directory, name, expected_stamp, target, data):
    """The caller has saved the old contents and journaled its intent."""
    temporary = None
    try:
        if target is not None:
            candidate = ".agentlens-tmp-" + secrets.token_hex(16)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(candidate, flags, 0o600, dir_fd=directory)
            temporary = candidate
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fchmod(fd, target.mode)
                os.fsync(fd)

        check_spelling(directory, name)
        if read_file(directory, name)[2] != expected_stamp:
            raise Refused("File changed during recovery")
        if target is None:
            os.unlink(name, dir_fd=directory)
        elif expected_stamp is None:
            # A concurrent creation must never be replaced.
            os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory,
                    follow_symlinks=False)
            os.unlink(temporary, dir_fd=directory)
            temporary = None
        else:
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            temporary = None
        os.fsync(directory)
    finally:
        if temporary is not None:
            os.unlink(temporary, dir_fd=directory)
