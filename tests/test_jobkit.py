"""Job helpers shared by every pack: arch list, entry count, lock pins, the owner's memory bound."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from gatedtrain.errors import Refused

from gatedtrain_pack_kit import jobkit


class JobKitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-job-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_cuda_arch(self) -> None:
        for ok in ("8.9", "9.0a", "9.0+PTX", "8.0 8.9", "7.5"):
            self.assertTrue(jobkit.valid_cuda_arch(ok), ok)
        for bad in ("", "8", "8.9;9.0", "8.9  9.0", " 8.9", 8.9, None, "8.9" + " 8.9" * 20):
            self.assertFalse(jobkit.valid_cuda_arch(bad), repr(bad))

    def test_input_entries_counts_read_only_mounts_without_following_links(self) -> None:
        (self.dir / "a" / "b").mkdir(parents=True)
        (self.dir / "a" / "f").write_text("x")
        (self.dir / "a" / "b" / "g").write_text("x")
        os.symlink(self.dir / "a", self.dir / "a" / "loop")
        ro = SimpleNamespace(host=str(self.dir / "a"), read_only=True)
        rw = SimpleNamespace(host=str(self.dir / "a"), read_only=False)
        self.assertEqual(jobkit.input_entries((ro,)), 1 + 4)         # the mount; b, f, loop, b/g
        self.assertEqual(jobkit.input_entries((rw,)), 0)

    def test_input_entries_looks_below_the_resolved_path_of_a_mount_that_is_a_link(self) -> None:
        (self.dir / "real").mkdir()
        (self.dir / "real" / "f").write_text("x")
        os.symlink(self.dir / "real", self.dir / "mount")
        ro = SimpleNamespace(host=str(self.dir / "mount"), read_only=True)
        self.assertEqual(jobkit.input_entries((ro,)), 1 + 1)

    def test_locked_version_needs_exactly_one_entry(self) -> None:
        lock = self.dir / "uv.lock"
        lock.write_text('[[package]]\nname = "trl"\nversion = "1.2.3"\n[[package]]\nname = "x"\nversion = "9"\n')
        self.assertEqual(jobkit.locked_version(lock, "trl"), "1.2.3")
        with self.assertRaises(RuntimeError):
            jobkit.locked_version(lock, "absent")
        with self.assertRaises(RuntimeError):
            jobkit.locked_version(self.dir / "none", "trl")
        lock.write_text('[[package]]\nname = "trl"\nversion = "1"\n[[package]]\nname = "trl"\nversion = "2"\n')
        with self.assertRaises(RuntimeError):
            jobkit.locked_version(lock, "trl")

    def test_require_pinned_image(self) -> None:
        jobkit.require_pinned_image("docker.io/x/y:1@sha256:" + "a" * 64)
        for bad in ("docker.io/x/y:1", "", None, "x@sha256:abc"):
            with self.assertRaises(ValueError):
                jobkit.require_pinned_image(bad)

    def test_memory_limit_can_only_be_lowered(self) -> None:
        self.assertEqual(jobkit.bounded_memory_limit(None, 22.5, rule="PK-4"), 22.5)
        self.assertEqual(jobkit.bounded_memory_limit(10, 22.5, rule="PK-4"), 10)
        self.assertEqual(jobkit.bounded_memory_limit(22.5, 22.5, rule="PK-4"), 22.5)
        for bad in (0, -1, True, "9", float("nan"), float("inf"), 22.6):
            with self.subTest(bad), self.assertRaises(Refused) as ctx:
                jobkit.bounded_memory_limit(bad, 22.5, rule="PK-4")
            self.assertEqual({p.rule for p in ctx.exception.problems}, {"PK-4"})

    def test_is_finite_number(self) -> None:
        for ok in (0, 1, -2.5, 10**30):
            self.assertTrue(jobkit.is_finite_number(ok), ok)
        for bad in (True, False, "1", None, float("nan"), float("inf"), 10**400):
            self.assertFalse(jobkit.is_finite_number(bad), repr(bad))

    def test_lock_sha256_of_a_file(self) -> None:
        (self.dir / "l").write_bytes(b"abc")
        self.assertEqual(jobkit.file_sha256_hex(self.dir / "l"),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_a_pinned_image_is_a_whole_reference_ending_in_a_digest(self) -> None:         # review M-7
        h = "a" * 64
        for ok in (f"img@sha256:{h}", f"registry.example:5000/org/img:1.2@sha256:{h}", f"org/Img_v2.1@sha256:{h}"):
            self.assertEqual(jobkit.require_pinned_image(ok), ok)
        for bad in (f"--privileged x@sha256:{h}", f"-x@sha256:{h}", f"a b@sha256:{h}", f"a\nb@sha256:{h}",
                    f"img@sha256:{h}\n", f"img@sha256:{h}x", f"img@sha256:{h} --rm", f"img@sha256:{h[:-1]}",
                    f"img@sha256:{h}@sha256:{h}", f"a..b@sha256:{h}", f"@sha256:{h}", "img:latest", "", None, 7):
            with self.subTest(repr(bad)), self.assertRaises(ValueError):
                jobkit.require_pinned_image(bad)

    def test_the_owners_bound_must_itself_be_a_positive_finite_number(self) -> None:       # review M-8
        for owner in (float("nan"), float("inf"), 0, -1.0, None, "24", True):
            with self.subTest(repr(owner)), self.assertRaises(Refused):
                jobkit.bounded_memory_limit(1.0, owner, rule="PK-4")
            with self.subTest("none " + repr(owner)), self.assertRaises(Refused):
                jobkit.bounded_memory_limit(None, owner, rule="PK-4")
        self.assertEqual(jobkit.bounded_memory_limit(None, 24.0, rule="PK-4"), 24.0)
        self.assertEqual(jobkit.bounded_memory_limit(12, 24.0, rule="PK-4"), 12)

    def test_the_hash_bound_is_16_mib(self) -> None:
        self.assertEqual(jobkit.MAX_HASHED_BYTES, 16 * 1024 * 1024)

    def test_file_sha256_hex_is_bounded_and_refuses_a_directory(self) -> None:             # review L-3
        (self.dir / "big").write_bytes(b"x" * (jobkit.MAX_HASHED_BYTES + 1))
        with self.assertRaises(RuntimeError):
            jobkit.file_sha256_hex(self.dir / "big")
        with self.assertRaises(RuntimeError):
            jobkit.file_sha256_hex(self.dir)


if __name__ == "__main__":
    unittest.main()
