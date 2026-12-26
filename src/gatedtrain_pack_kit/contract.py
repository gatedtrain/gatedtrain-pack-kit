"""The pack contract (coverage plan section 2) as data, checked by `check_pack` and printed by `new`.

**Provisional** (`PROVISIONAL`; owner decision 2026-12-10, review M-9): the file list follows the text-task pack only
(a text derivative passes it; the drone pack, an environment pack, does not), so it is not yet "the" contract and may
change in any release. It checks that files exist and are not blank, and that entry-point names exist; it does not
import them or judge content.

Every scenario pack carries: a scenario entry point and pipeline file, the six stages, decision schemas as
enumerations, a base list lock with provenance, runtime and eval-tree locks, a data checker, tests with a CPU end to
end through the framework's fake keeper, a README with known limits and licences, and a CI job. The check is structural
(a file or entry point is there); it does not judge content.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from gatedtrain.ainative.keeper.envcheck import SCENARIO_ENTRY_POINT_GROUP
from gatedtrain.ainative.stage import STAGE_ENTRY_POINT_GROUP
from gatedtrain.ext.registry import PLUGIN_GROUP

from . import files

PROVISIONAL = True
MAX_READ_BYTES = 1024 * 1024                      # a pack's project file and the blank check read at most this much of a checkout file
PKG = "<pkg>/"                                    # a path relative to the pack's import package
MODALITIES = ("text", "vlm", "audio", "t2i", "env")
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
STAGES = ("profile_data", "choose_task_and_base", "build_train_set", "write_recipe", "smoke", "train")
ENTRY_GROUPS = (SCENARIO_ENTRY_POINT_GROUP, STAGE_ENTRY_POINT_GROUP, PLUGIN_GROUP)   # the framework's own names, not copies

# path -> what it is (the order is the order `new` prints)
FILES = {
    "README.md": "what the pack does, known limits, licence table",
    "LICENSE": "Apache-2.0",
    "NOTICE": "copyright notice",
    "THIRD_PARTY_NOTICES.md": "licences of what the pack copies or pins",
    "CHANGELOG.md": "release notes, known limits",
    ".github/workflows/test.yml": "CI: the pack's CPU tests, checks green before any tag",
    PKG + "scenario.py": "scenario entry point: batch generator, pipeline file",
    PKG + "pipeline.yaml": "the stage order the framework runs",
    PKG + "stages.py": "the six stages",
    PKG + "decisions.py": "enumerated decision schemas bound to the pack's rule ids (kit: decisions, locks)",
    PKG + "bases.lock.json": "base models, pinned with provenance (owner-side edits only)",
    PKG + "adapter.py": "the training adapter row",
    PKG + "job.py": "the training job (kit: jobkit)",
    PKG + "data.py": "intake checker, row indexes only (kit: intake)",
    PKG + "runtime/uv.lock": "trainer venv lock",
    PKG + "runtime/pyproject.toml": "trainer venv project",
    PKG + "eval/uv.lock": "eval tree lock",
    PKG + "eval/pyproject.toml": "eval tree project",
    PKG + "eval-requirements.txt": "hash-pinned eval requirements",
    "tests/test_e2e_fake.py": "CPU end to end through the fake keeper",
    "tests/test_single_source.py": "container-script copies equal the pack's values",
}
REQUIRED_FILES = tuple(FILES)


def _blank(path: Path) -> bool:
    """No content but white space, judged on the first `MAX_READ_BYTES` bytes of a regular file (a link is followed, a
    device or FIFO is blank, nothing is read whole): a foreign checkout is not trusted to be small."""
    try:
        head, more = files.read_prefix(path, MAX_READ_BYTES, follow=True)
    except (OSError, files.FileProblem):
        return True
    return not more and not head.strip()


def check_pack(root: Path | str) -> list[str]:
    """What the pack at `root` lacks, one line each (an empty list: structurally complete). Provisional (see the module)."""
    root = Path(root)
    try:
        text = files.read_bounded(root / "pyproject.toml", MAX_READ_BYTES, follow=True).decode("utf-8")
        project = tomllib.loads(text)["project"]
    except (OSError, files.FileProblem, ValueError, KeyError):
        return ["pyproject.toml: missing or not a project file"]
    pkgs = sorted(p.name for p in (root / "src").glob("gatedtrain_pack_*") if p.is_dir()) if (root / "src").is_dir() else []
    pkg = (root / "src" / pkgs[0]) if pkgs else root / "src" / "gatedtrain_pack_?"
    findings = []
    for rel in REQUIRED_FILES:
        path = pkg / rel[len(PKG):] if rel.startswith(PKG) else root / rel
        shown = rel.removeprefix(PKG) if rel.startswith(PKG) else rel
        if not path.is_file():
            findings.append(f"{shown}: missing")
        elif _blank(path):
            findings.append(f"{shown}: empty")
    groups = project.get("entry-points", {})
    for group in ENTRY_GROUPS:
        if not groups.get(group):
            findings.append(f"entry point group {group}: none")
    names = set(groups.get(STAGE_ENTRY_POINT_GROUP, {}))
    for stage in STAGES:
        if not any(n.endswith("_" + stage) for n in names):
            findings.append(f"stage {stage}: no entry point ends in _{stage}")
    return findings


def skeleton(modality: str, name: str) -> dict:
    """What `new` prints: the pack name, the files of the contract with their purpose, the entry point groups."""
    if modality not in MODALITIES:
        raise ValueError(f"modality {modality!r} is not one of {', '.join(MODALITIES)}")
    if not NAME.fullmatch(name):
        raise ValueError(f"name {name!r} is not lower-case words joined by hyphens")
    module = "gatedtrain_pack_" + name.replace("-", "_")
    return {"pack": f"gatedtrain-pack-{name}", "modality": modality, "package": module, "provisional": PROVISIONAL,
            "files": {(f"src/{module}/" + rel[len(PKG):] if rel.startswith(PKG) else rel): why
                      for rel, why in FILES.items()},
            "entry_point_groups": list(ENTRY_GROUPS), "stages": [f"<prefix>_{s}" for s in STAGES]}
