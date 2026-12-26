"""Test helpers for packs: load a container script by path, scan a tree for machine facts, the fake vllm."""

import tempfile
import unittest
from pathlib import Path

from gatedtrain_pack_kit import testing


class TestingHelpers(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-testing-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_load_script_runs_a_file_by_path(self) -> None:
        (self.dir / "s.py").write_text("VALUE = 7\n")
        self.assertEqual(testing.load_script(self.dir / "s.py").VALUE, 7)

    def test_scan_finds_machine_facts_and_names_file_and_line(self) -> None:
        (self.dir / "a.py").write_text("ok = 1\nroot = '/home/someone/project'\n")      # machine-facts: allow
        (self.dir / "b.md").write_text("mail me at user@example.org\nsee /Users/xy/z\n")      # machine-facts: allow
        (self.dir / "c.py").write_text("p = '/usr/bin/env'\nu = 'https://example.org/docs'\n")
        found = testing.scan_machine_facts(self.dir)
        self.assertEqual(sorted((p.name, n) for p, n, _ in found), [("a.py", 2), ("b.md", 1), ("b.md", 2)])

    def test_scan_ignores_listed_names_and_binary_files(self) -> None:
        (self.dir / "a.py").write_text("x = '/home/someone'  # machine-facts: allow\n")
        (self.dir / "bin.dat").write_bytes(b"\xff/home/x\x00")      # machine-facts: allow
        self.assertEqual(testing.scan_machine_facts(self.dir), [])

    def test_every_fact_on_a_line_is_reported_and_a_version_is_not_an_address(self) -> None:     # review L-6
        (self.dir / "a.txt").write_text("evaluator wer.asr-task@0.1 and mail user@example.org and bob@example.net\n")      # machine-facts: allow
        got = [m for _, _, m in testing.scan_machine_facts(self.dir)]
        self.assertEqual(got, ["user@example.org", "bob@example.net"])      # machine-facts: allow

    def test_links_are_not_followed_out_of_the_tree_and_skipped_directories_stay_skipped(self) -> None:   # survivors
        outside = Path(tempfile.mkdtemp(prefix="tmp-kit-out-", dir=self.dir.parent))
        self.addCleanup(lambda: [p.unlink() for p in outside.iterdir()] and None or outside.rmdir())
        (outside / "o.txt").write_text("/home/someone\n")      # machine-facts: allow
        (self.dir / "link.txt").symlink_to(outside / "o.txt")
        (self.dir / ".venv").mkdir()
        (self.dir / ".venv" / "x.py").write_text("/home/someone\n")      # machine-facts: allow
        (self.dir / "nul.txt").write_bytes(b"/home/someone\x00\n")      # machine-facts: allow
        self.assertEqual(testing.scan_machine_facts(self.dir), [])

    def test_a_text_file_over_the_bound_is_reported_and_refused_loudly_not_skipped_silently(self) -> None:   # review R-4
        from unittest import mock
        big = self.dir / "big.txt"
        with open(big, "wb") as f:
            f.write(b"/home/someone\n")      # machine-facts: allow
            f.truncate(testing.MAX_SCANNED_BYTES + 1)
        (self.dir / "a.txt").write_text("/home/someone\n")      # machine-facts: allow
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("unbounded read")):
            report = testing.scan_report(self.dir)                  # never read whole
            self.assertEqual([(p.name, n) for p, n, _ in report.found], [("a.txt", 1)])
            self.assertEqual([(p.name, why) for p, why in report.skipped], [("big.txt", "over MAX_SCANNED_BYTES")])
            with self.assertRaises(testing.ScanIncomplete) as ctx:
                testing.scan_machine_facts(self.dir)
        self.assertEqual(ctx.exception.report.skipped, report.skipped)
        self.assertIn("big.txt", str(ctx.exception))
        self.assertNotIn(str(self.dir), str(ctx.exception))          # names, never the directory

    def test_the_scan_bound_is_four_mebibytes(self) -> None:                                              # review R-4
        self.assertEqual(testing.MAX_SCANNED_BYTES, 4 * 1024 * 1024)

    def test_a_file_that_is_not_utf8_or_cannot_be_read_is_reported_but_binary_and_links_are_not(self) -> None:   # review R-4
        from unittest import mock
        (self.dir / "latin.txt").write_bytes(b"caf\xe9 /home/someone\n")      # machine-facts: allow
        (self.dir / "nul.bin").write_bytes(b"\x00\xff")
        (self.dir / "real.txt").write_text("ok\n")
        (self.dir / "link.txt").symlink_to(self.dir / "real.txt")
        (self.dir / "denied.txt").write_text("secret /home/someone\n")      # machine-facts: allow
        real = testing.files.read_bounded

        def read_bounded(path, *a, **k):
            if Path(path).name == "denied.txt":
                raise PermissionError(13, "denied")
            return real(path, *a, **k)
        with mock.patch.object(testing.files, "read_bounded", read_bounded):
            report = testing.scan_report(self.dir)
        self.assertEqual(report.found, [])
        self.assertEqual(sorted((p.name, why) for p, why in report.skipped),
                         [("denied.txt", "unreadable"), ("latin.txt", "not UTF-8")])

    def test_a_tree_with_nothing_skipped_returns_the_facts_as_before(self) -> None:                       # review R-4
        (self.dir / "a.txt").write_text("/home/someone\n")      # machine-facts: allow
        report = testing.scan_report(self.dir)
        self.assertEqual(report.skipped, [])
        self.assertEqual(testing.scan_machine_facts(self.dir), report.found)
        self.assertEqual([(p.name, n, m) for p, n, m in report.found], [("a.txt", 1, "/home/someone")])    # machine-facts: allow

    def test_the_kit_itself_has_no_machine_facts_and_nothing_was_skipped(self) -> None:               # review N-8, R-4
        root = Path(__file__).resolve().parent.parent
        report = testing.scan_report(root)                  # sources, tests, tools, workflows and the docs
        self.assertEqual((report.found, report.skipped), ([], []))

    def test_fakevllm_is_importable_when_its_path_is_added(self) -> None:
        path = testing.fakevllm_path()
        self.assertTrue((path / "vllm" / "__init__.py").is_file())


if __name__ == "__main__":
    unittest.main()
