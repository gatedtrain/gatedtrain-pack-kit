# Releasing gatedtrain-pack-kit

What the owner does by hand, and what the release workflow (`.github/workflows/release.yml`) does after that. Nothing in this
repository publishes anything by itself: the workflow runs only when a tag is pushed (or started by hand), and its publish job
waits for an approval.

**Status**: steps 1 to 3 and 5 are done (the repository, its rules, the first push, and the wording of the tree); steps 4, 6 and 7
are the owner's; the release happens when the tag is pushed and the `pypi` environment is approved. Nothing is published before that.

## What the workflow does

Trigger policy (owner decision, 2026-12-20): **a tag ruleset and required reviewers**, with `workflow_dispatch` **kept for re-runs**.

- A pushed tag `v*` starts the workflow. A tag ruleset on the repository (step 2 below) lets only the owner or a release role create
  `v*` and lets nobody move or delete it, so a push of a tag is already a reviewed act.
- *Actions > release > Run workflow* takes the name of an **existing** tag; it is for re-running a release whose build job failed.
  It builds that tag the same way (the tag must still equal `v` plus the version) and its publish job still needs the approval
  below. The workflow itself does not check that the tag is on `main` or was reviewed; the ruleset and the reviewers hold that line.
- The publish job uses the environment `pypi`, whose **required reviewers** must approve each run before anything reaches PyPI.

These are repository-host and PyPI settings: the repository cannot show or enforce them, so the owner sets them (step 2) and
checks them before the tag.

1. **build job** (no secrets, `contents: read`):
   checks out the tag; refuses unless the tag is `v` plus the package version (`__version__` in
   `src/gatedtrain_pack_kit/__init__.py`, now `0.1.0`, so the tag is `v0.1.0`); installs `gatedtrain` 0.8.0, runs the tests,
   installs `gatedtrain` 0.8.1, runs the tests again; then runs the release gate once,
   `python tools/check_package.py --outdir dist`: it builds the sdist and wheel **once** (isolated build), runs `twine check --strict`,
   the wheel and sdist member checks, the sdist's own tests from its unpacked tree, installs the wheel into a fresh venv and runs the
   console script and the imports, and only when all of that passed copies those same two files, byte for byte, to `dist/` and prints
   their SHA-256. The workflow uploads `dist/` as the artifact. There is no second build (a test fails if one is added).
2. **publish job** (`id-token: write`, environment `pypi`): waits for the environment's approval, downloads the artifact (the files the gate checked) and
   uploads it to PyPI with Trusted Publishing (OIDC, no token). The publish action's own defaults apply.

It does **not** create a GitHub release, check the branch of the tag, or run anything after the upload. A version that reached PyPI
can never be uploaded again (only yanked), so a bad release means a new version.

## What the owner does

Do the steps in this order. Steps 2 to 5 need the GitHub organisation and PyPI accounts; none can be done from a worker.

1. **Decisions already taken** (owner, 2026-12-20): only `MM-38` may be raised by a pack (`MM-39` stays reserved); the trigger
   policy above; one build (the gate builds, the workflow uploads exactly those files); the sdist ships tests, tools, changelog,
   workflows and this file; the eight framework modules the README lists are accepted as the kit's coupling (and
   `docs/FRAMEWORK-REQUEST.md` asks the framework for two named constants). Still separate and not blocking this release: the packs
   moving onto the fixed kit (one branch per pack).
2. **Create the repository** `gatedtrain-pack-kit` in the `gatedtrain` GitHub organisation, public, empty (no README, licence or
   `.gitignore`). Then, in its settings:
   - Actions enabled; the default workflow permission is read-only.
   - A tag ruleset for `v*` (the trigger policy): only the owner (or a release role) may create it, and nobody may delete or move it.
   - An environment named `pypi` (the name `release.yml` uses) with **required reviewers** (the trigger policy; the reviewer is
     not the person who pushed the tag), and deployments limited to `v*` tags.
   - Branch protection on `main`: pull requests, the `test` workflow green.

   **Done 2026-12-27** (repository `gatedtrain/gatedtrain-pack-kit`, public, created empty). As set, and read back through the API:
   Actions allowed, default workflow permission `read`, workflows may not approve pull requests; two tag rulesets on `refs/tags/v*`,
   one that restricts creation to repository admins and one that blocks update, deletion and non-fast-forward with no bypass (to
   delete a tag the owner must first disable that ruleset); environment `pypi` with the owner account as required reviewer,
   "administrators may bypass" switched off, deployments limited to the tag pattern `v*`; a ruleset on `main` (pull request,
   the five `test` and `package` checks green, no deletion, no force push, no bypass). One deviation from the wording above: the
   owner account is the only reviewer and also the person who pushes the tag, so "prevent self-review" is off; add a second
   reviewer and switch it on when there is one.
3. **First push.** The committer identity is the repository-local `gatedtrain` identity; dates in UTC. Do not push the private
   prototype history: build one commit (or a reviewed series) of the tree to release, then push with an explicit refspec, for
   example `git push <remote> <branch>:main`. Wait until the `test` workflow is green on `main` (Python 3.12 and 3.13, `gatedtrain`
   0.8.0 and 0.8.1, and the package job).

   **Done 2026-12-27**: `main` holds a clean history of the released tree (identity `gatedtrain`, UTC dates, no prototype history),
   pushed with `git push <remote> main:main`; the `test` workflow was red once (the `package` job lacked the framework that the gate's
   sdist tests import) and is green after the fix: all five jobs (Python 3.12 and 3.13 with `gatedtrain` 0.8.0 and 0.8.1, and `package`).
   No tag exists and nothing was published.
4. **PyPI.** Check that the name `gatedtrain-pack-kit` is free (not checked here: no network) and register a *pending publisher*
   for it on pypi.org (Account > Publishing): owner = the organisation, repository = `gatedtrain-pack-kit`, workflow file =
   `release.yml`, environment = `pypi`. The project is created by the first publish.
5. **Make the tree say it is released.** In the commit that will be tagged, change the lines that are true only before the release:
   the README sentence "Version 0.1.0 is prepared, not published" and its last Known limit "No remote repository, tag or PyPI release
   exists yet", the `CHANGELOG.md` heading "0.1.0 (unreleased: prepared, not tagged, not published)" and its last Known limit, and the
   install section (the pin file stays until a pack drops it). The sdist and wheel carry these files.

   **Done 2026-12-27** (pull request on `docs/pre-release-wording`): README says "first release" and installs from PyPI, the changelog
   heading is "0.1.0 (first release)" with the pre-release statements replaced, and the comment of `release.yml` no longer says it is
   unused. These statements are true once the tag is pushed and the `pypi` environment approved; if the release fails, fix the
   release first, the wording stays. Tests keep the stale phrases out.
6. **Tag.** On the commit whose `test` run is green: `git tag -a v0.1.0 -m "gatedtrain-pack-kit 0.1.0"`, then
   `git push <remote> refs/tags/v0.1.0`. The build job starts; when it is green, open the run and **approve** the `pypi`
   environment. If the build job is red, nothing was published: fix, delete the tag (owner only) and tag the fixed commit.
7. **Check the result.** On pypi.org: version 0.1.0, one sdist and one wheel, the trusted publisher (and an attestation, if the
   publish action produced one). In a fresh venv:
   `python -m pip install gatedtrain-pack-kit==0.1.0` and `python -m gatedtrain_pack_kit new text demo`. Compare the hashes
   PyPI shows with the ones the gate printed in the build job's log: they must be equal. Then the packs replace the pin file by the plain
   dependency `gatedtrain-pack-kit>=0.1,<0.2`.

## Checks that run offline, without publishing

`python tools/check_package.py` needs `build`, `twine` and a network (isolated build, dependency install). Offline, with `build`
and `setuptools` importable, `--no-isolation --no-deps --skip-twine` runs everything except twine, the dependency install, the
console script and the module imports. Neither mode uploads anything.
