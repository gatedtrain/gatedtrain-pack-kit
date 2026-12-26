"""Enumerated decision schemas.

A stage that lets an agent choose declares **enumerations**: every value an agent may pass is listed, so a decision is a
point in a small tested grid, never a free number or string. `describe` shows the schema in a stage's `plan`; `validate`
enforces it in `run` before anything runs or is written (engineering standards 5 and 6: an agent cannot widen a grid).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .rules import refuse, shown

FRAMEWORK_KEYS = frozenset({"rerun"})            # gatedtrain's machine reads it; a pack stage never sees it as a choice


class _Required:
    def __repr__(self) -> str:
        return "REQUIRED"


REQUIRED = _Required()


def _key(value: Any) -> tuple:
    return (type(value).__name__, repr(value))


def _allowed(value: Any, values: tuple) -> bool:
    return any(type(value) is type(v) and value == v for v in values)


@dataclass(frozen=True)
class Field:
    """One enumerated choice: the allowed `values` (matched by exact type and value) and the `default`, or REQUIRED."""

    values: tuple
    default: Any = REQUIRED
    note: str = ""                       # shown in the plan and in the refusal of a missing required choice

    def __post_init__(self) -> None:
        if not self.values or len(set(map(_key, self.values))) != len(self.values):
            raise ValueError("a field needs distinct allowed values")
        if self.default is not REQUIRED and not _allowed(self.default, self.values):
            raise ValueError("the default is not one of the allowed values")


Schema = Mapping[str, Field]


def describe(schema: Schema) -> dict:
    """The schema as the JSON a `plan` shows: `{field: {type, values, default, required}}`, in schema order."""
    return {name: {"type": "enum", "values": list(f.values), "default": None if f.default is REQUIRED else f.default,
                   "required": f.default is REQUIRED, **({"note": f.note} if f.note else {})}
            for name, f in schema.items()}


def validate(decision: Any, schema: Schema, *, rule: str) -> dict:
    """The decision with defaults filled, in schema order. Refuses (under `rule`) a non-object, an unknown key, a
    missing required field and a value that is not exactly one of the allowed ones (a bool is not 1, 1.0 is not 1,
    "1" is not 1)."""
    reserved = sorted(set(schema) & FRAMEWORK_KEYS)
    if reserved:
        raise ValueError(f"a schema may not name the framework key {reserved[0]!r}")
    if decision is None:
        decision = {}
    if not isinstance(decision, Mapping):
        raise refuse(rule, "decision", "the decision is not an object", "pass a JSON object")
    given = {k: v for k, v in decision.items() if k not in FRAMEWORK_KEYS}
    unknown = sorted(str(k) for k in given if k not in schema)
    if unknown:
        raise refuse(rule, f"decision.{unknown[0]}", f"the stage has no choice named {shown(unknown[0])}",
                     f"use only: {', '.join(schema) or 'no choices'}")
    out: dict[str, Any] = {}
    for name, field in schema.items():
        if name not in given:
            if field.default is REQUIRED:
                raise refuse(rule, f"decision.{name}",
                             f"the choice {name} is required" + (f": {field.note}" if field.note else ""),
                             f"set {name} to one of: {', '.join(map(repr, field.values))}")
            out[name] = field.default
            continue
        if not _allowed(given[name], field.values):
            raise refuse(rule, f"decision.{name}", f"{shown(given[name])} is not an allowed value of {name}",
                         f"set {name} to one of: {', '.join(map(repr, field.values))}")
        out[name] = given[name]
    return out
