"""The release tools: the pin recipe a pack's CI reads until the kit is on PyPI, and the version/changelog agreement."""

import hashlib
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from gatedtrain_pack_kit import testing

ROOT = Path(__file__).resolve().parent.parent
LOCK_TOOL = ROOT / "tools" / "make_kit_lock.py"
WHEEL_NAME = "gatedtrain_pack_kit-0.1.0-py3-none-any.whl"
URL = "https://example.invalid/releases/download/v0.1.0/" + WHEEL_NAME


class PinRecipeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-tools-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.wheel = self.dir / WHEEL_NAME
        self.wheel.write_bytes(b"wheel bytes")
        self.mod = testing.load_script(LOCK_TOOL)

    def render(self, **over) -> str:
        args = dict(wheel=self.wheel, url=URL, commit="a" * 40, built_by="CI run 1", built_on="2026-12-10")
        args.update(over)
        return self.mod.render(**args)

    def test_the_lock_is_one_pip_requirement_with_the_wheel_hash_and_a_provenance_header(self) -> None:
        text = self.render()
        digest = hashlib.sha256(b"wheel bytes").hexdigest()
        lines = [x for x in text.splitlines() if x and not x.startswith("#")]
        self.assertEqual(lines, [f"gatedtrain-pack-kit @ {URL}#sha256={digest}"])
        for field in ("version: 0.1.0", "commit: " + "a" * 40, "built by: CI run 1", "built on: 2026-12-10",
                      "sha256: " + digest, "source: " + URL):
            self.assertIn(field, text)

    def test_a_url_that_does_not_name_the_wheel_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.render(url="https://example.invalid/other-0.1.0-py3-none-any.whl")

    def test_a_provenance_field_cannot_start_another_line_of_the_pin_file(self) -> None:      # review N-4
        # pip splits a requirements file with splitlines(): CR, FF, VT, FS, GS, RS, NEL, U+2028 and U+2029 all end a line
        for ch in ("\r", "\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029", "\t", "\x00"):
            with self.subTest(repr(ch)), self.assertRaises(ValueError):
                self.render(built_by=f"ci{ch}evil @ https://example.invalid/e.whl")
        with self.assertRaises(ValueError):
            self.render(built_by="ci run \u00e9")                  # printable ASCII only
        with self.assertRaises(ValueError):
            self.render(built_by="   ")
        text = self.render(built_by="CI run 1 (job 2): main")
        self.assertEqual(len([x for x in text.splitlines() if x and not x.startswith("#")]), 1)

    def test_a_url_with_a_control_character_credentials_or_a_dot_segment_is_refused(self) -> None:   # review N-4
        for bad in (URL.replace("https://", "https://user:pw@"), URL.replace("https://", "https://user@"),
                    URL.replace("/releases/", "/\r/releases/"), URL.replace("/releases/", "/re\tleases/"),
                    URL.replace("/releases/", "/../releases/"), URL.replace("/releases/", "/./releases/"),
                    URL.replace("example.invalid", "example.invalid:80a"), URL.replace("/releases/", "/a b/"),
                    URL.replace("/releases/", "/\u2028/")):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.render(url=bad)
        self.assertIn("source: https://example.invalid:8443/a/b-1/" + WHEEL_NAME,
                      self.render(url="https://example.invalid:8443/a/b-1/" + WHEEL_NAME))

    def test_percent_encoded_dot_segments_and_separators_are_refused_like_their_plain_forms(self) -> None:   # review R-3
        for seg in ("%2e%2e", "%2E%2E", "%2e", "%2E", ".%2e", "%2e.", "%2f", "%2F", "%5c", "%5C", "%00", "%0d", "%0A", "%7f",
                    "a%2fb", "%zz", "%", "%2", "%e2%80%a8", "%c3%a9", "%ff"):
            with self.subTest(seg), self.assertRaises(ValueError):
                self.render(url=URL.replace("/releases/", f"/{seg}/releases/"))
        self.assertIn("source: " + URL.replace("/releases/", "/re%20leases/%7Ev/releases/"),
                      self.render(url=URL.replace("/releases/", "/re%20leases/%7Ev/releases/")))   # ordinary escapes stay

    def test_an_empty_path_segment_and_a_trailing_slash_are_refused(self) -> None:                      # review R-3
        for bad in (URL.replace("/releases/", "//releases/"), URL.replace("/download/", "/download//"),
                    URL + "/"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.render(url=bad)

    def test_the_port_is_a_number_from_1_to_65535(self) -> None:                                         # review R-3
        for port in ("0", "65536", "99999", "123456", "", "-1", "8o", "0443", "000001", "+80"):
            with self.subTest(port), self.assertRaises(ValueError):
                self.render(url=URL.replace("example.invalid", f"example.invalid:{port}"))
        for port in ("1", "443", "65535"):
            self.assertIn(f"example.invalid:{port}/", self.render(url=URL.replace("example.invalid", f"example.invalid:{port}")))

    def test_a_del_character_in_built_by_is_refused(self) -> None:                                       # review R-3
        with self.assertRaises(ValueError):
            self.render(built_by="ci\x7frun")

    def test_the_date_is_a_real_calendar_day_in_iso_form(self) -> None:                      # review N-4
        for bad in ("2026-13-99", "2026-02-30", "2026-1-5", "20261210", "2026-12-10\n", "٢٠٢٦-١٢-١٠"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.render(built_on=bad)
        self.assertIn("built on: 2026-02-28", self.render(built_on="2026-02-28"))

    def test_a_commit_is_exactly_forty_lower_case_hex_characters(self) -> None:
        self.assertIn("commit: " + "a" * 40, self.render(commit="a" * 40))
        for bad in ("a" * 7, "a" * 39, "a" * 41, "a" * 39 + "g"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.render(commit=bad)

    def test_a_branch_or_short_commit_is_refused(self) -> None:
        for bad in ("main", "abc123", "A" * 40):
            with self.assertRaises(ValueError):
                self.render(commit=bad)

    def test_a_dev_version_and_a_plain_http_url_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.render(url=URL.replace("https", "http"))
        dev = self.dir / "gatedtrain_pack_kit-0.1.0.dev0-py3-none-any.whl"
        dev.write_bytes(b"x")
        with self.assertRaises(ValueError):
            self.render(wheel=dev, url=URL.replace(WHEEL_NAME, dev.name))

    def test_the_command_writes_nothing_unless_asked_and_never_overwrites(self) -> None:
        cmd = [sys.executable, "-I", str(LOCK_TOOL), "--wheel", str(self.wheel), "--url", URL, "--commit", "a" * 40,
               "--built-by", "CI run 1", "--built-on", "2026-12-10"]
        out = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("gatedtrain-pack-kit @", out.stdout)
        target = self.dir / "requirements-kit.txt"
        self.assertEqual(subprocess.run(cmd + ["--out", str(target)], capture_output=True).returncode, 0)
        self.assertEqual(target.read_text(), out.stdout)
        self.assertNotEqual(subprocess.run(cmd + ["--out", str(target)], capture_output=True).returncode, 0)


class PackageCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="tmp-kit-pkg-")
        self.addCleanup(self.tmp.cleanup)
        self.mod = testing.load_script(ROOT / "tools" / "check_package.py")

    def wheel(self, members: dict) -> Path:
        import zipfile
        path = Path(self.tmp.name) / "w.whl"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
        return path

    def full(self) -> dict:
        names = ["__init__.py", "__main__.py", "contract.py", "decisions.py", "files.py", "intake.py", "jobkit.py",
                 "locks.py", "rules.py", "testing.py", "py.typed", "_fakevllm/vllm/__init__.py"]
        out = {f"gatedtrain_pack_kit/{n}": "x" for n in names}
        out.update({"gatedtrain_pack_kit-0.1.0.dist-info/licenses/LICENSE": "x",
                    "gatedtrain_pack_kit-0.1.0.dist-info/licenses/NOTICE": "x",
                    "gatedtrain_pack_kit-0.1.0.dist-info/METADATA": "x"})
        return out

    def test_a_complete_wheel_has_no_problems(self) -> None:
        self.assertEqual(self.mod.wheel_problems(self.wheel(self.full())), [])

    def test_nothing_from_the_tests_the_tools_or_the_workflows_ships_in_the_wheel(self) -> None:
        for top in ("tests", "tools", ".github"):
            members = self.full()
            members[f"{top}/x.py"] = "x"
            self.assertEqual(self.mod.wheel_problems(self.wheel(members)), [f"ships {top}/x.py"], top)

    def test_the_gate_refuses_a_work_directory_that_is_not_empty_before_it_builds_anything(self) -> None:
        work = Path(self.tmp.name) / "work"
        work.mkdir()
        (work / "keep").write_text("x")
        self.assertEqual(self.mod.main(["--workdir", str(work)]), 2)
        self.assertEqual([p.name for p in work.iterdir()], ["keep"])

    # review R-2: the gate's sdist steps and MANIFEST.in are exercised by the suite, not only by the release job

    def test_every_sdist_member_the_tests_read_is_named_in_the_manifest_or_added_by_setuptools(self) -> None:
        import fnmatch
        lines = [x.split() for x in (ROOT / "MANIFEST.in").read_text(encoding="utf-8").splitlines()
                 if x.strip() and not x.startswith("#")]
        default = {"pyproject.toml", "README.md", "LICENSE", "NOTICE"}        # setuptools adds these itself
        for member in self.mod.REQUIRED_SDIST:
            if member in default:
                continue
            listed = any((w[0] == "include" and any(fnmatch.fnmatch(member, pat) for pat in w[1:]))
                         or (w[0] == "recursive-include" and member.startswith(w[1] + "/")
                             and any(fnmatch.fnmatch(member.rsplit("/", 1)[-1], pat) for pat in w[2:]))
                         for w in lines)
            self.assertTrue(listed, f"MANIFEST.in does not list {member}")

    def test_a_real_sdist_of_this_tree_has_every_required_member(self) -> None:
        import importlib.util
        import shutil
        if importlib.util.find_spec("setuptools") is None:
            self.skipTest("setuptools is not importable here; the release gate builds the sdist")
        tree = Path(self.tmp.name) / "tree"
        shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "dist", "build",
                                                                  "*.egg-info", "tmp-*"))
        subprocess.run([sys.executable, "-c", "import setuptools.build_meta as b; b.build_sdist('dist')"],
                       cwd=tree, check=True, capture_output=True)
        (sdist,) = (tree / "dist").glob("*.tar.gz")
        self.assertEqual(self.mod.sdist_problems(sdist), [])

    def sdist_with_tests(self, test_body: str, extra: dict | None = None) -> Path:
        members = {n: b"\n" for n in self.mod.REQUIRED_SDIST}          # empty text: a valid module where one is discovered
        members["src/gatedtrain_pack_kit/__init__.py"] = b""
        members["tests/test_probe.py"] = test_body.encode()
        members.update(extra or {})
        return self.sdist(members)

    PASSING = ("import unittest\nimport gatedtrain_pack_kit\nclass T(unittest.TestCase):\n"          # the sdist's own sources
               "    def test_ok(self):\n        self.assertTrue(gatedtrain_pack_kit.__file__.startswith(__import__('os').getcwd()))\n")
    FAILING = "import unittest\nclass T(unittest.TestCase):\n    def test_bad(self):\n        self.fail('x')\n"

    def test_check_sdist_runs_the_sdists_own_tests_from_its_unpacked_tree(self) -> None:
        work = Path(self.tmp.name) / "w1"
        work.mkdir()
        self.assertEqual(self.mod.check_sdist(self.sdist_with_tests(self.PASSING), work), 0)
        work2 = Path(self.tmp.name) / "w2"
        work2.mkdir()
        with self.assertRaises(subprocess.CalledProcessError):          # a failing test of the sdist stops the gate
            self.mod.check_sdist(self.sdist_with_tests(self.FAILING), work2)

    def test_check_sdist_reports_a_missing_member_and_runs_nothing(self) -> None:
        members = {n: b"x" for n in self.mod.REQUIRED_SDIST if n != "CHANGELOG.md"}
        members["tests/test_probe.py"] = self.FAILING.encode()          # would raise if it were run
        work = Path(self.tmp.name) / "w3"
        work.mkdir()
        self.assertEqual(self.mod.check_sdist(self.sdist(members), work), 1)
        self.assertEqual(list(work.iterdir()), [])

    def test_check_sdist_refuses_a_member_that_would_leave_the_unpack_directory(self) -> None:
        import io
        import tarfile
        path = Path(self.tmp.name) / "evil.tar.gz"
        with tarfile.open(path, "w:gz") as t:
            for n in self.mod.REQUIRED_SDIST:
                info = tarfile.TarInfo("gatedtrain_pack_kit-0.1.0/" + n)
                info.size = 1
                t.addfile(info, io.BytesIO(b"x"))
            info = tarfile.TarInfo("gatedtrain_pack_kit-0.1.0/../../escaped")
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
        work = Path(self.tmp.name) / "w4" / "inner"
        work.mkdir(parents=True)
        self.assertEqual(self.mod.check_sdist(path, work), 1)
        self.assertFalse((work.parent / "escaped").exists())
        self.assertFalse((work / "escaped").exists())

    def gate(self, sdist_rc: int, *extra: str):
        """`main` with the build, the venv and every subprocess replaced; returns (exit code, commands run, check_sdist calls)."""
        from unittest import mock
        work = Path(self.tmp.name) / f"gate{sdist_rc}{len(extra)}"
        calls, sdist_calls = [], []

        def fake_run(cmd, **kw):
            calls.append(list(cmd))
            if "build" in cmd:
                dist = work / "src" / "dist"
                out = Path(cmd[cmd.index("--outdir") + 1])
                out.mkdir(parents=True)
                with open(out / "gatedtrain_pack_kit-0.1.0.tar.gz", "wb") as f:
                    f.write(b"sdist")
                self.wheel(self.full()).rename(out / "gatedtrain_pack_kit-0.1.0-py3-none-any.whl")
            return None

        def fake_check_sdist(sdist, workdir):
            sdist_calls.append((sdist.name, workdir))
            return sdist_rc
        done = type("Done", (), {"stdout": "0.1.0\n"})
        with mock.patch.object(self.mod, "_run", fake_run), \
                mock.patch.object(self.mod, "check_sdist", fake_check_sdist), \
                mock.patch.object(self.mod.shutil, "copytree", lambda s, d, **k: Path(d).mkdir(parents=True)), \
                mock.patch.object(self.mod.subprocess, "run", lambda *a, **k: done):
            rc = self.mod.main(["--workdir", str(work), "--no-deps", "--skip-twine", *extra])
        return rc, calls, sdist_calls

    def test_main_runs_the_sdist_check_before_it_installs_anything(self) -> None:
        rc, calls, sdist_calls = self.gate(0)
        self.assertEqual(rc, 0)
        self.assertEqual([name for name, _ in sdist_calls], ["gatedtrain_pack_kit-0.1.0.tar.gz"])
        self.assertTrue(any("venv" in c for c in calls))

    def test_main_stops_when_the_sdist_check_fails(self) -> None:
        rc, calls, sdist_calls = self.gate(1)
        self.assertEqual(rc, 1)
        self.assertEqual(len(sdist_calls), 1)
        self.assertFalse(any("venv" in c for c in calls), calls)

    # decision 3 (one build): the files the gate checked are the files it hands to the workflow, byte for byte

    def test_outdir_receives_exactly_the_wheel_and_the_sdist_the_gate_checked(self) -> None:
        import contextlib
        import io
        out = Path(self.tmp.name) / "released"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, _, _ = self.gate(0, "--outdir", str(out))
        self.assertEqual(rc, 0)
        built = Path(self.tmp.name) / "gate02" / "dist"
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["gatedtrain_pack_kit-0.1.0-py3-none-any.whl", "gatedtrain_pack_kit-0.1.0.tar.gz"])
        import hashlib
        for p in out.iterdir():
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(digest, hashlib.sha256((built / p.name).read_bytes()).hexdigest())
            self.assertIn(f"{digest}  {p.name}", buf.getvalue())          # the gate prints the hashes it hands over

    def test_outdir_stays_empty_when_a_check_fails(self) -> None:
        out = Path(self.tmp.name) / "released-bad"
        rc, _, _ = self.gate(1, "--outdir", str(out))
        self.assertEqual(rc, 1)
        self.assertEqual(list(out.iterdir()) if out.exists() else [], [])

    def test_outdir_must_be_new_or_empty_and_is_checked_before_anything_is_built(self) -> None:
        from unittest import mock
        out = Path(self.tmp.name) / "taken"
        out.mkdir()
        (out / "keep").write_text("x")
        with mock.patch.object(self.mod, "_run", side_effect=AssertionError("built")):
            self.assertEqual(self.mod.main(["--outdir", str(out), "--skip-twine"]), 2)
        self.assertEqual([p.name for p in out.iterdir()], ["keep"])

    def test_each_missing_member_is_named(self) -> None:
        for name in list(self.full()):
            members = self.full()
            del members[name]
            got = self.mod.wheel_problems(self.wheel(members))
            self.assertEqual(len(got), 1, name)

    def sdist(self, members: dict) -> Path:
        import io
        import tarfile
        path = Path(self.tmp.name) / "s.tar.gz"
        with tarfile.open(path, "w:gz") as t:
            for name, data in members.items():
                info = tarfile.TarInfo("gatedtrain_pack_kit-0.1.0/" + name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        return path

    def test_the_sdist_must_carry_what_its_own_tests_read(self) -> None:                     # review N-3
        full = {n: b"x" for n in self.mod.REQUIRED_SDIST}
        self.assertEqual(self.mod.sdist_problems(self.sdist(full)), [])
        for name in self.mod.REQUIRED_SDIST:
            members = dict(full)
            del members[name]
            self.assertEqual(self.mod.sdist_problems(self.sdist(members)), [f"missing {name}"], name)

    def test_the_sdist_requirements_include_the_changelog_the_tools_and_the_tests_that_read_them(self) -> None:
        for name in ("CHANGELOG.md", "tools/check_package.py", "tools/make_kit_lock.py", "tests/test_tools.py",
                     "README.md", "LICENSE", "NOTICE", "pyproject.toml", ".github/workflows/test.yml",
                     ".github/workflows/release.yml", "docs/RELEASE.md", "docs/FRAMEWORK-REQUEST.md"):   # the doc tests read them
            self.assertIn(name, self.mod.REQUIRED_SDIST)

    def test_tests_and_tools_must_not_ship_in_the_wheel(self) -> None:
        members = self.full()
        members["tests/test_files.py"] = "x"
        self.assertEqual(len(self.mod.wheel_problems(self.wheel(members))), 1)


class WorkflowTest(unittest.TestCase):
    def versions(self, name: str, pattern: str) -> set:
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        return set(re.findall(pattern, text))

    def test_the_release_job_tests_every_framework_version_the_ci_matrix_lists(self) -> None:    # review N-7c
        matrix = re.search(r'gatedtrain:\s*\[([^\]]*)\]', (ROOT / ".github" / "workflows" / "test.yml").read_text())
        listed = set(re.findall(r'"([0-9.]+)"', matrix.group(1)))
        self.assertGreaterEqual(len(listed), 2)
        self.assertEqual(self.versions("release.yml", r"gatedtrain==([0-9.]+)"), listed)

    def test_the_lowest_tested_framework_version_is_the_dependency_floor(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())
        dep = [d for d in project["project"]["dependencies"] if d.startswith("gatedtrain")][0]
        floor = re.match(r"gatedtrain>=([0-9.]+),", dep).group(1)
        tested = self.versions("release.yml", r"gatedtrain==([0-9.]+)")
        self.assertEqual(min(tested, key=lambda v: tuple(map(int, v.split(".")))), floor)

    def test_the_ci_package_job_has_the_framework_the_gates_sdist_tests_import(self) -> None:      # found by the first CI run
        text = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        job = text.split("  package:")[1]
        matrix = re.search(r'gatedtrain:\s*\[([^\]]*)\]', text).group(1)
        listed = re.findall(r'"([0-9.]+)"', matrix)
        installed = re.findall(r"gatedtrain==([0-9.]+)", job)
        self.assertEqual(len(installed), 1, job)             # the gate runs the sdist's tests, which import gatedtrain
        self.assertIn(installed[0], listed)

    def test_every_action_is_pinned_to_a_full_commit(self) -> None:
        for name in ("test.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            uses = re.findall(r"uses:\s*(\S+)", text)
            self.assertTrue(uses, name)
            for ref in uses:
                self.assertRegex(ref, r"@[0-9a-f]{40}$", f"{name}: {ref}")


    def release_steps(self) -> list:
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        return text, re.findall(r"(?m)^\s*- run: (.*)$", text)

    def test_the_release_workflow_builds_once_through_the_gate_and_uploads_its_outdir(self) -> None:    # decision 3
        text, runs = self.release_steps()
        gate = [r for r in runs if "tools/check_package.py" in r]
        self.assertEqual(len(gate), 1, runs)
        outdir = re.search(r"--outdir\s+(\S+)", gate[0]).group(1)
        self.assertEqual(re.findall(r"(?m)^\s*path:\s*(\S+)\s*$", text.split("upload-artifact")[1].split("publish:")[0]),
                         [outdir + "/"])
        self.assertIn("if-no-files-found: error", text)

    def test_the_release_workflow_has_no_second_build_step(self) -> None:                              # decision 3
        text, runs = self.release_steps()
        for run in runs:
            self.assertNotRegex(run, r"-m\s+build\b", run)
            self.assertNotRegex(run, r"\bpython\s+-m\s+(?:setuptools|pip\s+wheel)\b", run)
            self.assertNotRegex(run, r"\bsetup\.py\b", run)
        self.assertNotRegex(text, r"(?m)^\s*run:.*-m\s+build\b")        # also the multi-line `run: |` form
        self.assertNotRegex(text, r"(?m)^\s+python -m build\b")

    def test_the_publish_job_uploads_only_what_the_build_job_uploaded(self) -> None:                   # decision 3
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        publish = text.split("  publish:")[1]
        self.assertEqual(re.findall(r"name:\s*dist\b", publish), ["name: dist"])
        self.assertNotIn("actions/checkout", publish)                  # nothing is rebuilt from a checkout in the publish job


class VersionTest(unittest.TestCase):
    def test_the_version_is_in_one_place_and_the_changelog_names_it(self) -> None:
        import gatedtrain_pack_kit
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())
        self.assertIn("version", project["project"]["dynamic"])
        self.assertNotIn("version", project["project"])
        self.assertEqual(project["tool"]["setuptools"]["dynamic"]["version"], {"attr": "gatedtrain_pack_kit.__version__"})
        self.assertRegex(gatedtrain_pack_kit.__version__, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        self.assertRegex((ROOT / "CHANGELOG.md").read_text(),
                         rf"(?m)^## {re.escape(gatedtrain_pack_kit.__version__)}( |$)")

    def test_the_framework_dependency_is_one_minor_series_and_the_installed_framework_is_in_it(self) -> None:
        import gatedtrain
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())
        deps = [d for d in project["project"]["dependencies"] if d.startswith("gatedtrain")]
        self.assertEqual(len(deps), 1)
        m = re.fullmatch(r"gatedtrain>=(\d+)\.(\d+)\.(\d+),<(\d+)\.(\d+)", deps[0])    # the kit uses framework internals
        self.assertIsNotNone(m, deps[0])
        lo = tuple(map(int, m.groups()[:3]))
        self.assertEqual(tuple(map(int, m.groups()[3:])), (lo[0], lo[1] + 1))     # the upper bound is the next minor
        have = tuple(int(x) for x in re.match(r"(\d+)\.(\d+)\.(\d+)", gatedtrain.__version__).groups())
        self.assertTrue(lo <= have < (lo[0], lo[1] + 1, 0), (have, lo))

    def test_the_build_backend_supports_spdx_licence_expressions(self) -> None:          # setuptools < 77 fails the build
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())
        floor = [r for r in project["build-system"]["requires"] if r.startswith("setuptools")][0]
        self.assertGreaterEqual(int(re.search(r">=\s*(\d+)", floor).group(1)), 77)
        self.assertEqual(project["project"]["license"], "Apache-2.0")


if __name__ == "__main__":
    unittest.main()
