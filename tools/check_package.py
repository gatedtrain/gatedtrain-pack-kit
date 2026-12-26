"""Build the kit, check the artefacts and install the wheel into a fresh virtual environment (the release gate).

Steps: build sdist and wheel into a new directory, `twine check` them, inspect the wheel's and the sdist's members, run the
sdist's own tests from its unpacked tree (the running interpreter needs `gatedtrain`), create a venv,
install the wheel, import it with `-I`, run the console script, and compare the installed version with the
package's own. Nothing is published and nothing outside `--workdir` and `--outdir` is touched (a new temporary directory by default,
removed unless `--keep`). With `--outdir` the checked wheel and sdist are copied there, byte for byte, after every check passed,
and their SHA-256 are printed: that directory is what the release workflow uploads (one build, never a second). Requires the `build` and `twine` packages in the running interpreter and network access
for the build isolation and the install; the offline switches below are named workarounds for a host without a
network (the release workflow never uses them):
`--no-isolation` (build with the interpreter's own setuptools), `--no-deps` (do not install gatedtrain; the steps that import
it, the console script and the module imports, are then skipped), `--skip-twine`.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = "gatedtrain_pack_kit"
REQUIRED = tuple(f"{PKG}/{n}" for n in ("__init__.py", "__main__.py", "contract.py", "decisions.py", "files.py",
                                        "intake.py", "jobkit.py", "locks.py", "rules.py", "testing.py", "py.typed",
                                        "_fakevllm/vllm/__init__.py"))
# What the sdist must carry so that a packager can run its tests (review N-3): the tests read the changelog and the tools.
REQUIRED_SDIST = ("pyproject.toml", "README.md", "LICENSE", "NOTICE", "CHANGELOG.md", "tools/check_package.py",
                  "tools/make_kit_lock.py", "tests/test_tools.py", ".github/workflows/test.yml",
                  ".github/workflows/release.yml", "docs/RELEASE.md", "docs/FRAMEWORK-REQUEST.md")
LICENCE_SUFFIXES = ("/licenses/LICENSE", "/licenses/NOTICE", ".dist-info/METADATA")


def wheel_problems(wheel: Path) -> list[str]:
    """What the wheel lacks or wrongly ships, one line each (empty: fine)."""
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
    problems = [f"missing {m}" for m in REQUIRED if m not in names]
    problems += [f"missing a {s.rsplit('/', 1)[1]} file" for s in LICENCE_SUFFIXES
                 if not any(n.endswith(s) for n in names)]
    problems += [f"ships {n}" for n in sorted(names) if n.split("/")[0] in ("tests", "tools", ".github")]
    return problems


def sdist_problems(sdist: Path) -> list[str]:
    """What the sdist lacks, one line each (empty: fine). Members sit under one top directory `<name>-<version>/`."""
    with tarfile.open(sdist) as t:
        names = {n.split("/", 1)[1] for n in t.getnames() if "/" in n}
    return [f"missing {m}" for m in REQUIRED_SDIST if m not in names]


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def check_sdist(sdist: Path, work: Path) -> int:
    """0 when the sdist has every required member, unpacks inside `work / "sdist"` and passes its own tests there, run
    against its own sources (what a downstream packager does); 1 (nothing run) for a missing member or a member that
    would leave the directory. A failing test raises `CalledProcessError`, like every other step of the gate."""
    problems = sdist_problems(sdist)
    if problems:
        print("sdist problems:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    unpacked = work / "sdist"
    try:
        with tarfile.open(sdist) as t:
            t.extractall(unpacked, filter="data")
    except tarfile.TarError as exc:
        print(f"sdist problems:\n  cannot be unpacked safely: {type(exc).__name__}", file=sys.stderr)
        return 1
    root = next(unpacked.iterdir())
    _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "tests"], cwd=root,
         env={**os.environ, "PYTHONPATH": str(root / "src")})
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workdir", type=Path, help="a new, empty directory (default: a temporary one)")
    ap.add_argument("--outdir", type=Path, help="a new, empty directory that receives the wheel and the sdist the gate checked "
                    "(byte for byte, only when every check passed); the release workflow uploads exactly this directory")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--no-isolation", action="store_true")
    ap.add_argument("--no-deps", action="store_true")
    ap.add_argument("--skip-twine", action="store_true")
    args = ap.parse_args(argv)
    if args.outdir and args.outdir.exists() and any(args.outdir.iterdir()):
        print("refused: --outdir must be new or empty", file=sys.stderr)
        return 2
    work = args.workdir or Path(tempfile.mkdtemp(prefix="kit-package-"))
    if args.workdir:
        if work.exists() and any(work.iterdir()):
            print("refused: --workdir must be new or empty", file=sys.stderr)
            return 2
        work.mkdir(parents=True, exist_ok=True)
    try:
        dist = work / "dist"
        src = work / "src"
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "dist", "build",
                                                                 "*.egg-info", "tmp-*"))
        _run([sys.executable, "-m", "build", "--outdir", str(dist)] + (["--no-isolation"] if args.no_isolation else []),
             cwd=src)
        wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            print(f"refused: expected one wheel and one sdist, found {len(wheels)} and {len(sdists)}", file=sys.stderr)
            return 1
        if not args.skip_twine:
            _run([sys.executable, "-m", "twine", "check", "--strict", str(wheels[0]), str(sdists[0])])
        problems = wheel_problems(wheels[0])
        if problems:
            print("wheel problems:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
        status = check_sdist(sdists[0], work)
        if status:
            return status
        venv = work / "venv"
        _run([sys.executable, "-m", "venv", str(venv)])
        py = venv / "bin" / "python"
        _run([str(py), "-m", "pip", "install", "--quiet"] + (["--no-deps"] if args.no_deps else []) + [str(wheels[0])])
        version = subprocess.run([str(py), "-I", "-c", f"import {PKG}; print({PKG}.__version__)"], check=True,
                                 capture_output=True, text=True, cwd=work).stdout.strip()
        want = subprocess.run([sys.executable, "-I", "-c", "import re,sys; print(re.search(r'__version__ = \"([^\"]+)\"', "
                               f"open(sys.argv[1]).read()).group(1))", str(src / "src" / PKG / "__init__.py")], check=True,
                              capture_output=True, text=True).stdout.strip()
        if version != want or f"-{want}-" not in wheels[0].name:
            print(f"refused: installed {version!r}, source {want!r}, wheel {wheels[0].name}", file=sys.stderr)
            return 1
        if not args.no_deps:                 # the console script imports the framework (the entry-point group names)
            _run([str(py), "-I", "-m", PKG, "new", "text", "demo"], cwd=work, stdout=subprocess.DEVNULL)
            _run([str(py), "-I", "-c", f"import {PKG}.files, {PKG}.intake, {PKG}.locks, {PKG}.jobkit, {PKG}.testing as t; "
                  "assert (t.fakevllm_path() / 'vllm' / '__init__.py').is_file()"], cwd=work)
        if args.outdir:                       # one build: hand over the checked files themselves
            args.outdir.mkdir(parents=True, exist_ok=True)
            for built in (wheels[0], sdists[0]):
                shutil.copyfile(built, args.outdir / built.name)
                print(f"{hashlib.sha256(built.read_bytes()).hexdigest()}  {built.name}")
        print(f"ok: {wheels[0].name} and {sdists[0].name} build, pass the checks and install into a fresh venv")
        return 0
    finally:
        if not args.keep and not args.workdir:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
