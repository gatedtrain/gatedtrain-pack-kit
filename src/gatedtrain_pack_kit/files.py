"""Pinned, atomic file handling: destinations are never written through a link and never hold bytes the caller did not pin.

Sources are followed through links by default (a model snapshot is a directory of links) but are always hash-checked.

These raise plain exceptions (`NotRegular`, `PinMismatch`, `ChangedDuringCopy`); the pack maps them to its own refusal
rule, so the kit owns no rule id.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from pathlib import Path

CHUNK = 1 << 20
FILE_MODE = 0o644


class FileProblem(Exception):
    """Base of every refusal the kit's file helpers raise: a pack maps this one class (or the subclasses it needs) to
    its own rule id."""


class NotRegular(FileProblem):
    """The source is not a regular file (a directory, a FIFO, a device, or a link where links are not followed)."""


class PinMismatch(FileProblem):
    """The source's hash differs from the pinned one."""


class ChangedDuringCopy(FileProblem):
    """What was installed could not be shown to be the pinned bytes: the bytes written differ from the pin, or the
    temporary file or the installed file was replaced under us. The exception holds the hash of the bytes written. Nothing
    unverified stays at the destination: a temporary file is removed, and an installed file that fails its check after the
    rename is removed too, so a destination that existed before is then gone (`replace_file`)."""


class IOProblem(FileProblem):
    """An operating-system error while reading or writing; the message names the file and the error, never the
    directory."""


class TooLarge(FileProblem):
    """The file is longer than the limit the caller gave."""


def sha256_path(path: Path | str, *, follow: bool = True) -> str | None:
    """`sha256:<hex>` of a regular file, None when what the open finds is not one. Unless `follow`, a link raises
    OSError (O_NOFOLLOW)."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW))
    if not stat.S_ISREG(os.fstat(fd).st_mode):        # before fdopen: fdopen of a directory descriptor raises
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _open_regular(path: Path | str, *, follow: bool) -> int:
    """A read-only descriptor of a regular file: never waits for a FIFO writer (O_NONBLOCK), refuses a link unless
    `follow`, refuses anything that is not a regular file. `NotRegular` names the file, never a directory path."""
    name = Path(path).name
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | (0 if follow else os.O_NOFOLLOW))
    except OSError as exc:
        if exc.errno == errno.ELOOP:                       # O_NOFOLLOW met a link
            raise NotRegular(name) from None
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotRegular(name)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_prefix(path: Path | str, limit: int, *, follow: bool = False) -> tuple[bytes, bool]:
    """`(first bytes, more)`: at most `limit` bytes of a regular file and whether the file goes on. It never holds more
    than `limit + 1` bytes, never waits for a FIFO and, unless `follow`, refuses a link (`NotRegular`). The length is
    what the read returns, not what `st_size` claims."""
    if limit < 0:
        raise ValueError("limit must not be negative")
    with os.fdopen(_open_regular(path, follow=follow), "rb") as f:
        data = f.read(limit + 1)
    return data[:limit], len(data) > limit


def read_bounded(path: Path | str, max_bytes: int, *, follow: bool = False) -> bytes:
    """The whole content of a regular file of at most `max_bytes`; `TooLarge` when it is longer, `NotRegular` when it is
    not a regular file (or is a link and not `follow`)."""
    data, more = read_prefix(path, max_bytes, follow=follow)
    if more:
        raise TooLarge(Path(path).name)
    return data


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def same_file(path: Path, sha256: str) -> bool:
    """`path` is a regular file of mode 0644 (not a link) whose content has this hash."""
    try:
        st = os.lstat(path)
        return (stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == FILE_MODE
                and sha256_path(path, follow=False) == sha256)
    except OSError:
        return False


def _same_inode(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) and stat.S_ISREG(b.st_mode) and b.st_nlink == 1


def replace_file(dst: Path, write, expect: str | None = None) -> str:
    """`dst` replaced (never through a link) by a mode 0644 file that `write(f, h)` fills while updating the hash `h`.
    Returns the new content's `sha256:`. With `expect` the file is installed only when its hash is `expect`; otherwise
    nothing is installed and `ChangedDuringCopy` is raised. `IOProblem` for an operating-system error.

    The temporary file has a random name, is created `O_EXCL|O_NOFOLLOW` through a descriptor of the destination
    directory, is chmod-ed by descriptor, and is checked to be the same inode, a regular file with one link, just
    before and just after the rename; the file and the directory are synced. Precondition (not enforced): no hostile
    process writes into the destination directory. The identity checks narrow that race to the instant between the
    last check and `rename`, they cannot close it (Linux has no rename by descriptor); an installed file that fails
    the check afterwards is removed and refused."""
    dst = Path(dst)
    name = dst.name
    try:
        dfd = os.open(dst.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        raise IOProblem(f"{name}: {os.strerror(exc.errno or 0)}") from None
    tmp = f".{name}.{os.urandom(8).hex()}.tmp"
    installed = False
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, FILE_MODE, dir_fd=dfd)
    except OSError as exc:
        os.close(dfd)
        raise IOProblem(f"{name}: {os.strerror(exc.errno or 0)}") from None
    try:
        h = hashlib.sha256()
        with os.fdopen(fd, "wb") as f:
            write(f, h)
            f.flush()
            os.fchmod(f.fileno(), FILE_MODE)
            os.fsync(f.fileno())
            ident = os.fstat(f.fileno())
        got = "sha256:" + h.hexdigest()
        if expect is not None and got != expect:
            raise ChangedDuringCopy(got)
        if not _same_inode(ident, os.stat(tmp, dir_fd=dfd, follow_symlinks=False)):
            raise ChangedDuringCopy(got)
        os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        installed = True
        if not _same_inode(ident, os.stat(name, dir_fd=dfd, follow_symlinks=False)):
            os.unlink(name, dir_fd=dfd)
            raise ChangedDuringCopy(got)
        os.fsync(dfd)
    except OSError as exc:
        _discard(dfd, tmp, name if installed else None)
        raise IOProblem(f"{name}: {os.strerror(exc.errno or 0)}") from None
    except BaseException:
        _discard(dfd, tmp, None)
        raise
    finally:
        os.close(dfd)
    return got


def _discard(dfd: int, tmp: str, installed: str | None) -> None:
    """Remove the temporary file (and an installed file that failed after the rename), ignoring a missing one."""
    for n in (tmp,) + ((installed,) if installed else ()):
        try:
            os.unlink(n, dir_fd=dfd)
        except OSError:
            pass


def write_bytes(dst: Path, data: bytes) -> None:
    """`dst` holds `data` (mode 0644). An identical file is left as it is (same inode and mtime), so a job that mounts
    it keeps its key (large inputs are fingerprinted by size and mtime)."""
    if same_file(dst, sha256_bytes(data)):
        return

    def write(f, h):
        f.write(data)
        h.update(data)
    replace_file(dst, write)


def copy_file(src: Path, dst: Path, expect: str, *, max_bytes: int | None = None) -> str:
    """`dst` a mode 0644 copy of the file `src` that hashes to `expect` (`sha256:<hex>`: the pin is not optional, and
    `copy_file_unpinned` is the separate, explicit call without one). Returns the copy's `sha256:`. The source is
    read once, through one descriptor, and hashed while it is copied; `dst` is left as it is when it already holds
    those bytes (the source is still hashed). `NotRegular` when the source is not a regular file, `PinMismatch` when it
    is not the pinned file, `ChangedDuringCopy` when it changed while it was copied, `TooLarge` over `max_bytes`,
    `IOProblem` for an operating-system error. Messages name the file, never its content."""
    if not (isinstance(expect, str) and expect.startswith("sha256:")):
        raise TypeError("expect must be a 'sha256:<hex>' string; use copy_file_unpinned for a copy without a pin")
    name = Path(src).name
    try:
        fd = _open_regular(src, follow=True)
    except OSError as exc:
        raise IOProblem(f"{name}: {os.strerror(exc.errno or 0)}") from None
    with os.fdopen(fd, "rb") as fi:
        if max_bytes is not None and os.fstat(fd).st_size > max_bytes:
            raise TooLarge(name)
        if same_file(dst, expect):                       # nothing to write; still prove the source is the pinned file
            h = hashlib.sha256()
            total = 0
            for chunk in iter(lambda: fi.read(CHUNK), b""):
                total += len(chunk)
                if max_bytes is not None and total > max_bytes:
                    raise TooLarge(name)
                h.update(chunk)
            if "sha256:" + h.hexdigest() != expect:
                raise PinMismatch(name)
            return expect

        total = 0

        def write(f, h):
            nonlocal total
            for chunk in iter(lambda: fi.read(CHUNK), b""):
                total += len(chunk)
                if max_bytes is not None and total > max_bytes:
                    raise TooLarge(name)
                f.write(chunk)
                h.update(chunk)
        try:
            return replace_file(dst, write, expect)
        except ChangedDuringCopy as exc:
            got = exc.args[0] if exc.args else None
            if got == expect:                            # the bytes were the pinned ones: the destination side was attacked
                raise
            # one pass cannot tell a wrong file from a file that moved under us: read the source again (error path only)
            try:
                stable = sha256_path(src) == got
            except OSError:                              # cannot tell; say what is known, never the path
                raise exc from None
            if stable:
                raise PinMismatch(name) from None
            raise


def copy_file_unpinned(src: Path, dst: Path, *, max_bytes: int | None = None) -> str:
    """Like `copy_file` for a source that has no pin (the caller records the returned hash): the source is hashed, then
    copied against that hash, so a change during the copy is still caught."""
    try:
        want = sha256_path(src)
    except OSError as exc:
        raise IOProblem(f"{Path(src).name}: {os.strerror(exc.errno or 0)}") from None
    if want is None:
        raise NotRegular(Path(src).name)
    return copy_file(src, dst, want, max_bytes=max_bytes)
