"""The pack contract (coverage plan section 2) as a checkable list; K2's `new` prints the same list."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from gatedtrain_pack_kit import contract
from gatedtrain_pack_kit.__main__ import main

PYPROJECT = """[project]
name = "gatedtrain-pack-demo"
[project.entry-points."gatedtrain.scenarios"]
demo = "gatedtrain_pack_demo.scenario:SCENARIO"
[project.entry-points."gatedtrain.stages"]
d_profile_data = "x:A"
d_choose_task_and_base = "x:B"
d_build_train_set = "x:C"
d_write_recipe = "x:D"
d_smoke = "x:E"
d_train = "x:F"
[project.entry-points."gatedtrain.adapters"]
demo = "gatedtrain_pack_demo.adapter:PLUGIN"
"""


def build(root: Path, skip: tuple[str, ...] = ()) -> None:
    pkg = root / "src" / "gatedtrain_pack_demo"
    for rel in contract.REQUIRED_FILES:
        if rel in skip:
            continue
        path = (pkg / rel[len("<pkg>/"):]) if rel.startswith("<pkg>/") else root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    (root / "pyproject.toml").write_text(PYPROJECT)


class ContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-contract-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_a_complete_pack_has_no_findings(self) -> None:
        build(self.root)
        self.assertEqual(contract.check_pack(self.root), [])

    def test_each_missing_file_is_named(self) -> None:
        for rel in contract.REQUIRED_FILES:
            with self.subTest(rel):
                d = Path(tempfile.mkdtemp(prefix="tmp-kit-c2-", dir=self.root))
                build(d, skip=(rel,))
                self.assertEqual(len(contract.check_pack(d)), 1)
                self.assertIn(rel.replace("<pkg>/", ""), contract.check_pack(d)[0])
                self.assertTrue(contract.check_pack(d)[0].endswith(": missing"))

    def test_missing_stage_and_entry_points_are_named(self) -> None:
        build(self.root)
        text = (self.root / "pyproject.toml").read_text().replace('d_smoke = "x:E"\n', "")
        (self.root / "pyproject.toml").write_text(text)
        got = contract.check_pack(self.root)
        self.assertEqual(len(got), 1)
        self.assertIn("smoke", got[0])
        (self.root / "pyproject.toml").write_text("[project]\nname='x'\n")
        self.assertGreaterEqual(len(contract.check_pack(self.root)), 3)

    def test_an_empty_or_blank_file_does_not_satisfy_the_contract(self) -> None:            # review M-9
        for rel in contract.REQUIRED_FILES:
            for content in ("", " \n\t\n"):
                with self.subTest(rel, content=content):
                    d = Path(tempfile.mkdtemp(prefix="tmp-kit-c3-", dir=self.root))
                    build(d)
                    path = (d / "src" / "gatedtrain_pack_demo" / rel[len("<pkg>/"):]) if rel.startswith("<pkg>/") else d / rel
                    path.write_text(content)
                    got = contract.check_pack(d)
                    self.assertEqual(len(got), 1)
                    self.assertIn("empty", got[0])

    def test_the_entry_point_groups_are_the_frameworks_own_constants(self) -> None:          # review N-9
        from gatedtrain.ainative.keeper.envcheck import SCENARIO_ENTRY_POINT_GROUP
        from gatedtrain.ainative.stage import STAGE_ENTRY_POINT_GROUP
        from gatedtrain.ext.registry import PLUGIN_GROUP
        self.assertEqual(contract.ENTRY_GROUPS, (SCENARIO_ENTRY_POINT_GROUP, STAGE_ENTRY_POINT_GROUP, PLUGIN_GROUP))

    def test_the_checkout_is_read_through_bounded_reads_not_whole(self) -> None:               # review N-5
        from unittest import mock
        d = Path(tempfile.mkdtemp(prefix="tmp-kit-c5-", dir=self.root))
        build(d)
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("unbounded read")), \
                mock.patch.object(Path, "read_text", side_effect=AssertionError("unbounded read")):
            self.assertEqual(contract.check_pack(d), [])

    def test_a_pyproject_over_the_bound_or_not_a_regular_file_is_not_a_project_file(self) -> None:   # review N-5
        d = Path(tempfile.mkdtemp(prefix="tmp-kit-c6-", dir=self.root))
        build(d)
        with open(d / "pyproject.toml", "ab") as f:
            f.truncate(contract.MAX_READ_BYTES + 1)          # a sparse file: valid TOML would be shorter than this
        self.assertEqual(contract.check_pack(d), ["pyproject.toml: missing or not a project file"])
        (d / "pyproject.toml").unlink()
        os.mkfifo(d / "pyproject.toml")                     # must not block
        self.assertEqual(contract.check_pack(d), ["pyproject.toml: missing or not a project file"])

    def test_a_file_with_content_after_a_long_blank_head_is_not_empty_and_a_link_is_followed(self) -> None:   # review N-5
        d = Path(tempfile.mkdtemp(prefix="tmp-kit-c8-", dir=self.root))
        build(d)
        (d / "NOTICE").write_bytes(b" " * contract.MAX_READ_BYTES + b"x")
        (d / "LICENSE").unlink()
        (d / "LICENSE").symlink_to(d / "README.md")
        self.assertEqual(contract.check_pack(d), [])

    def test_a_required_file_that_cannot_be_read_is_reported_empty(self) -> None:               # review R-1
        from unittest import mock
        real = contract.files.read_prefix
        for raised in (PermissionError(13, "denied"), contract.files.NotRegular("x")):
            d = Path(tempfile.mkdtemp(prefix="tmp-kit-c9-", dir=self.root))
            build(d)

            def read_prefix(path, *a, **k):
                if Path(path) == d / "pyproject.toml":
                    return real(path, *a, **k)
                raise raised
            with self.subTest(type(raised).__name__), mock.patch.object(contract.files, "read_prefix", read_prefix):
                got = contract.check_pack(d)
            self.assertEqual(len(got), len(contract.REQUIRED_FILES))
            self.assertTrue(all(f.endswith(": empty") for f in got), got)

    def test_a_pyproject_that_is_a_link_to_a_project_file_is_read(self) -> None:                # review R-1
        d = Path(tempfile.mkdtemp(prefix="tmp-kit-c10-", dir=self.root))
        build(d)
        real = d / "project.real"
        (d / "pyproject.toml").rename(real)
        (d / "pyproject.toml").symlink_to(real)
        self.assertEqual(contract.check_pack(d), [])

    def test_skeleton_refuses_an_unknown_modality_and_a_bad_name(self) -> None:
        with self.assertRaises(ValueError):
            contract.skeleton("video", "demo")
        with self.assertRaises(ValueError):
            contract.skeleton("text", "Bad Name")
        self.assertEqual(contract.skeleton("text", "demo")["pack"], "gatedtrain-pack-demo")

    def test_each_entry_point_group_is_required(self) -> None:                              # review M-9 (mutant survivor)
        for group in contract.ENTRY_GROUPS:
            with self.subTest(group):
                d = Path(tempfile.mkdtemp(prefix="tmp-kit-c4-", dir=self.root))
                build(d)
                text = (d / "pyproject.toml").read_text()
                head, _, rest = text.partition(f'[project.entry-points."{group}"]\n')
                tail = rest.split("[project.entry-points.", 1)
                (d / "pyproject.toml").write_text(head + ("[project.entry-points." + tail[1] if len(tail) > 1 else ""))
                got = contract.check_pack(d)
                self.assertTrue(any(group in f for f in got), got)

    def test_the_contract_is_marked_provisional_and_check_says_so(self) -> None:            # owner decision 2026-12-10
        self.assertTrue(contract.PROVISIONAL)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            main(["check", str(self.root)])
        self.assertIn("provisional", err.getvalue())

    def test_check_exits_1_for_an_incomplete_pack_and_0_for_a_complete_one(self) -> None:   # mutant survivor
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["check", str(self.root)]), 1)
            build(self.root)
            self.assertEqual(main(["check", str(self.root)]), 0)

    def test_help_exits_0_and_a_usage_error_exits_2(self) -> None:                          # review L-7
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--help"]), 0)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["frobnicate"]), 2)

    def test_no_pyproject_is_one_finding(self) -> None:
        self.assertEqual(len(contract.check_pack(self.root)), 1)

    def test_new_prints_the_skeleton_and_writes_nothing(self) -> None:
        before = sorted(os.listdir("."))
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["new", "text", "demo"])
        self.assertEqual(code, 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["pack"], "gatedtrain-pack-demo")
        self.assertIs(doc["provisional"], True)
        self.assertIn("src/gatedtrain_pack_demo/bases.lock.json", doc["files"])
        self.assertEqual(sorted(os.listdir(".")), before)

    def test_new_refuses_an_unknown_modality_or_a_bad_name(self) -> None:
        for argv in (["new", "smell", "demo"], ["new", "text", "Bad Name"], ["new", "text"]):
            with self.subTest(argv), redirect_stdout(io.StringIO()):
                self.assertNotEqual(main(argv), 0)

    @unittest.skipUnless(os.environ.get("KIT_ORACLE_PACK"), "set KIT_ORACLE_PACK to a pack checkout to check it")
    def test_the_oracle_pack_satisfies_the_contract(self) -> None:
        self.assertEqual(contract.check_pack(Path(os.environ["KIT_ORACLE_PACK"])), [])


if __name__ == "__main__":
    unittest.main()
