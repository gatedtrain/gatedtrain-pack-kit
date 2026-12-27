# gatedtrain-pack-kit

Shared building blocks for gatedtrain scenario packs, extracted from `gatedtrain-pack-text-task`. **Version 0.1.0 is
the first release**; the API below is marked stable or provisional.

The kit holds **no trust logic**: the sealed set, the alpha ledger and the gate decisions stay in `gatedtrain`. It owns
no rule id: every refusal takes the calling pack's id (`TASK-3`, ...), and the framework's prefixes (`AN`, `IMG`, `SYN`,
`MM`) are reserved. It contains no machine facts.

| Module | What | Status |
|---|---|---|
| `decisions` | enumerated decision schemas: `Field`, `validate`, `describe` | stable |
| `rules` | refusals under a pack's rule id | stable |
| `locks` | the owner-curated base lock loader (pin with provenance) for a hub-hosted text model | stable for that shape |
| `files` | pinned, atomic file copy and write; bounded, no-follow reads | stable |
| `intake` | intake checker (row indexes only), rows that fit the byte cap, `rows_needed()` from the framework | `check` result keys provisional |
| `jobkit` | CUDA arch list, pinned image, read-only entry count, `uv.lock` pins, the owner's memory bound | stable |
| `contract` | the pack contract as data; `python -m gatedtrain_pack_kit check <dir>` and `new <modality> <name>` | **provisional** |
| `testing` | `load_script`, `scan_report` / `scan_machine_facts` (raises `ScanIncomplete` for a file it could not judge), the fake `vllm` (`fakevllm_path()`) | stable |

## Install

    python -m pip install "gatedtrain-pack-kit>=0.1,<0.2"

The release workflow publishes the kit to PyPI (trusted publishing, `.github/workflows/release.yml`; `docs/RELEASE.md`). A pack's own
`pyproject.toml` keeps the plain dependency `gatedtrain-pack-kit>=0.1,<0.2`.

A pack whose CI installed the kit from **one pin file** before the PyPI release, with the wheel's hash and a provenance header,
`requirements-kit.txt`, written by the owner, may keep it until the pack drops it:

    python tools/make_kit_lock.py --wheel dist/gatedtrain_pack_kit-<v>-py3-none-any.whl \
        --url <https URL of that wheel> --commit <40-hex commit> --built-by "<who or which CI run>" \
        --out requirements-kit.txt

and a pack's workflow runs `python -m pip install -r requirements-kit.txt` before `python -m pip install -e .`. pip checks
the `#sha256=` fragment of a direct URL, so a moved tag or a replaced asset fails. The pin satisfies the pack's dependency. The tool refuses a branch, a short commit, a
dev version, a URL that does not name the wheel or carries credentials, a query, a fragment, an empty segment, a bad port, or a dot
segment or separator (also percent-encoded, as `%2e%2e` or `%2f`), a `built-by` or
URL with a control or line-separator character, and a date that is not a calendar day; it never overwrites a file. A pack that installs from PyPI needs neither the pin file nor the extra step.

Do not copy kit code into a pack, and do not put the kit on `PYTHONPATH` in CI: an installed pack would not have it.

## Error contract (per module)

- `files`: `FileProblem` subclasses (`NotRegular`, `PinMismatch`, `ChangedDuringCopy`, `TooLarge`, `IOProblem`); a pack maps
  `FileProblem` (or the subclasses it needs) to its own rule. `sha256_path` is the exception: `None` for a non-file, `OSError`
  for a link when `follow=False`.
- `rules`, `locks`, `decisions.validate`, `jobkit.bounded_memory_limit`: `gatedtrain.errors.Refused` under the caller's rule;
  a malformed rule id or schema is a `ValueError` (a programming error).
- `jobkit.require_pinned_image`: `ValueError`; `jobkit.locked_version`, `file_sha256_hex`: `RuntimeError`.
- `intake.check` never raises for bad data: it returns `problem` and row indexes.
- `testing.scan_machine_facts`: `testing.ScanIncomplete` (a `ValueError`) when it could not judge a file; `scan_report` does not raise.

## Security notes

- `copy_file` needs the pin (`copy_file_unpinned` is the explicit call without one) and reads the source once.
  `replace_file` assumes no hostile process writes into the destination directory (see Known limits).
- A link is followed for a *source* (a model snapshot is a directory of links) and never for a destination. `read_bounded`,
  `read_prefix` and `intake.check` refuse a link unless the caller says `follow=True`, which `locks`, `jobkit.file_sha256_hex`
  and `contract.check_pack` do (a lock or a project file may be a link).
- `intake.check` reads at most `min(cap, MAX_DATA_BYTES) + 1` bytes (the extra byte tells that the file goes on, and only the
  first `min(cap, MAX_DATA_BYTES)` bytes are used) and reports row indexes only, never content. Its `duplicates` is a
  pre-check, not the framework's verdict: it counts rows with an equal `input_key` field whatever their label, while the
  framework's `split_data` also refuses an input that has two labels and an input that is not text or an object.

## Tests and release gate

From the repository root, with `gatedtrain` importable:

    python -m unittest discover -s tests -t tests

`KIT_ORACLE_PACK=<pack checkout>` additionally checks that pack against the (provisional) contract.
`python tools/check_package.py` builds the sdist and wheel, runs `twine check --strict`, inspects both, runs the sdist's own
tests from its unpacked tree, and installs the wheel into a fresh virtual environment (needs the `build` and `twine` packages and a network; see its docstring for the offline
switches). The release workflow runs the tests (for every framework version the CI matrix lists) and the gate, and then publishes
the wheel and sdist the gate built and checked (one build, copied by the gate to the upload directory);
what it needs from the owner, and what it does, is in `docs/RELEASE.md`.

## Known limits

- **Provisional** pieces may change in any 0.x release (see the table).
- `locks.Base` describes a hub-hosted text model (`hub_repo`, `commit`, `architecture`). **The drone (environment) pack stays
  separate**: its base policy has other fields and it keeps its own lock, intake and bounded reads. A pack with another kind of
  base needs a generalised `Base` first.
- `contract` follows the text-task pack only; it checks that files exist and are not blank (judged on their first 1 MiB) and that
  entry-point names exist; it does not import them.
- `replace_file`: the identity checks narrow a rename race to the instant before `rename`; they cannot close it.
- Python 3.12 tested locally; CI lists 3.12 and 3.13 and `gatedtrain` 0.8.0 and 0.8.1. The kit requires
  `gatedtrain>=0.8.0,<0.9` and imports these framework modules: `errors`, `gates`, `ainative.limits`,
  `ainative.sealed_eval`, `ainative.alpha_investing`, `ainative.keeper.envcheck`, `ainative.stage` and `ext.registry`
  (the last three only for the entry-point group names); two of its tests also read the framework's private
  `ainative.machine._key` and its source text. A framework release that moves one of these breaks the kit. The kit asks the
  framework for named constants that would remove the private reads: `docs/FRAMEWORK-REQUEST.md`.
- Release trigger policy: a tag ruleset on `v*`, required reviewers on the `pypi` environment, and `workflow_dispatch` kept for
  re-running an existing tag. These are repository-host and PyPI settings that the repository cannot show or enforce
  (`docs/RELEASE.md`).
- This is the first release: there is no earlier version to upgrade from.
