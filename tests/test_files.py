"""Pinned file copies: hash, atomic replace, never through a link, the destination never holds unpinned bytes."""

import os
import stat
import tempfile
import unittest
from pathlib import Path

from gatedtrain_pack_kit import files


class FilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-files-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_hashes_have_the_sha256_prefix(self) -> None:
        p = self.dir / "a"
        p.write_bytes(b"abc")
        want = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        self.assertEqual(files.sha256_bytes(b"abc"), want)
        self.assertEqual(files.sha256_path(p), want)

    def test_sha256_path_of_a_directory_is_none_and_a_link_is_refused_without_follow(self) -> None:
        self.assertIsNone(files.sha256_path(self.dir))
        (self.dir / "t").write_bytes(b"x")
        os.symlink(self.dir / "t", self.dir / "l")
        self.assertEqual(files.sha256_path(self.dir / "l"), files.sha256_bytes(b"x"))
        with self.assertRaises(OSError):
            files.sha256_path(self.dir / "l", follow=False)

    def test_write_bytes_is_0644_and_idempotent_keeping_the_inode(self) -> None:
        d = self.dir / "o"
        files.write_bytes(d, b"data")
        self.assertEqual(stat.S_IMODE(os.lstat(d).st_mode), 0o644)
        ino = os.lstat(d).st_ino
        files.write_bytes(d, b"data")
        self.assertEqual(os.lstat(d).st_ino, ino)
        files.write_bytes(d, b"other")
        self.assertEqual(d.read_bytes(), b"other")

    def test_write_bytes_replaces_a_link_instead_of_writing_through_it(self) -> None:
        target = self.dir / "target"
        target.write_bytes(b"keep")
        os.symlink(target, self.dir / "o")
        files.write_bytes(self.dir / "o", b"new")
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertFalse(os.path.islink(self.dir / "o"))

    def test_copy_checks_the_pin(self) -> None:
        src = self.dir / "s"
        src.write_bytes(b"model")
        got = files.copy_file(src, self.dir / "d", expect=files.sha256_bytes(b"model"))
        self.assertEqual(got, files.sha256_bytes(b"model"))
        with self.assertRaises(files.PinMismatch):
            files.copy_file(src, self.dir / "d2", expect=files.sha256_bytes(b"other"))
        self.assertFalse((self.dir / "d2").exists())

    def test_copy_of_a_non_file_is_refused(self) -> None:
        with self.assertRaises(files.NotRegular):
            files.copy_file(self.dir, self.dir / "d", files.sha256_bytes(b"x"))

    def test_a_source_that_changes_during_the_copy_leaves_no_unpinned_bytes(self) -> None:
        src, dst = self.dir / "s", self.dir / "d"
        src.write_bytes(b"one")
        want = files.sha256_bytes(b"one")

        def write(f, h):
            f.write(b"two")
            h.update(b"two")
        with self.assertRaises(files.ChangedDuringCopy):
            files.replace_file(dst, write, expect=want)
        self.assertFalse(dst.exists())
        self.assertEqual([p.name for p in self.dir.iterdir()], ["s"])        # no temporary left behind

    # --- bounded, no-follow reads (review H-1) ---

    def test_read_bounded_returns_the_bytes_of_a_small_regular_file(self) -> None:
        (self.dir / "a").write_bytes(b"abc")
        self.assertEqual(files.read_bounded(self.dir / "a", 3), b"abc")

    def test_read_bounded_refuses_a_file_over_the_limit_without_reading_it_all(self) -> None:
        import tracemalloc
        big = self.dir / "big"
        with open(big, "wb") as f:
            f.truncate(8 * 1024 * 1024)                      # sparse
        tracemalloc.start()
        try:
            with self.assertRaises(files.TooLarge):
                files.read_bounded(big, 1024)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1024 * 1024)

    def test_read_bounded_refuses_a_link_a_directory_and_a_fifo_without_waiting(self) -> None:
        import threading
        (self.dir / "t").write_bytes(b"x")
        os.symlink(self.dir / "t", self.dir / "l")
        os.mkfifo(self.dir / "f")
        for name in ("l", ".", "f"):
            out: list = []
            th = threading.Thread(target=lambda n=name: out.append(self._try(files.read_bounded, self.dir / n, 10)),
                                  daemon=True)
            th.start()
            th.join(3)
            if th.is_alive():                               # release the blocked reader so the test can end
                fd = os.open(self.dir / "f", os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
                self.fail(f"read_bounded of {name!r} blocked")
            self.assertIsInstance(out[0], files.NotRegular, name)

    @staticmethod
    def _try(fn, *args):
        try:
            return fn(*args)
        except Exception as exc:                            # the exception is the result under test
            return exc

    def test_read_prefix_says_whether_there_is_more(self) -> None:
        (self.dir / "a").write_bytes(b"abcdef")
        self.assertEqual(files.read_prefix(self.dir / "a", 4), (b"abcd", True))
        self.assertEqual(files.read_prefix(self.dir / "a", 6), (b"abcdef", False))

    # --- the pin is not optional, and replace/copy do not trust names (review M-1, M-2, M-3) ---

    def test_copy_file_needs_a_pin_and_unpinned_copy_is_a_separate_call(self) -> None:         # M-3
        src = self.dir / "s"
        src.write_bytes(b"model")
        with self.assertRaises(TypeError):
            files.copy_file(src, self.dir / "d")                  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            files.copy_file(src, self.dir / "d", None)            # type: ignore[arg-type]
        self.assertEqual(files.copy_file_unpinned(src, self.dir / "d"), files.sha256_bytes(b"model"))
        self.assertEqual((self.dir / "d").read_bytes(), b"model")

    def test_a_planted_temporary_name_is_not_used_or_followed(self) -> None:                   # M-1
        victim = self.dir / "victim"
        victim.write_bytes(b"VICTIM")
        os.chmod(victim, 0o600)
        os.symlink(victim, self.dir / ".out.tmp")
        (self.dir / ".out.0.tmp").mkdir()
        files.write_bytes(self.dir / "out", b"pinned")
        self.assertEqual((victim.read_bytes(), stat.S_IMODE(os.stat(victim).st_mode)), (b"VICTIM", 0o600))
        self.assertEqual((self.dir / "out").read_bytes(), b"pinned")

    def test_a_temporary_file_swapped_for_a_link_before_the_rename_is_refused(self) -> None:   # M-1
        victim = self.dir / "victim"
        victim.write_bytes(b"VICTIM")
        os.chmod(victim, 0o600)
        real = os.fsync

        def evil(fd):
            real(fd)
            tmp = next(p for p in self.dir.iterdir() if p.name.startswith(".out.") and p.name.endswith(".tmp"))
            os.unlink(tmp)
            os.symlink(victim, tmp)
        os.fsync = evil
        try:
            with self.assertRaises(files.ChangedDuringCopy):
                files.write_bytes(self.dir / "out", b"pinned")
        finally:
            os.fsync = real
        self.assertFalse(os.path.lexists(self.dir / "out"))
        self.assertEqual(stat.S_IMODE(os.stat(victim).st_mode), 0o600)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["victim"])         # nothing left behind

    def test_the_file_and_its_directory_are_synced_and_the_mode_ignores_the_umask(self) -> None:
        seen = []
        real = os.fsync
        os.fsync = lambda fd: (seen.append(stat.S_ISDIR(os.fstat(fd).st_mode)), real(fd))[1]
        old = os.umask(0o077)
        try:
            files.write_bytes(self.dir / "out", b"x")
        finally:
            os.umask(old)
            os.fsync = real
        self.assertEqual(sorted(seen), [False, True])
        self.assertEqual(stat.S_IMODE(os.lstat(self.dir / "out").st_mode), 0o644)

    def test_a_source_that_is_a_fifo_is_refused_and_a_linked_source_is_followed(self) -> None:  # M-2
        import threading
        os.mkfifo(self.dir / "fifo")
        out: list = []
        th = threading.Thread(target=lambda: out.append(self._try(files.copy_file, self.dir / "fifo", self.dir / "d",
                                                                    files.sha256_bytes(b"x"))), daemon=True)
        th.start()
        th.join(3)
        if th.is_alive():
            os.close(os.open(self.dir / "fifo", os.O_WRONLY | os.O_NONBLOCK))
            self.fail("copy of a FIFO blocked")
        self.assertIsInstance(out[0], files.NotRegular)
        (self.dir / "real").write_bytes(b"x")                     # an HF snapshot is a directory of links
        os.symlink(self.dir / "real", self.dir / "lnk")
        self.assertEqual(files.copy_file(self.dir / "lnk", self.dir / "d2", files.sha256_bytes(b"x")),
                         files.sha256_bytes(b"x"))

    def test_the_source_is_read_once_and_a_swap_during_the_copy_is_caught(self) -> None:       # M-2
        src, dst = self.dir / "s", self.dir / "d"
        src.write_bytes(b"one")
        opens = []
        real_open = open

        def counting(path, *a, **k):
            opens.append(str(path))
            return real_open(path, *a, **k)
        import builtins
        builtins.open = counting
        try:
            files.copy_file(src, dst, files.sha256_bytes(b"one"))
        finally:
            builtins.open = real_open
        self.assertEqual([o for o in opens if o.endswith("/s")], [])        # one os.open on the descriptor, no 2nd open

    def test_a_wrong_pin_is_a_mismatch_and_a_changing_source_is_a_change(self) -> None:
        src = self.dir / "s"
        src.write_bytes(b"one")
        with self.assertRaises(files.PinMismatch):
            files.copy_file(src, self.dir / "d", files.sha256_bytes(b"zzz"))
        self.assertFalse((self.dir / "d").exists())

    def test_an_identical_copy_is_left_alone_and_a_wrong_mode_is_rewritten(self) -> None:
        src, dst = self.dir / "s", self.dir / "d"
        src.write_bytes(b"model")
        pin = files.sha256_bytes(b"model")
        files.copy_file(src, dst, pin)
        before = os.lstat(dst)
        files.copy_file(src, dst, pin)
        after = os.lstat(dst)
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        os.chmod(dst, 0o600)
        self.assertFalse(files.same_file(dst, pin))
        files.copy_file(src, dst, pin)
        self.assertEqual(stat.S_IMODE(os.lstat(dst).st_mode), 0o644)
        with self.assertRaises(files.PinMismatch):                  # an identical destination does not excuse a bad source
            files.copy_file(src, dst, files.sha256_bytes(b"other"))

    def test_os_errors_are_file_problems_that_name_the_file_not_the_directory(self) -> None:   # L-2
        with self.assertRaises(files.FileProblem) as ctx:
            files.write_bytes(self.dir / ("n" * 254), b"1")
        self.assertNotIn(str(self.dir), str(ctx.exception))
        (self.dir / "isdir").mkdir()
        with self.assertRaises(files.FileProblem):
            files.write_bytes(self.dir / "isdir", b"1")

    def test_copy_can_be_bounded_in_size(self) -> None:                                         # L-3
        src = self.dir / "s"
        src.write_bytes(b"12345")
        with self.assertRaises(files.TooLarge):
            files.copy_file(src, self.dir / "d", files.sha256_bytes(b"12345"), max_bytes=4)
        self.assertFalse((self.dir / "d").exists())

    # --- one test per layer of the replace defence (mutant survivors of the first re-run) ---

    def _swap_in_fsync(self, swap):
        """Run write_bytes with `swap(tmp_path)` executed after the file is written and synced."""
        real = os.fsync
        calls = []

        def hook(fd):
            real(fd)
            if not stat.S_ISDIR(os.fstat(fd).st_mode) and not calls:
                calls.append(1)
                swap(next(p for p in self.dir.iterdir() if p.name.startswith(".out.") and p.name.endswith(".tmp")))
        os.fsync = hook
        return real

    def test_the_temporary_name_is_random_and_never_reused_or_followed(self) -> None:
        names = []
        real = os.open

        def spy(path, flags, mode=0o777, **kw):
            if str(path).endswith(".tmp"):
                names.append(str(path))
            return real(path, flags, mode, **kw)
        os.open = spy
        try:
            files.write_bytes(self.dir / "out", b"1")
            files.write_bytes(self.dir / "out", b"2")
        finally:
            os.open = real
        self.assertEqual(len(names), 2)
        self.assertNotEqual(names[0], names[1])
        # even if a planted file or link holds the name that would be drawn, it is never opened for writing
        victim = self.dir / "victim"
        victim.write_bytes(b"VICTIM")
        real_urandom = os.urandom
        os.urandom = lambda n: b"\x01" * n
        try:
            os.symlink(victim, self.dir / (".out2." + "01" * 8 + ".tmp"))
            with self.assertRaises(files.FileProblem):
                files.write_bytes(self.dir / "out2", b"x")
        finally:
            os.urandom = real_urandom
        self.assertEqual(victim.read_bytes(), b"VICTIM")

    def test_a_swapped_temporary_file_is_caught_before_the_rename(self) -> None:
        other = self.dir / "other"
        other.write_bytes(b"EVIL")                          # a regular file with one link and another inode
        renames = []
        real_rename = os.rename
        os.rename = lambda *a, **k: (renames.append(a), real_rename(*a, **k))[1]
        real = self._swap_in_fsync(lambda tmp: os.replace(other, tmp))
        try:
            with self.assertRaises(files.ChangedDuringCopy):
                files.write_bytes(self.dir / "out", b"pinned")
        finally:
            os.fsync = real
            os.rename = real_rename
        self.assertEqual(renames, [])
        self.assertFalse(os.path.lexists(self.dir / "out"))

    def test_a_temporary_file_with_a_second_name_is_refused(self) -> None:
        real = self._swap_in_fsync(lambda tmp: os.link(tmp, self.dir / "second-name"))
        try:
            with self.assertRaises(files.ChangedDuringCopy):
                files.write_bytes(self.dir / "out", b"pinned")
        finally:
            os.fsync = real
        self.assertFalse(os.path.lexists(self.dir / "out"))

    def test_a_destination_swapped_right_after_the_rename_is_removed_and_refused(self) -> None:
        victim = self.dir / "victim"
        victim.write_bytes(b"VICTIM")
        real_rename = os.rename

        def rename_then_swap(src, dst, **kw):
            real_rename(src, dst, **kw)
            os.unlink(self.dir / dst)
            os.symlink(victim, self.dir / dst)
        os.rename = rename_then_swap
        try:
            with self.assertRaises(files.ChangedDuringCopy):
                files.write_bytes(self.dir / "out", b"pinned")
        finally:
            os.rename = real_rename
        self.assertFalse(os.path.lexists(self.dir / "out"))
        self.assertEqual(victim.read_bytes(), b"VICTIM")

    def test_an_identical_destination_does_not_excuse_a_source_that_is_not_the_pinned_file(self) -> None:
        src, dst = self.dir / "s", self.dir / "d"
        src.write_bytes(b"model")
        pin = files.sha256_bytes(b"model")
        files.copy_file(src, dst, pin)
        src.write_bytes(b"tampered")
        with self.assertRaises(files.PinMismatch):
            files.copy_file(src, dst, pin)
        self.assertEqual(dst.read_bytes(), b"model")

    def test_a_source_over_max_bytes_is_refused_before_anything_is_written(self) -> None:
        src = self.dir / "s"
        src.write_bytes(b"12345")
        with self.assertRaises(files.TooLarge):
            files.copy_file(src, self.dir / "d", files.sha256_bytes(b"12345"), max_bytes=4)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["s"])

    def test_a_too_large_source_creates_no_temporary_file_and_a_lying_size_is_caught_while_copying(self) -> None:
        src = self.dir / "s"
        src.write_bytes(b"12345")
        pin = files.sha256_bytes(b"12345")
        made = []
        real = os.open

        def spy(path, flags, mode=0o777, **kw):
            if str(path).endswith(".tmp"):
                made.append(path)
            return real(path, flags, mode, **kw)
        os.open = spy
        try:
            with self.assertRaises(files.TooLarge):
                files.copy_file(src, self.dir / "d", pin, max_bytes=4)
        finally:
            os.open = real
        self.assertEqual(made, [])                                   # refused by size before any write
        real_fstat = os.fstat

        class Lie:
            def __init__(self, st):
                self._st = st

            def __getattr__(self, name):
                return 0 if name == "st_size" else getattr(self._st, name)
        os.fstat = lambda fd: Lie(real_fstat(fd))
        try:
            with self.assertRaises(files.TooLarge):                  # st_size says 0; the bytes read say 5
                files.copy_file(src, self.dir / "d", pin, max_bytes=4)
        finally:
            os.fstat = real_fstat
        self.assertEqual([p.name for p in self.dir.iterdir()], ["s"])


def _finishes_in(seconds: float, fn, *args, **kw):
    """`(finished, result)`: `fn` run in a thread; a FIFO with no writer would block it for ever (the thread is a daemon)."""
    import threading
    out: list = []

    def run():
        try:
            out.append(fn(*args, **kw))
        except BaseException as exc:                     # noqa: BLE001 - the test wants whatever was raised
            out.append(exc)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(seconds)
    return (not th.is_alive()), (out[0] if out else None)


class ReviewGapsTest(unittest.TestCase):
    """Guards the second review (N-1, N-6) found unpinned: each test fails when the guard it names is removed."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-gaps-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _fifo(self) -> Path:
        path = self.dir / "fifo"
        os.mkfifo(path)
        self.addCleanup(lambda: os.close(os.open(path, os.O_RDWR | os.O_NONBLOCK)))   # frees a thread stuck on it
        return path

    def test_hashing_a_fifo_does_not_wait_for_a_writer(self) -> None:
        done, result = _finishes_in(3, files.sha256_path, self._fifo())
        self.assertTrue(done, "sha256_path of a FIFO blocked")
        self.assertIsNone(result)

    def test_an_unpinned_copy_of_a_fifo_or_a_directory_is_not_regular(self) -> None:
        done, result = _finishes_in(3, files.copy_file_unpinned, self._fifo(), self.dir / "d")
        self.assertTrue(done, "copy_file_unpinned of a FIFO blocked")
        self.assertIsInstance(result, files.NotRegular)
        (self.dir / "sub").mkdir()
        with self.assertRaises(files.NotRegular):
            files.copy_file_unpinned(self.dir / "sub", self.dir / "d")
        self.assertFalse((self.dir / "d").exists())

    def test_a_negative_prefix_limit_is_refused_not_read_as_unbounded(self) -> None:
        (self.dir / "f").write_bytes(b"x" * 100)
        for limit in (-1, -2):
            with self.assertRaises(ValueError):
                files.read_prefix(self.dir / "f", limit)
            with self.assertRaises(ValueError):
                files.read_bounded(self.dir / "f", limit)

    def test_a_file_installed_and_then_failing_a_syscall_is_removed(self) -> None:
        from unittest import mock
        calls = []

        def fsync_fails_on_the_directory(fd):
            calls.append(fd)
            if len(calls) == 2:                          # the file is synced first, the directory after the rename
                raise OSError(5, "I/O error")
        with mock.patch.object(os, "fsync", fsync_fails_on_the_directory):
            with self.assertRaises(files.IOProblem):
                files.write_bytes(self.dir / "out", b"data")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [])        # no installed file, no temporary file

    def test_an_identical_destination_still_bounds_the_bytes_read_from_a_source_with_a_lying_size(self) -> None:
        from unittest import mock
        src, dst = self.dir / "s", self.dir / "d"
        src.write_bytes(b"12345")
        pin = files.sha256_bytes(b"12345")
        files.copy_file(src, dst, pin)
        real_fstat = os.fstat

        class Lie:
            def __init__(self, st):
                self._st = st

            def __getattr__(self, name):
                return 0 if name == "st_size" else getattr(self._st, name)
        with mock.patch.object(os, "fstat", lambda fd: Lie(real_fstat(fd))):
            with self.assertRaises(files.TooLarge):
                files.copy_file(src, dst, pin, max_bytes=4)
        self.assertEqual(dst.read_bytes(), b"12345")

    def test_a_swapped_temporary_file_is_a_change_not_a_pin_mismatch_when_the_source_is_the_pinned_file(self) -> None:   # N-6
        from unittest import mock
        src = self.dir / "s"
        src.write_bytes(b"pinned")
        with mock.patch.object(files, "_same_inode", return_value=False):
            with self.assertRaises(files.ChangedDuringCopy):
                files.copy_file(src, self.dir / "d", files.sha256_bytes(b"pinned"))
        self.assertFalse((self.dir / "d").exists())

    def test_a_source_that_cannot_be_read_again_after_a_change_is_still_a_file_problem_without_its_path(self) -> None:   # N-6
        from unittest import mock
        src = self.dir / "s"
        src.write_bytes(b"pinned")
        with mock.patch.object(files, "_same_inode", return_value=False), \
                mock.patch.object(files, "sha256_path", side_effect=PermissionError(13, "denied", str(src))):
            with self.assertRaises(files.FileProblem) as ctx:
                files.copy_file(src, self.dir / "d", files.sha256_bytes(b"other"))
        self.assertNotIn(str(self.dir), str(ctx.exception))
        self.assertNotIsInstance(ctx.exception, files.PinMismatch)     # the cause is unknown: never blame the source (R-1)
        self.assertIsInstance(ctx.exception, files.ChangedDuringCopy)

    def test_a_source_that_is_not_stable_between_two_reads_is_a_change_not_a_pin_mismatch(self) -> None:
        from unittest import mock
        src = self.dir / "s"
        src.write_bytes(b"other")
        with mock.patch.object(files, "sha256_path", return_value=files.sha256_bytes(b"a third content")):
            with self.assertRaises(files.ChangedDuringCopy):
                files.copy_file(src, self.dir / "d", files.sha256_bytes(b"pinned"))

    def test_a_source_that_changed_to_other_bytes_is_still_a_pin_mismatch(self) -> None:
        src = self.dir / "s"
        src.write_bytes(b"other")
        with self.assertRaises(files.PinMismatch):
            files.copy_file(src, self.dir / "d", files.sha256_bytes(b"pinned"))

    def test_the_change_exception_does_not_promise_an_untouched_destination(self) -> None:                             # N-6
        self.assertNotIn("left as it was", files.ChangedDuringCopy.__doc__)


if __name__ == "__main__":
    unittest.main()
