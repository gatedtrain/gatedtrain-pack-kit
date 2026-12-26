"""Helpers every training-job module needs; the pack still writes its own `train_job`."""

from __future__ import annotations

import hashlib
import math
import os
import re
import stat
import tomllib
from pathlib import Path
from typing import Any, Iterable

from . import files
from .rules import refuse

# One capability is `<major>.<minor>` with an optional arch suffix (`9.0a`) or `+PTX`; several are separated by single
# spaces, the one separator both PyTorch and FlashInfer read (`;` is PyTorch's alone).
MAX_CUDA_ARCH_CHARS = 64
_CAP = r"[0-9]+\.[0-9]+[a-z]?(?:\+PTX)?"
_CUDA_ARCH = re.compile(rf"{_CAP}(?: {_CAP})*")
MAX_HASHED_BYTES = 16 * 1024 * 1024              # a runtime lock is a text file of kilobytes
# A whole reference, not a tail: no whitespace, no leading hyphen (an option), no "..", ends in one full digest.
_IMAGE = re.compile(r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._\-/:]*@sha256:[0-9a-f]{64}")


def valid_cuda_arch(value: object) -> bool:
    """Whether `value` is a `TORCH_CUDA_ARCH_LIST`: compute capabilities such as `8.9`, `9.0a`, `9.0+PTX`, separated by
    single spaces, at most `MAX_CUDA_ARCH_CHARS` long."""
    return isinstance(value, str) and len(value) <= MAX_CUDA_ARCH_CHARS and _CUDA_ARCH.fullmatch(value) is not None


def require_pinned_image(image: object) -> str:
    """The image reference, or ValueError when it is not pinned by a full sha256 digest."""
    if not (isinstance(image, str) and _IMAGE.fullmatch(image)):
        raise ValueError(f"image {image!r} is not an image reference pinned by digest")
    return image


def input_entries(mounts: Iterable[Any]) -> int:
    """The entries a job key fingerprints: per read-only mount (objects with `host` and `read_only`), the mount itself
    and every entry below its resolved path, links not followed. Names only: nothing is read or hashed."""
    count = 0
    for m in mounts:
        if not m.read_only:
            continue
        count += 1
        stack = [os.path.realpath(m.host)]
        while stack:
            path = stack.pop()
            try:
                if not stat.S_ISDIR(os.lstat(path).st_mode):
                    continue
                with os.scandir(path) as it:
                    names = [e.name for e in it]
            except OSError:
                continue
            count += len(names)
            stack += [os.path.join(path, n) for n in names]
    return count


def locked_version(lock: Path | str, package: str) -> str:
    """The version a `uv.lock` pins for `package`: the lock is the one place a pin lives. RuntimeError unless it pins
    the package exactly once."""
    try:
        found = [p["version"] for p in tomllib.loads(Path(lock).read_text(encoding="utf-8"))["package"]
                 if p["name"] == package]
    except (OSError, ValueError, KeyError) as exc:
        raise RuntimeError(f"cannot read the pinned {package} version from {lock}: {exc}") from exc
    if len(found) != 1:
        raise RuntimeError(f"{lock} must pin {package} exactly once; it lists {len(found)} entries")
    return found[0]


def file_sha256_hex(path: Path | str) -> str:
    """The hex SHA-256 of a file of at most `MAX_HASHED_BYTES` (a runtime lock the venv is built from); RuntimeError
    for a directory, a FIFO, a file that is too large or one that cannot be read."""
    try:
        return hashlib.sha256(files.read_bounded(path, MAX_HASHED_BYTES, follow=True)).hexdigest()
    except (OSError, files.FileProblem) as exc:
        raise RuntimeError(f"cannot hash {Path(path).name}: {type(exc).__name__}") from None


def is_finite_number(x: Any) -> bool:
    """A finite int or float that is not a bool."""
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    except OverflowError:
        return False


def bounded_memory_limit(requested: Any, owner: float, *, rule: str) -> float:
    """The smoke memory bound in GB: the owner's unless a pipeline (which an agent may have written) asks for a lower
    one. A higher, non-positive or non-numeric request is refused under `rule`, never applied (standards 6)."""
    if not (is_finite_number(owner) and owner > 0):
        raise refuse(rule, "owner.memory_limit_gb", f"the owner's memory bound {owner!r} is not a number above 0",
                     "the owner sets gpu_mem_limit_gb in the host file to a positive number of GB")
    if requested is None:
        return owner
    if not (is_finite_number(requested) and requested > 0):
        raise refuse(rule, "params.memory_limit_gb", f"memory_limit_gb {requested!r} is not a number above 0",
                     "set memory_limit_gb to the GB of GPU memory a smoke run may peak at, at most the owner's bound, "
                     "or leave it null")
    if requested > owner:
        raise refuse(rule, "params.memory_limit_gb", f"memory_limit_gb {requested:.15g} is above the owner's bound of "
                     f"{owner:.15g} GB; a pipeline can only lower it",
                     f"set memory_limit_gb to at most {owner:.15g}, or leave it null; the owner raises the bound in the "
                     "host file")
    return requested
