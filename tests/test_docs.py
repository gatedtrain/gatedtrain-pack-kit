"""The README and the changelog say what the code does: every framework module the kit imports is named in both."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "gatedtrain_pack_kit"


def framework_modules() -> set[str]:
    """The `gatedtrain` modules the kit's sources import, as `ainative.limits`, `gates`, `errors`, ..."""
    found = set()
    for path in SRC.rglob("*.py"):
        if "_fakevllm" in path.parts:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*from gatedtrain(?:\.([\w.]+))? import (\w+)", line)
            if not m:
                continue
            base, name = m.groups()
            if base is None:
                found.add(name)                                  # from gatedtrain import gates
            else:
                # `from gatedtrain.ainative import limits` names the module `ainative.limits`; a name imported from a
                # module (`from gatedtrain.ainative.limits import X`) names that module
                found.add(base)
                if name.islower() and name not in ("",):
                    found.add(f"{base}.{name}")
    return found


class DocsMatchCodeTest(unittest.TestCase):
    def test_the_kit_imports_the_framework_modules_it_is_documented_to_import(self) -> None:         # review R-5
        mods = framework_modules()
        self.assertTrue({"errors", "gates", "ainative.limits", "ainative.sealed_eval", "ainative.alpha_investing",
                         "ainative.keeper.envcheck", "ainative.stage", "ext.registry"} <= mods, mods)

    def test_readme_and_changelog_name_every_framework_module_the_kit_imports(self) -> None:         # review R-5
        mods = {m for m in framework_modules() if m not in ("ainative", "ainative.keeper", "ext")}
        for doc in ("README.md", "CHANGELOG.md"):
            text = (ROOT / doc).read_text(encoding="utf-8")
            known = text[re.search(r"(?m)^#+ Known limits", text).start():]
            for mod in sorted(mods):
                with self.subTest(doc=doc, module=mod):
                    self.assertIn(f"`{mod}`", known, f"{doc}: Known limits do not name the framework module {mod}")

    def test_the_public_docs_point_only_at_files_a_reader_of_the_package_can_open(self) -> None:   # review N-8
        for doc in ("README.md", "CHANGELOG.md"):
            for ref in re.findall(r"`([A-Za-z0-9_./-]+\.md)`", (ROOT / doc).read_text(encoding="utf-8")):
                with self.subTest(doc=doc, ref=ref):
                    self.assertTrue((ROOT / ref).is_file(), f"{doc} refers to {ref}, which the package does not carry")


class ReleaseDocMatchesWorkflowTest(unittest.TestCase):
    """`docs/RELEASE.md` says what `release.yml` does and needs; a change to one without the other fails here."""

    def setUp(self) -> None:
        self.doc = (ROOT / "docs" / "RELEASE.md").read_text(encoding="utf-8")
        self.flow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    def test_the_environment_the_workflow_uses_is_the_one_the_doc_tells_the_owner_to_create(self) -> None:
        env = re.search(r"environment:\s*\n\s*name:\s*(\S+)", self.flow).group(1)
        self.assertIn(f"`{env}`", self.doc)

    def test_the_tag_the_doc_names_is_v_plus_the_package_version_the_workflow_checks(self) -> None:
        import gatedtrain_pack_kit
        self.assertIn(f"`v{gatedtrain_pack_kit.__version__}`", self.doc)
        self.assertRegex(self.flow, r'tags:\s*\["v\*"\]')
        self.assertIn('test "$TAG" = "v$version"', self.flow)

    def test_the_doc_names_the_workflow_file_the_pypi_publisher_must_point_at(self) -> None:
        self.assertTrue((ROOT / ".github" / "workflows" / "release.yml").is_file())
        self.assertIn("`release.yml`", self.doc)
        self.assertIn("id-token: write", self.flow)

    def test_the_framework_versions_the_doc_says_the_workflow_tests_are_the_ones_it_installs(self) -> None:
        installed = sorted(set(re.findall(r"gatedtrain==([0-9.]+)", self.flow)))
        self.assertEqual(installed, ["0.8.0", "0.8.1"])
        for v in installed:
            self.assertIn(f"`gatedtrain` {v}", self.doc)

    def test_the_doc_states_one_build_through_the_gate_and_that_nothing_is_released_yet(self) -> None:
        self.assertIn("tools/check_package.py --outdir dist", self.flow)
        self.assertIn("--outdir", self.doc)
        for stale in ("from a second build", "this second build", "two builds"):          # the statements decision 3 replaced
            self.assertNotIn(stale, self.doc)
            self.assertNotIn(stale, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIn("There is no second build", self.doc)
        self.assertIn("the release happens when the tag is pushed", self.doc)        # the status line of the release doc

    # decision 2 (owner, 2026-12-20): tag ruleset + required reviewers on `pypi`, `workflow_dispatch` kept for re-runs

    def test_the_trigger_policy_is_recorded_in_the_doc_the_readme_and_the_changelog(self) -> None:
        for text in (self.doc, (ROOT / "README.md").read_text(encoding="utf-8"),
                     (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")):
            self.assertIn("tag ruleset", text)
            self.assertIn("required reviewers", text)
            self.assertIn("workflow_dispatch", text)
        self.assertIn("re-run", self.doc)

    def test_the_workflow_keeps_the_manual_run_for_an_existing_tag_and_the_gated_publish_environment(self) -> None:
        self.assertRegex(self.flow, r"workflow_dispatch:\s*\n\s*inputs:\s*\n\s*tag:")
        self.assertRegex(self.flow, r"publish:[\s\S]*environment:\s*\n\s*name:\s*pypi")      # the reviewers apply to this job
        self.assertNotIn("id-token", self.flow.split("  publish:")[0])                         # only the publish job may mint a token

    def test_no_statement_says_the_decided_points_are_still_open(self) -> None:
        for name in ("README.md", "CHANGELOG.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for stale in ("stay open", "open (owner)", "owner-side)."):
                self.assertNotIn(stale, text, f"{name}: {stale}")
        self.assertNotIn("Decide the open points", self.doc)
        self.assertNotIn("the recommended answer", self.doc)


class FrameworkRequestTest(unittest.TestCase):
    """`docs/FRAMEWORK-REQUEST.md` asks the framework for named constants; it must stay true to what the kit does today."""

    def setUp(self) -> None:
        self.note = (ROOT / "docs" / "FRAMEWORK-REQUEST.md").read_text(encoding="utf-8")

    def test_the_note_names_each_request_and_the_kit_code_it_would_replace(self) -> None:
        for needle in ("rerun", "MM-38", "FRAMEWORK_KEYS", "FRAMEWORK_RULES_A_PACK_RAISES", "machine._key", "SCENARIO_ENTRY_POINT_GROUP"):
            self.assertIn(needle, self.note)
        self.assertIn("does not change", self.note)                 # a request: the kit asks, the framework decides

    def test_the_kit_still_has_the_two_copies_the_note_describes(self) -> None:
        from gatedtrain_pack_kit import decisions, rules
        self.assertEqual(decisions.FRAMEWORK_KEYS, frozenset({"rerun"}))
        self.assertEqual(rules.FRAMEWORK_RULES_A_PACK_RAISES, frozenset({"MM-38"}))

    def test_the_readme_points_to_the_note_and_the_docs_listed_in_the_docs_exist(self) -> None:
        self.assertIn("`docs/FRAMEWORK-REQUEST.md`", (ROOT / "README.md").read_text(encoding="utf-8"))
        for doc in ("docs/RELEASE.md", "docs/FRAMEWORK-REQUEST.md"):
            for ref in re.findall(r"`(docs/[A-Za-z0-9_./-]+\.md)`", (ROOT / doc).read_text(encoding="utf-8")):
                self.assertTrue((ROOT / ref).is_file(), f"{doc} refers to {ref}")

    def test_no_file_that_ships_says_the_kit_is_unreleased_or_has_no_remote_or_is_not_yet_used(self) -> None:   # RELEASE.md step 5
        stale = ("prepared, not published", "unreleased", "No remote repository", "not yet used", "NOT YET USED",
                 "has not been released", "Until the kit is on PyPI", "until the kit is on PyPI", "until then")
        for name in ("README.md", "CHANGELOG.md", "docs/RELEASE.md", ".github/workflows/release.yml", "tools/make_kit_lock.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for needle in stale:
                if name == "docs/RELEASE.md" and needle in ("unreleased", "prepared, not published", "No remote repository"):
                    continue                         # step 5 quotes the lines it tells the owner to change
                self.assertNotIn(needle, text, f"{name}: {needle!r}")

    def test_the_changelog_heading_of_this_version_is_the_first_release_and_the_readme_installs_from_pypi(self) -> None:
        import gatedtrain_pack_kit
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## {gatedtrain_pack_kit.__version__} (first release)", changelog)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn('python -m pip install "gatedtrain-pack-kit>=0.1,<0.2"', readme)
        self.assertIn("is the first release", readme)

    def test_release_doc_step_5_is_marked_done_and_names_what_remains(self) -> None:
        doc = (ROOT / "docs" / "RELEASE.md").read_text(encoding="utf-8")
        step5 = doc[doc.index("5. **Make the tree say"):doc.index("6. **Tag.**")]
        self.assertIn("Done", step5)


if __name__ == "__main__":
    unittest.main()
