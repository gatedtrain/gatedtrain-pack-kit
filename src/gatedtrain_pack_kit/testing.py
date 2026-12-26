"""Helpers for a pack's tests (import from tests only)."""

from __future__ import annotations

import importlib.util
import re
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from . import files

ALLOW = "machine-facts: allow"
_FACTS = (re.compile(r"/(?:home|Users)/[A-Za-z0-9_.\-]+"),
          re.compile(r"[\w.+\-]+@[\w\-]+\.[A-Za-z][\w.\-]*"))       # a TLD starts with a letter: `name@0.1` is a version
MAX_SCANNED_BYTES = 4 * 1024 * 1024               # a file over this is not read; the scan reports it as skipped
_SKIP_DIRS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", "build", "dist"})


def load_script(path: Path | str) -> ModuleType:
    """A container script loaded by path (it imports only the standard library at module level and cannot import the
    pack, so a test compares its copies of the pack's values with the pack's)."""
    path = Path(path)
    spec = importlib.util.spec_from_file_location("pack_script_" + path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@dataclass(frozen=True)
class ScanReport:
    """What a scan saw: `found` is `(file, line number, matched text)` per machine fact, `skipped` is `(file, reason)` for
    each text file it could not judge: "over MAX_SCANNED_BYTES", "unreadable" or "not UTF-8"."""

    found: list[tuple[Path, int, str]]
    skipped: list[tuple[Path, str]]


class ScanIncomplete(ValueError):
    """A scan could not judge some file, so "no machine facts" would be a claim about less than the whole tree. The
    message names each file (relative to the root) and why; `report` holds the whole result."""

    def __init__(self, report: ScanReport, root: Path):
        self.report = report
        super().__init__("not scanned: " + "; ".join(f"{p.relative_to(root)} ({why})" for p, why in report.skipped))


def scan_report(root: Path | str) -> ScanReport:
    """Every machine fact in the text files under `root` (a home directory path or an e-mail address; engineering standards
    1 and 12), every match on a line, and the files that could not be judged. Skipped on purpose and not reported: links
    (never followed), the directories in `_SKIP_DIRS`, files that are not regular, binary files (a NUL byte) and lines
    carrying `machine-facts: allow`. Reported as skipped: a file over `MAX_SCANNED_BYTES` (never read whole), one that cannot
    be read, one that is not UTF-8. Not found, a named limit: other roots such as `/root` or `/mnt`, hostnames, uids, digests."""
    root = Path(root)
    found: list[tuple[Path, int, str]] = []
    skipped: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or _SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        try:
            data = files.read_bounded(path, MAX_SCANNED_BYTES)
        except files.TooLarge:
            skipped.append((path, "over MAX_SCANNED_BYTES"))
            continue
        except files.NotRegular:                        # a link: never followed (is_file() above follows it)
            continue
        except (OSError, files.FileProblem):
            skipped.append((path, "unreadable"))
            continue
        if b"\x00" in data:
            continue
        try:
            lines = data.decode("utf-8").split("\n")
        except UnicodeDecodeError:
            skipped.append((path, "not UTF-8"))
            continue
        for n, line in enumerate(lines, 1):
            if ALLOW in line:
                continue
            for pattern in _FACTS:
                for m in pattern.finditer(line):
                    found.append((path, n, m.group(0)))
    return ScanReport(found, skipped)


def scan_machine_facts(root: Path | str) -> list[tuple[Path, int, str]]:
    """`(file, line number, matched text)` for every machine fact under `root` (see `scan_report` for what is scanned).
    `ScanIncomplete` when a file could not be judged: an empty result then never means "clean" by accident; call
    `scan_report` to get the facts and the skipped files without the exception."""
    root = Path(root)
    report = scan_report(root)
    if report.skipped:
        raise ScanIncomplete(report, root)
    return report.found


def fakevllm_path() -> Path:
    """The directory to put on `sys.path` (or `PYTHONPATH`) so `import vllm` finds the stand-in (see its docstring)."""
    return Path(__file__).resolve().parent / "_fakevllm"
