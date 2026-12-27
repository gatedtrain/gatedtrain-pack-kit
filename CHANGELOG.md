# Changelog

## 0.1.0 (first release)

First release, extracted from gatedtrain-pack-text-task and hardened by two independent reviews and the fixes they led to.
Behaviour changes from the prototype:

- `files`: `read_prefix` and `read_bounded` (no-follow, never wait for a FIFO, never hold more than the limit);
  `replace_file` uses a random temporary name, descriptor-based chmod, same-inode checks around the rename and syncs the
  directory; `copy_file` reads the source once and **requires** the pin (`copy_file_unpinned` is the explicit call
  without one); one base class `FileProblem` (`NotRegular`, `PinMismatch`, `ChangedDuringCopy`, `TooLarge`, `IOProblem`);
  `max_bytes`.
- `intake`: `check` never reads a file over the cap whole and is safe on links, directories and FIFOs; deeply nested rows
  and a raising row checker are bad rows; the cap is lowered to the framework's `MAX_DATA_BYTES`; `input_key`;
  **`rows_needed()`** now takes no arguments and is derived from the framework (the prototype's two-argument arithmetic was
  a campaign number, twice a project's need, and is removed); a too-large report gives a lower bound `rows` and
  `rows_exact: False`.
- `locks`: base ids are safe path parts; duplicate JSON keys, `NaN` and `schema_version: true` are refused; file names are
  plain; the lock is size-bounded; **`source_files` is required** (no text-model default).
- `jobkit`: `require_pinned_image` matches a whole reference; `bounded_memory_limit` refuses a bad owner bound;
  `file_sha256_hex` is bounded and raises `RuntimeError` for a non-file.
- `rules`: the framework's prefixes (`AN`, `IMG`, `SYN`, `MM`) are reserved, except `MM-38` (the smoke verdict rule: the
  framework's reference pack and the text, VQA and drone packs, which were reviewed, raise it); a test ties that exception to
  the installed framework: the framework must still raise `MM-38` as a rule id and must not quote `MM-39`. `contract` takes the entry-point
  group names from the framework's constants. `decisions`: a schema may not name `rerun`.
- `contract` is **provisional**; blank files do not satisfy it; `new` and `check` say so. `testing.scan_machine_facts`
  reports every match on a line and ignores `name@0.1`. `--help` exits 0.
- Packaging: setuptools floor 77 (the SPDX licence needs it), one version source, `py.typed`, release workflow with
  trusted publishing, pin recipe `tools/make_kit_lock.py` (every field a closed grammar: no line separator in
  `--built-by` or the URL, no credentials in the URL, a real calendar date); the sdist carries the changelog, the tools and
  the tests, and the release gate runs the sdist's own tests.

### Second independent review: resolution

| Finding | State |
|---|---|
| N-1 untested guards (FIFO in `sha256_path` and `copy_file_unpinned`, negative read limit, short lock hash, unpinned copy of a directory, 40-character commit of the pin tool, the `<0.9` bound, the gate's refusals, link and cleanup cases) | fixed: a test for each guard named in the finding (the third review found a few more untested branches; see below) |
| N-2 `MM-39` exempt from the reserved prefixes | fixed: only `MM-38` may be raised by a pack; a test ties the set to the installed framework |
| N-3 sdist failed its own tests and lacked the changelog | fixed: `MANIFEST.in`; the release gate checks the sdist's members and runs its tests |
| N-4 pin tool wrote untrusted text into the pin file | fixed: closed grammars for `--built-by`, the URL and the date |
| N-5 unbounded reads of a foreign checkout | fixed: `contract.check_pack` and `scan_machine_facts` use bounded reads |
| N-6 race reported as a pin mismatch; wrong docstring | fixed: a swapped temporary file is `ChangedDuringCopy`; the docstring states that a failed post-rename check removes the destination |
| N-7 release workflow | fixed: the release job tests every framework version of the CI matrix, and builds once through the gate and uploads exactly the files it checked; the trigger policy is in `docs/RELEASE.md` |
| N-8 private file cited; machine-fact claim untested | fixed: the scan runs over the whole kit; the docs cite only shipped files; the README states the read bound exactly |
| N-9 copies of framework constants | fixed where the framework has a name (entry-point groups are imported); the `rerun` key and the rule-id allow-list have oracle tests |
| N-10 `intake.check` duplicates are not the framework's | documented in the docstring and the README |

### Third independent review: resolution

| Finding | State |
|---|---|
| R-1 untested new branches (unreadable required file, a `pyproject.toml` that is a link, the error-path class of an unreadable source) | fixed: a test for each |
| R-2 the gate's sdist steps and `MANIFEST.in` not exercised by the suite | fixed: `check_sdist` is tested (members, unsafe members, the sdist's own tests), `main`'s call order is tested, and the manifest is checked against the required members, also by a real sdist build where `setuptools` is importable |
| R-3 pin tool accepted `%2e%2e`, `%2E`, empty segments | fixed: percent-encoded dot segments and separators are refused like plain ones; empty segments and ports outside 1-65535 are refused |
| R-4 the machine-fact scan skipped large files silently | fixed: `scan_report` lists the skipped files, `scan_machine_facts` raises `ScanIncomplete` |
| R-5 wording | fixed: the MM-38 sentence names the packs that were reviewed, the release sentence names the manual run, the framework modules the kit imports are listed in the Known limits and a test compares the list with the imports |
| I-1 oracle for the MM-38 exception | tightened: it must be raised as a rule id (`Problem(...)`, `refuse(...)`), not only quoted |
| I-2 framework coupling grew | accepted by the owner (eight framework modules); stated in the Known limits |

`docs/RELEASE.md` lists what the owner does before a release and what the release workflow does.

### Known limits

- Provisional API: `contract`, the `new` skeleton, and `intake.check`'s result keys may change in any 0.x release. Stable by
  intent: `decisions`, `rules`, `locks`, `files`.
- `replace_file` assumes no hostile process writes into the destination directory. The identity checks narrow the race
  to the instant before `rename`; Linux has no rename by descriptor, so they cannot close it.
- `Base` and `locks` describe a hub-hosted text model (`hub_repo`, `commit`, `architecture`). The drone (environment)
  pack keeps its own lock and does not use the kit's; other model kinds need a generalised `Base` first.
- `contract` follows the text-task pack. It checks that files exist and are not blank and that entry-point names exist;
  it does not import them or judge content.
- Error contract differs per module (see the README): `files` raises `FileProblem` subclasses, `locks`, `rules` and
  `jobkit.bounded_memory_limit` raise `gatedtrain.errors.Refused`, `jobkit.require_pinned_image` a `ValueError`,
  `jobkit.locked_version` and `file_sha256_hex` a `RuntimeError`.
- `scan_machine_facts` finds `/home` and `/Users` paths and e-mail addresses only (not other roots, hostnames, uids or digests). It
  raises `ScanIncomplete` when it could not judge a file (over 4 MiB, unreadable, not UTF-8); `scan_report` returns the facts and
  the skipped files. Links, binary files and the directories `.git`, `.venv`, `__pycache__`, `.pytest_cache`, `build`, `dist` are skipped by design.
- Tested with Python 3.12 locally; CI lists 3.12 and 3.13 and `gatedtrain` 0.8.0 and 0.8.1. Depends on the framework modules
  `errors`, `gates`, `ainative.limits`, `ainative.sealed_eval`, `ainative.alpha_investing`, `ainative.keeper.envcheck`,
  `ainative.stage` and `ext.registry` (versions `>=0.8.0,<0.9`); two tests also read the private `ainative.machine._key` and the
  framework's source text (`docs/FRAMEWORK-REQUEST.md` asks the framework for named constants).
- Release trigger policy (owner decision): a tag ruleset on `v*` and required reviewers on the `pypi` environment, with
  `workflow_dispatch` kept for re-running an existing tag. These are repository-host and PyPI settings that the repository cannot
  show or enforce; `docs/RELEASE.md` says how to set them. The workflow builds once, through the release gate, and uploads exactly
  the files the gate checked.
- This is the first release: there is no earlier version to upgrade from. A pack that installed the kit from a pin file before the
  PyPI release may keep it (README).
