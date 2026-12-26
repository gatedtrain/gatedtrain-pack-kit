"""The owner-curated lock loader: a pin with provenance, malformed locks refused under the caller's rule."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from gatedtrain.errors import Refused

from gatedtrain_pack_kit.locks import SOURCE_FILES, enabled_base_ids, load_bases

H = "a" * 64
GOOD = {"schema_version": 1, "bases": [{
    "id": "m-1.5", "enabled": True, "hub_repo": "org/m", "commit": "c" * 40, "architecture": "XForCausalLM",
    "licence": "Apache-2.0", "files": {n: H for n in SOURCE_FILES}, "added_by": "owner", "added_on": "2026-12-04",
    "provenance": "hashes of the files at the commit"}]}


class LockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="tmp-kit-lock-"))
        self.addCleanup(lambda: [p.unlink() for p in self.dir.iterdir()] and None or self.dir.rmdir())

    def write(self, doc) -> Path:
        path = self.dir / "lock.json"
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
        return path

    def mutate(self, fn):
        doc = copy.deepcopy(GOOD)
        fn(doc["bases"][0])
        return doc

    def test_valid_lock_loads(self) -> None:
        bases = load_bases(self.write(GOOD), rule="PK-2", source_files=SOURCE_FILES)
        self.assertEqual(list(bases), ["m-1.5"])
        self.assertEqual(enabled_base_ids(bases), ("m-1.5",))

    def test_a_lock_that_is_a_link_to_a_regular_file_is_followed(self) -> None:
        real = self.write(GOOD)
        link = self.dir / "link.json"
        link.symlink_to(real)
        self.addCleanup(link.unlink)
        self.assertEqual(list(load_bases(link, rule="PK-2", source_files=SOURCE_FILES)), ["m-1.5"])

    def test_malformed_locks_are_refused_under_the_callers_rule(self) -> None:
        cases = {
            "not json": "{", "schema": {**GOOD, "schema_version": 2}, "extra key": {**GOOD, "x": 1},
            "no bases": {"schema_version": 1, "bases": []},
            "short commit": self.mutate(lambda b: b.update(commit="c1899de")),
            "upper commit": self.mutate(lambda b: b.update(commit="C" * 40)),
            "bad id": self.mutate(lambda b: b.update(id="Qwen 3")),
            "enabled not bool": self.mutate(lambda b: b.update(enabled=1)),
            "empty provenance": self.mutate(lambda b: b.update(provenance=" ")),
            "unknown key": self.mutate(lambda b: b.update(extra=1)),
            "short file hash": self.mutate(lambda b: b["files"].update({"config.json": "abc"})),
            "63-char file hash": self.mutate(lambda b: b["files"].update({"config.json": "a" * 63})),
            "path in files": self.mutate(lambda b: b["files"].update({"a/b": H})),
            "bad hash": self.mutate(lambda b: b["files"].update({"config.json": "zz"})),
            "missing source": self.mutate(lambda b: b["files"].pop("model.safetensors")),
            "duplicate": {**GOOD, "bases": GOOD["bases"] * 2},
        }
        for name, doc in cases.items():
            with self.subTest(name), self.assertRaises(Refused) as ctx:
                load_bases(self.write(doc), rule="PK-2", source_files=SOURCE_FILES)
            self.assertEqual({p.rule for p in ctx.exception.problems}, {"PK-2"})

    def test_missing_file_is_refused(self) -> None:
        with self.assertRaises(Refused):
            load_bases(self.dir / "absent.json", rule="PK-2", source_files=SOURCE_FILES)

    def test_a_pack_may_name_its_own_source_files(self) -> None:
        doc = self.mutate(lambda b: b.update(files={"w.bin": H}))
        self.assertEqual(list(load_bases(self.write(doc), rule="PK-2", source_files=("w.bin",))), ["m-1.5"])
        with self.assertRaises(Refused):
            load_bases(self.write(doc), rule="PK-2", source_files=SOURCE_FILES)

    def test_disabled_bases_are_not_enabled(self) -> None:
        doc = self.mutate(lambda b: b.update(enabled=False))
        self.assertEqual(enabled_base_ids(load_bases(self.write(doc), rule="PK-2", source_files=SOURCE_FILES)), ())

    def test_a_base_id_is_safe_as_a_path_part(self) -> None:                        # review M-6
        for bad in ("..", ".", ".hidden", "a..b", "-rf", "a.", "x" * 33):
            with self.subTest(bad), self.assertRaises(Refused):
                load_bases(self.write(self.mutate(lambda b, v=bad: b.update(id=v))), rule="PK-2", source_files=SOURCE_FILES)
        self.assertEqual(list(load_bases(self.write(self.mutate(lambda b: b.update(id="m-1.5.2"))), rule="PK-2",
                                         source_files=SOURCE_FILES)), ["m-1.5.2"])

    def test_a_duplicate_json_key_is_refused(self) -> None:                         # review M-6
        text = json.dumps(GOOD).replace('"enabled": true', '"enabled": false, "enabled": true')
        with self.assertRaises(Refused):
            load_bases(self.write(text), rule="PK-2", source_files=SOURCE_FILES)

    def test_schema_version_true_and_json_constants_are_refused(self) -> None:      # review M-6
        with self.assertRaises(Refused):
            load_bases(self.write({**GOOD, "schema_version": True}), rule="PK-2", source_files=SOURCE_FILES)
        with self.assertRaises(Refused):
            load_bases(self.write(json.dumps(GOOD).replace('"enabled": true', '"enabled": NaN')), rule="PK-2",
                       source_files=SOURCE_FILES)

    def test_file_names_are_plain(self) -> None:                                    # review M-6
        for name in ("a\nb", "a\\b", ".hidden", "a b", "..x/y", "é"):
            with self.subTest(name), self.assertRaises(Refused):
                load_bases(self.write(self.mutate(lambda b, n=name: b["files"].update({n: H}))), rule="PK-2",
                           source_files=SOURCE_FILES)

    def test_a_hostile_lock_file_is_refused_not_a_crash(self) -> None:              # review M-6
        for text in ("[" * 100000, "{" * 100000, "x" * (2 * 1024 * 1024)):
            with self.subTest(text[:3]), self.assertRaises(Refused):
                load_bases(self.write(text), rule="PK-2", source_files=SOURCE_FILES)

    def test_a_lock_over_the_size_limit_is_refused_even_when_it_is_valid_json(self) -> None:
        from gatedtrain_pack_kit.locks import MAX_LOCK_BYTES
        self.assertEqual(MAX_LOCK_BYTES, 1024 * 1024)
        big = self.mutate(lambda b: b.update(provenance="p" * (MAX_LOCK_BYTES + 1)))
        with self.assertRaises(Refused):
            load_bases(self.write(big), rule="PK-2", source_files=SOURCE_FILES)

    def test_source_files_has_no_default(self) -> None:                             # review L-10
        with self.assertRaises(TypeError):
            load_bases(self.write(GOOD), rule="PK-2")                  # type: ignore[call-arg]


if __name__ == "__main__":
    unittest.main()
