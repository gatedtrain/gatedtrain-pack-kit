"""The owner-curated lock of base models: a pin with provenance, not code (engineering standards 3).

Adding a base is an owner-side, recorded act (a commit that edits the lock); an agent cannot widen it. A malformed lock
is refused under the calling pack's rule id.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from gatedtrain.errors import Refused

from . import files
from .rules import refuse

LOCK_SCHEMA_VERSION = 1
SOURCE_FILES = ("config.json", "generation_config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json")
LOCK_NAME = "bases.lock.json"

MAX_LOCK_BYTES = 1024 * 1024                     # a base list is a few kilobytes; a larger file is not one
# An id is a path part in some packs: no leading or trailing dot or hyphen, no "..", 1 to 32 characters.
_ID = re.compile(r"(?!.*\.\.)[a-z0-9](?:[a-z0-9.\-]{0,30}[a-z0-9])?")
_FILE_NAME = re.compile(r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._\-]{0,127}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_KEYS = frozenset({"id", "enabled", "hub_repo", "commit", "architecture", "licence", "files", "added_by", "added_on",
                   "provenance"})


@dataclass(frozen=True)
class Base:
    id: str
    enabled: bool
    hub_repo: str
    commit: str
    architecture: str
    licence: str
    files: Mapping[str, str]
    added_by: str
    added_on: str
    provenance: str


def _bad(rule: str, message: str) -> Refused:
    return refuse(rule, LOCK_NAME, message, "restore the lock file from the pack's release")


def _base(raw: Any, rule: str, source_files: tuple[str, ...]) -> Base:
    if not isinstance(raw, dict) or set(raw) != _KEYS:
        raise _bad(rule, "a base entry has missing or unknown keys")
    for key in ("hub_repo", "architecture", "licence", "added_by", "added_on", "provenance"):
        if not isinstance(raw[key], str) or not raw[key].strip():
            raise _bad(rule, f"a base entry has an empty {key}")
    if not isinstance(raw["id"], str) or not _ID.fullmatch(raw["id"]):
        raise _bad(rule, "a base id is not 1 to 32 characters of a-z, 0-9, dot and hyphen")
    if not isinstance(raw["commit"], str) or not _COMMIT.fullmatch(raw["commit"]):
        raise _bad(rule, "a base commit is not 40 lower-case hex characters")
    if not isinstance(raw["enabled"], bool):
        raise _bad(rule, "a base `enabled` is not true or false")
    files = raw["files"]
    if not isinstance(files, dict) or not all(isinstance(n, str) and _FILE_NAME.fullmatch(n)
                                              and isinstance(h, str) and _SHA256.fullmatch(h)
                                              for n, h in files.items()):
        raise _bad(rule, "a base's files are not a map of plain file names to sha256 hex")
    if not set(source_files) <= set(files):
        raise _bad(rule, f"a base lacks a hash for one of {', '.join(source_files)}")
    return Base(raw["id"], raw["enabled"], raw["hub_repo"], raw["commit"], raw["architecture"], raw["licence"],
                dict(files), raw["added_by"], raw["added_on"], raw["provenance"])


def _no_duplicate_keys(pairs: list) -> dict:
    """JSON object hook: two equal keys are refused (the last one would win silently in a file that is reviewed)."""
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def load_bases(path: Path | str, *, rule: str, source_files: tuple[str, ...]) -> dict[str, Base]:
    """The bases of the lock file at `path` by id; a malformed lock is refused under `rule`. `source_files` are the
    file names every base must pin: a pack names its model format's files (`SOURCE_FILES` is the text model's list,
    offered as a value to pass, not a default)."""
    try:
        text = files.read_bounded(path, MAX_LOCK_BYTES, follow=True).decode("utf-8")
        doc = json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constant)
    except (OSError, files.FileProblem, UnicodeDecodeError, ValueError, RecursionError):
        raise _bad(rule, "the lock is not readable JSON") from None
    if not isinstance(doc, dict) or type(doc.get("schema_version")) is not int \
            or doc["schema_version"] != LOCK_SCHEMA_VERSION \
            or set(doc) != {"schema_version", "bases"}:
        raise _bad(rule, f"the lock is not schema version {LOCK_SCHEMA_VERSION}")
    raw = doc["bases"]
    if not isinstance(raw, list) or not raw:
        raise _bad(rule, "the lock lists no base")
    bases: dict[str, Base] = {}
    for entry in raw:
        base = _base(entry, rule, source_files)
        if base.id in bases:
            raise _bad(rule, "two bases share an id")
        bases[base.id] = base
    return bases


def enabled_base_ids(bases: Mapping[str, Base]) -> tuple[str, ...]:
    """The ids the owner has enabled, in lock order."""
    return tuple(i for i, b in bases.items() if b.enabled)
