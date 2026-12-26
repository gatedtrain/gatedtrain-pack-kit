import unittest

from gatedtrain.errors import Refused

from gatedtrain_pack_kit.rules import refuse, shown


class RulesTest(unittest.TestCase):
    def test_refuse_builds_one_problem(self) -> None:
        r = refuse("PK-1", "params.x", "bad", "fix it")
        self.assertIsInstance(r, Refused)
        p = r.problems[0]
        self.assertEqual((p.rule, p.field, p.message, p.fix), ("PK-1", "params.x", "bad", "fix it"))

    def test_shown_cuts_long_values(self) -> None:
        self.assertEqual(shown("ab"), "'ab'")
        self.assertTrue(shown("x" * 100).endswith("..."))

    def test_rule_id_shape(self) -> None:
        for bad in ("", "x", "PK_1", "pk-1"):
            with self.assertRaises(ValueError):
                refuse(bad, "f", "m", "x")

    def test_a_framework_prefix_is_refused_so_a_pack_cannot_pass_for_the_framework(self) -> None:   # review L-8
        for rule in ("AN-12", "IMG-1", "SYN-3", "MM-2", "MM-37", "MM-40"):
            with self.subTest(rule), self.assertRaises(ValueError):
                refuse(rule, "f", "m", "x")

    def test_only_the_smoke_verdict_rule_the_framework_raises_as_a_rule_id_may_be_raised_by_a_pack(self) -> None:
        from gatedtrain_pack_kit.rules import FRAMEWORK_RULES_A_PACK_RAISES
        self.assertEqual(FRAMEWORK_RULES_A_PACK_RAISES, frozenset({"MM-38"}))
        self.assertEqual(refuse("MM-38", "smoke.x", "m", "f").problems[0].rule, "MM-38")
        with self.assertRaises(ValueError):                 # MM-39 is the framework's collect and launch rule (review N-2)
            refuse("MM-39", "smoke.x", "m", "f")

    def test_the_allow_list_is_tied_to_the_framework_by_an_oracle(self) -> None:
        import re
        from pathlib import Path

        import gatedtrain
        from gatedtrain_pack_kit.rules import FRAMEWORK_RULES_A_PACK_RAISES
        quoted, raised = set(), set()
        for path in Path(gatedtrain.__file__).parent.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            quoted |= set(re.findall(r'"([A-Z]{2,6}-[0-9]{1,3})"', text))
            # a rule id given as the first argument of a Problem or a refusal helper: raised, not merely mentioned (review I-1)
            raised |= set(re.findall(r'\b(?:Problem|_refuse|refuse)\(\s*"([A-Z]{2,6}-[0-9]{1,3})"', text))
        self.assertLessEqual(FRAMEWORK_RULES_A_PACK_RAISES, raised)     # still raised as a rule id by the framework
        self.assertNotIn("MM-39", quoted)       # if the framework starts raising MM-39 as an id, decide here, not silently

    def test_reserved_prefixes_cover_every_prefix_the_installed_framework_uses(self) -> None:
        import re
        from pathlib import Path

        import gatedtrain
        from gatedtrain_pack_kit.rules import RESERVED_PREFIXES
        used = set()
        for path in Path(gatedtrain.__file__).parent.rglob("*.py"):
            used |= {m.split("-")[0] for m in re.findall(r'"([A-Z]{2,6}-[0-9]{1,3})"', path.read_text(encoding="utf-8"))}
        self.assertLessEqual(used, set(RESERVED_PREFIXES), used - set(RESERVED_PREFIXES))


if __name__ == "__main__":
    unittest.main()
