"""Enumerated decision schemas: the kit's `validate` and `describe` (extracted from the text-task pack)."""

import unittest

from gatedtrain.errors import Refused

from gatedtrain_pack_kit.decisions import REQUIRED, Field, describe, validate

SCHEMA = {"method": Field(("grpo", "sft"), note="no default"),
          "lr": Field((1e-5, 2e-5), default=1e-5),
          "n": Field((1, 2), default=1)}


class FrameworkKeysTest(unittest.TestCase):
    def test_the_reserved_key_is_the_one_the_framework_ignores_when_it_keys_a_stage(self) -> None:   # review N-9
        from gatedtrain.ainative import machine
        from gatedtrain.ainative.pipeline import StageRef
        from gatedtrain_pack_kit.decisions import FRAMEWORK_KEYS
        ref = StageRef("s", "t")
        base = machine._key(ref, "v1", {}, {"a": 1})
        for key in FRAMEWORK_KEYS:
            self.assertEqual(machine._key(ref, "v1", {}, {"a": 1, key: True}), base)
        self.assertNotEqual(machine._key(ref, "v1", {}, {"a": 1, "other": True}), base)    # any other key is part of the key
        self.assertEqual(FRAMEWORK_KEYS, frozenset({"rerun"}))


class ValidateTest(unittest.TestCase):
    def refused(self, decision, rule="PK-3"):
        with self.assertRaises(Refused) as ctx:
            validate(decision, SCHEMA, rule=rule)
        self.assertEqual({p.rule for p in ctx.exception.problems}, {rule})
        return ctx.exception.problems[0]

    def test_defaults_fill_in_schema_order(self) -> None:
        self.assertEqual(list(validate({"method": "sft"}, SCHEMA, rule="PK-3").items()),
                         [("method", "sft"), ("lr", 1e-5), ("n", 1)])

    def test_no_decision_means_the_defaults_and_a_missing_required_choice_is_refused(self) -> None:
        defaults = {"lr": Field((1e-5,), default=1e-5)}
        self.assertEqual(validate(None, defaults, rule="PK-3"), {"lr": 1e-5})
        with self.assertRaises(Refused) as ctx:
            validate(None, SCHEMA, rule="PK-3")
        self.assertIn("is required", ctx.exception.problems[0].message)       # not "the decision is not an object"

    def test_the_rule_is_the_callers_and_has_no_default(self) -> None:
        self.refused({"method": "x"}, rule="ABC-9")
        with self.assertRaises(TypeError):
            validate({}, SCHEMA)                                         # type: ignore[call-arg]

    def test_refusals(self) -> None:
        self.assertIn("required", self.refused({}).message)
        self.assertIn("no choice named", self.refused({"method": "sft", "zzz": 1}).message)
        self.refused("not an object")
        self.refused({"method": "sft", "n": True})                        # a bool is not 1
        self.refused({"method": "sft", "n": 1.0})                         # 1.0 is not 1
        self.refused({"method": "sft", "n": "1"})

    def test_framework_key_rerun_is_ignored(self) -> None:
        self.assertEqual(validate({"method": "sft", "rerun": 1}, SCHEMA, rule="PK-3")["method"], "sft")

    def test_long_values_are_cut_in_a_refusal(self) -> None:
        p = self.refused({"method": "x" * 500})
        self.assertLess(len(p.message), 200)

    def test_describe_shows_the_enumeration(self) -> None:
        d = describe(SCHEMA)
        self.assertEqual(d["method"], {"type": "enum", "values": ["grpo", "sft"], "default": None, "required": True,
                                       "note": "no default"})
        self.assertEqual(d["lr"]["default"], 1e-5)

    def test_bad_schema_is_a_programming_error(self) -> None:
        with self.assertRaises(ValueError):
            Field(())
        with self.assertRaises(ValueError):
            Field((1, 1))
        with self.assertRaises(ValueError):
            Field((1, 2), default=3)
        self.assertIs(Field((1,)).default, REQUIRED)

    def test_a_schema_may_not_name_a_framework_key(self) -> None:                       # review L-9
        with self.assertRaises(ValueError):
            validate({}, {"rerun": Field((True,), True)}, rule="PK-3")


if __name__ == "__main__":
    unittest.main()
