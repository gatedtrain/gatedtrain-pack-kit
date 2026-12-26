"""Intake checking skeleton: counts and row indexes (from 0) only, never row content (the data may be sealed later).

A pack supplies `row_ok(row) -> bool` for its own row schema; the kit owns the byte cap, the split on "\\n" only, the
rows-that-fit computation and the conclusive-gate row need (derived from the framework), each named once (engineering standards 2).
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from gatedtrain import gates
from gatedtrain.ainative import sealed_eval
from gatedtrain.ainative.alpha_investing import PLANNING_ALPHA
from gatedtrain.ainative import limits
from gatedtrain.ainative.limits import MAX_DATA_BYTES

from . import files

DEFAULT_CAP = MAX_DATA_BYTES                     # F1: one intake file, at most this many bytes
MAX_LISTED = 20                                  # bad row indexes a report names


def effective_cap(cap: int) -> int:
    """`cap` lowered to the framework's `MAX_DATA_BYTES` (F1 is a trust invariant: a pack may ask for less, never more).
    ValueError for a cap that is not a positive integer."""
    if type(cap) is not int or cap <= 0:
        raise ValueError("cap must be a positive integer")
    return min(cap, limits.MAX_DATA_BYTES)


def split_rows(raw: bytes) -> list[str]:
    """The lines of an intake file, split on "\\n" only (never splitlines(): a row may hold U+2028)."""
    lines = raw.decode("utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def rows_that_fit(lines: list[str], cap: int = DEFAULT_CAP) -> int:
    """How many leading rows fit in `cap` bytes (each row counts its UTF-8 bytes and its newline)."""
    cap = effective_cap(cap)
    total = fit = 0
    for line in lines:
        total += len(line.encode("utf-8")) + 1
        if total > cap:
            break
        fit += 1
    return fit


def rows_needed() -> int:
    """The distinct rows a project file needs for a conclusive gate at the framework's planning defaults, derived from
    the framework's own power plan and sealed-fraction cap (never a number copied here). A *campaign* file holds two
    sealed parts and needs twice this (`sealed_eval.campaign_size`)."""
    clause = sealed_eval.power_clause(PLANNING_ALPHA)
    pilot = {"sigma": sealed_eval.PILOT_SIGMA, "source": sealed_eval.PILOT_SOURCE}
    needed = gates.plan(clause, pilot, n_available=1)["n_required"]
    return math.ceil(needed / sealed_eval.MAX_SEALED_FRACTION)


def check(path: Path, row_ok: Callable[[Any], bool], *, cap: int = DEFAULT_CAP, input_key: str = "input") -> dict[str, Any]:
    """`{"rows", "rows_exact", "bad": [index, ...], "bad_count", "duplicates", "problem"}`; `bad` lists at most
    `MAX_LISTED` indexes. `problem` is None, or "unreadable" (missing, a link, a directory, a FIFO, not UTF-8),
    "empty" or "too_large" (then also `rows_that_fit`; `rows` counts only the rows in the first `cap` bytes and
    `rows_exact` is False: a file over the cap is never read whole). A row is bad when it is not JSON or `row_ok`
    refuses it; a duplicate is a good row whose `input_key` field (the pack's name for its input, default `input`) repeats; a
    row without that field is never a duplicate. `duplicates` is a pre-check, not the framework's verdict: the framework's
    `split_data` counts a duplicate only with an equal label, refuses an input that has two labels, and refuses an
    input that is not text or an object (review N-10)."""
    cap = effective_cap(cap)
    out: dict[str, Any] = {"rows": 0, "rows_exact": True, "bad": [], "bad_count": 0, "duplicates": 0, "problem": None}
    try:
        raw, more = files.read_prefix(path, cap)
        if more:                                         # only whole rows: a cut row could end inside a character
            raw = raw[:raw.rfind(b"\n") + 1]
        lines = split_rows(raw)
    except (OSError, files.FileProblem, UnicodeDecodeError):
        return {**out, "problem": "unreadable"}
    if more:
        return {**out, "rows": len(lines), "rows_exact": False, "problem": "too_large",
                "rows_that_fit": rows_that_fit(lines, cap)}
    if not lines:
        return {**out, "problem": "empty"}
    out["rows"] = len(lines)
    bad: list[int] = []
    seen: Counter = Counter()
    for i, line in enumerate(lines):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):             # RecursionError: a deeply nested row is a bad row
            bad.append(i)
            continue
        try:
            ok = row_ok(row)
        except Exception:                                # a pack's checker must not crash the intake or echo a row
            ok = False
        if not ok:
            bad.append(i)
            continue
        if isinstance(row, dict) and input_key in row:
            seen[json.dumps(row[input_key], sort_keys=True)] += 1
    out["bad"], out["bad_count"] = bad[:MAX_LISTED], len(bad)
    out["duplicates"] = sum(n - 1 for n in seen.values())
    return out
