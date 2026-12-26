"""Refusals under a pack's own rule ids (`<PREFIX>-<n>`); the kit never owns a rule id."""

from __future__ import annotations

import re
from typing import Any

from gatedtrain.errors import Problem, Refused

SHOWN = 40                                       # characters of a refused value that a refusal repeats
# Rule-id prefixes the framework uses (gatedtrain 0.8): a pack's refusal must not pass for one of them. A test compares
# this set with every id literal of the installed framework.
RESERVED_PREFIXES = frozenset({"AN", "IMG", "SYN", "MM"})
# MM-38 is the framework's smoke verdict rule: the framework's reference pack and the text, VQA and drone packs raise it from
# their smoke stage under that id. MM-39 is the framework's collect and launch rule (`ext.collect`, `ext.launch`): no pack
# raises it, so it stays reserved. Every other id with a reserved prefix is the framework's alone. A test ties this set to
# the installed framework's rule-id literals (review N-2).
FRAMEWORK_RULES_A_PACK_RAISES = frozenset({"MM-38"})
_RULE = re.compile(r"[A-Z]{2,6}-[0-9]{1,3}")


def refuse(rule: str, field: str, message: str, fix: str) -> Refused:
    """A `Refused` of one problem. `rule` is the pack's id such as `TASK-3`; anything else is a programming error."""
    if not isinstance(rule, str) or not _RULE.fullmatch(rule):
        raise ValueError(f"rule id {rule!r} is not of the form PREFIX-<n>")
    if rule.split("-")[0] in RESERVED_PREFIXES and rule not in FRAMEWORK_RULES_A_PACK_RAISES:
        raise ValueError(f"rule id {rule!r} uses a prefix the framework owns (only MM-38 may be raised by a pack); choose the pack's own prefix")
    return Refused([Problem(rule, field, message, fix)])


def shown(value: Any) -> str:
    """`repr(value)`, cut to `SHOWN` characters: a refusal must not repeat a long (possibly sealed) value."""
    text = repr(value)
    return text if len(text) <= SHOWN else text[:SHOWN] + "..."
