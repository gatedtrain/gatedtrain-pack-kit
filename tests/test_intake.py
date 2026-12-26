"""The intake checker skeleton: counts and row indexes only, never content; rows that fit under the cap."""

import json
import tempfile
import unittest
from pathlib import Path

from gatedtrain_pack_kit import intake


def row_ok(row) -> bool:
    return isinstance(row, dict) and isinstance(row.get("input"), str) and row["input"] != "" and "label" in row


def row_ok_any(row) -> bool:
    return isinstance(row, dict)


class IntakeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-intake-")
        self.addCleanup(self.tmp.cleanup)

    def file(self, text: str | bytes) -> Path:
        p = Path(self.tmp.name) / "d.jsonl"
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
        return p

    def test_split_rows_splits_on_newline_only(self) -> None:
        self.assertEqual(intake.split_rows("a b\nc\n".encode()), ["a b", "c"])
        self.assertEqual(intake.split_rows(b""), [])

    def test_rows_that_fit(self) -> None:
        lines = ["aaaa", "bb", "cccccc"]               # 5, 3, 7 bytes with the newline
        self.assertEqual(intake.rows_that_fit(lines, 8), 2)
        self.assertEqual(intake.rows_that_fit(lines, 4), 0)
        self.assertEqual(intake.rows_that_fit(lines, 100), 3)

    def test_rows_needed_divides_the_framework_plan_by_the_framework_fraction_and_rounds_up(self) -> None:
        import math
        from unittest import mock
        from gatedtrain import gates
        from gatedtrain.ainative import sealed_eval
        plan = gates.plan(sealed_eval.power_clause(intake.PLANNING_ALPHA),
                          {"sigma": sealed_eval.PILOT_SIGMA, "source": sealed_eval.PILOT_SOURCE}, n_available=1)["n_required"]
        for fraction in (0.5, 0.3, 0.07):
            with self.subTest(fraction), mock.patch.object(sealed_eval, "MAX_SEALED_FRACTION", fraction):
                self.assertEqual(intake.rows_needed(), math.ceil(plan / fraction))

    def test_rows_that_fit_counts_bytes_not_characters(self) -> None:
        self.assertEqual(intake.rows_that_fit(["é"], 2), 0)         # 2 bytes + newline = 3
        self.assertEqual(intake.rows_that_fit(["é"], 3), 1)

    def test_rows_needed_is_the_frameworks_project_file_size(self) -> None:         # review H-2
        import hashlib
        from gatedtrain.ainative import sealed_eval
        from gatedtrain.ainative.alpha_investing import PLANNING_ALPHA
        need = intake.rows_needed()

        def more(n: int) -> int:
            raw = ("\n".join(json.dumps({"input": f"q{i}", "label": i % 2}) for i in range(n)) + "\n").encode()
            return sealed_eval.split_data(raw, "sha256:" + hashlib.sha256(raw).hexdigest(),
                                          planning_alpha=PLANNING_ALPHA)["more"]
        self.assertEqual((more(need - 1) > 0, more(need)), (True, 0))

    def test_the_old_two_argument_arithmetic_is_gone(self) -> None:
        with self.assertRaises(TypeError):
            intake.rows_needed(399, 0.5)

    def test_check_lists_bad_row_indexes_only(self) -> None:
        good = json.dumps({"input": "q", "label": "a"})
        got = intake.check(self.file(f'{good}\nnot json\n{{"input":"","label":1}}\n{good}\n'), row_ok)
        self.assertEqual(got["rows"], 4)
        self.assertEqual(got["bad"], [1, 2])
        self.assertEqual(got["duplicates"], 1)
        self.assertIsNone(got["problem"])
        self.assertNotIn("not json", json.dumps(got))

    def test_check_problems(self) -> None:
        self.assertEqual(intake.check(Path(self.tmp.name) / "none", row_ok)["problem"], "unreadable")
        self.assertEqual(intake.check(self.file(b"\xff\xfe"), row_ok)["problem"], "unreadable")
        self.assertEqual(intake.check(self.file(""), row_ok)["problem"], "empty")

    def test_too_large_reports_rows_that_fit_and_a_lower_bound_of_the_rows(self) -> None:
        line = json.dumps({"input": "x" * 20, "label": 1})
        got = intake.check(self.file((line + "\n") * 10), row_ok, cap=len(line) * 3 + 4)
        self.assertEqual((got["problem"], got["rows_that_fit"], got["rows_exact"]), ("too_large", 3, False))
        self.assertGreaterEqual(got["rows"], 3)
        self.assertTrue(intake.check(self.file((line + "\n") * 2), row_ok)["rows_exact"])

    def test_a_row_ending_one_byte_past_the_cap_is_not_a_row_that_fits(self) -> None:
        got = intake.check(self.file(b"abcd\nxy\n"), row_ok, cap=4)          # the first row and its newline are 5 bytes
        self.assertEqual((got["problem"], got["rows"], got["rows_that_fit"], got["rows_exact"]),
                         ("too_large", 0, 0, False))

    def test_a_file_over_the_cap_is_not_read_whole(self) -> None:          # review H-1
        import tracemalloc
        p = Path(self.tmp.name) / "big.jsonl"
        with open(p, "wb") as f:
            f.truncate(8 * 1024 * 1024)
        tracemalloc.start()
        try:
            got = intake.check(p, row_ok, cap=4096)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(got["problem"], "too_large")
        self.assertLess(peak, 1024 * 1024)

    def test_a_fifo_a_link_and_a_directory_are_unreadable_and_nothing_waits(self) -> None:    # review H-1
        import os
        import threading
        d = Path(self.tmp.name)
        target = self.file('{"input":"a","label":1}\n')
        os.symlink(target, d / "link")
        os.mkfifo(d / "fifo")
        for name in ("link", "fifo", "."):
            out: list = []
            th = threading.Thread(target=lambda n=name: out.append(intake.check(d / n, row_ok)), daemon=True)
            th.start()
            th.join(3)
            if th.is_alive():
                os.close(os.open(d / "fifo", os.O_WRONLY | os.O_NONBLOCK))      # release the blocked reader
                self.fail(f"check of {name!r} blocked")
            self.assertEqual(out[0]["problem"], "unreadable", name)

    def test_the_default_cap_is_the_frameworks(self) -> None:
        from gatedtrain.ainative.limits import MAX_DATA_BYTES
        self.assertEqual(intake.DEFAULT_CAP, MAX_DATA_BYTES)

    def test_duplicates_ignore_key_order_and_use_the_packs_key(self) -> None:           # survivor, review L-4
        text = '{"input": {"a": 1, "b": 2}, "label": 1}\n{"input": {"b": 2, "a": 1}, "label": 1}\n'
        self.assertEqual(intake.check(self.file(text), row_ok_any)["duplicates"], 1)
        rows = '{"audio": "x", "label": 1}\n{"audio": "x", "label": 2}\n{"label": 3}\n{"label": 4}\n'
        got = intake.check(self.file(rows), row_ok_any, input_key="audio")
        self.assertEqual(got["duplicates"], 1)                  # rows without the key are not duplicates of each other

    def test_a_cut_inside_a_multibyte_character_is_still_too_large_not_unreadable(self) -> None:
        raw = (('{"input": "é", "label": 1}\n') * 10).encode()
        for c in range(1, 120):                                                  # many caps fall inside the é
            got = intake.check(self.file(raw), row_ok, cap=c)
            self.assertEqual(got["problem"], "too_large", c)

    def test_a_row_checker_may_raise_any_exception(self) -> None:
        for exc in (RuntimeError("x"), ValueError("x"), TypeError("x"), ZeroDivisionError()):
            def picky(row, e=exc):
                raise e
            got = intake.check(self.file('{"input": "q"}\n'), picky)
            self.assertEqual(got["bad"], [0], repr(exc))

    def test_a_cap_above_the_frameworks_is_clamped(self) -> None:             # review M-5
        from gatedtrain.ainative.limits import MAX_DATA_BYTES
        over = Path(self.tmp.name) / "over.jsonl"
        with open(over, "wb") as f:
            f.truncate(MAX_DATA_BYTES + 1)
        got = intake.check(over, lambda r: True, cap=10 ** 12)
        self.assertEqual(got["problem"], "too_large")
        self.assertEqual(intake.rows_that_fit(["x"], 10 ** 12), 1)
        with self.assertRaises(ValueError):
            intake.check(over, row_ok, cap=0)

    def test_hostile_rows_are_bad_rows_not_crashes(self) -> None:              # review M-4
        good = json.dumps({"input": "q", "label": "a"})
        deep = "[" * 200000
        got = intake.check(self.file(f"{good}\n{deep}\n{good}\n"), row_ok)
        self.assertEqual((got["bad"], got["problem"]), ([1], None))

    def test_a_row_checker_that_raises_marks_the_row_bad_and_leaks_nothing(self) -> None:    # review M-4
        def picky(row):
            raise KeyError("SECRET-ROW-CONTENT")
        got = intake.check(self.file('{"input": "q"}\n'), picky)
        self.assertEqual((got["bad"], got["bad_count"], got["problem"]), ([0], 1, None))
        self.assertNotIn("SECRET", json.dumps(got))

    def test_listing_is_capped(self) -> None:
        got = intake.check(self.file("x\n" * 50), row_ok)
        self.assertEqual((len(got["bad"]), got["bad_count"]), (intake.MAX_LISTED, 50))


if __name__ == "__main__":
    unittest.main()
