# Request to the gatedtrain framework: two named constants

From the maintainers of `gatedtrain-pack-kit`, for the owner of `gatedtrain`. This is a request: the kit does not change the
framework, and the framework decides. The kit asks for two names that exist today only as string literals, so that the kit can
import them instead of keeping a copy (engineering standard 2: one name, one place) and its tests can stop reading private names
and source text.

References are to `gatedtrain` 0.8.1 and `origin/main` at 565856b.

## 1. The `rerun` decision key

The state machine treats the key `"rerun"` of a stage's decision as a framework flag: it is left out of the stage key and the
decision hash, and it is what allows a stage to run again.

- `src/gatedtrain/ainative/machine.py:222` and `:432`: `{k: v for k, v in decision.items() if k != "rerun"}`
- `machine.py:389-399`: `decision.get("rerun")`

**What the kit does today.** `gatedtrain_pack_kit.decisions.FRAMEWORK_KEYS = frozenset({"rerun"})` is a copy. It makes a pack's
schema refuse a field called `rerun` and strips the key before validating a decision. Its test calls the private
`machine._key` to check that the copy still matches the framework's behaviour.

**Request.** Export a public constant, for example `gatedtrain.ainative.machine.RERUN_KEY = "rerun"` (or a frozenset of every key
the machine reserves, `FRAMEWORK_DECISION_KEYS`), and use it at the four sites above. The kit would import it, delete its copy and
its dependence on `machine._key`.

## 2. The smoke verdict rule id `MM-38`

The framework's reference pack raises `MM-38` as a rule id for the smoke verdict, and the packs the kit's authors reviewed (text,
VQA, drone) raise it from their smoke stage under the same id. The kit lets a pack raise `MM-38` and refuses every other id with a
framework prefix (`AN`, `IMG`, `SYN`, `MM`), so that a pack cannot pass for the framework.

- `src/gatedtrain/testing/synthetic_pack.py:244, 260, 270, 294, 423`: `_refuse("MM-38", ...)`, `Problem("MM-38", ...)`
- `src/gatedtrain/ext/smoke.py:1, 108`: `MM-38` and `MM-39` appear only in docstrings; `MM-39` is the collect and launch rule
  (`ext/collect.py:662`, `ext/launch.py:2197`)

**What the kit does today.** `gatedtrain_pack_kit.rules.FRAMEWORK_RULES_A_PACK_RAISES = frozenset({"MM-38"})` is a copy. Its test
scans the framework's source text for a `Problem("MM-38"` or `_refuse("MM-38"` call, which cannot tell a raised rule id from a
mention and breaks if the call is reformatted.

**Request.** Export the smoke verdict rule id as a constant, for example `gatedtrain.ext.smoke.SMOKE_VERDICT_RULE = "MM-38"`,
use it in the reference pack, and say in its docstring that a scenario pack's smoke stage is expected to raise it. The kit would
import it and the test would compare names, not text.

## 3. Optional: one definition of the entry-point group names

`SCENARIO_ENTRY_POINT_GROUP = "gatedtrain.scenarios"` is defined three times (`ainative/keeper/envcheck.py:58`,
`ainative/keeper/setup.py:39`, `ainative/trust_stages.py:899`); `STAGE_ENTRY_POINT_GROUP` (`ainative/stage.py:25`) and
`PLUGIN_GROUP` (`ext/registry.py:67`) once each. The kit imports `envcheck`'s copy, `stage`'s and `registry`'s, so a move of any of
them breaks the kit's import. A single public home (for example `gatedtrain.ext.registry` or a small `gatedtrain.entrypoints`
module) would make that coupling one line.

## What the kit needs from the answer

Nothing is blocked: the kit keeps its two copies, each with an oracle test, until the names exist. When they do, the kit's
`>=0.8.0,<0.9` bound moves to the first version that has them, and the copies and the private reads go away.
