"""Write the one-file pin a pack's CI can install the kit from (a wheel URL with its hash) instead of PyPI.

The pin is a pip requirement, `gatedtrain-pack-kit @ <wheel URL>#sha256=<hex>`, with a provenance header (what, from
where, built by whom, when; engineering standards 3). pip checks the fragment hash of a direct URL, so a moved tag or a
replaced release asset fails the install. This is an owner-side step after a kit release; an agent does not run it
against a release it did not build. Nothing is written without `--out`, and an existing file is never overwritten.

    python tools/make_kit_lock.py --wheel dist/<wheel> --url <https URL of that wheel> --commit <40-hex> \
        --built-by "<who or which CI run>" [--built-on YYYY-MM-DD] [--out requirements-kit.txt]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import re
import sys
import urllib.parse
from pathlib import Path

_WHEEL = re.compile(r"gatedtrain_pack_kit-([0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl")
_COMMIT = re.compile(r"[0-9a-f]{40}")
# The file is read back by pip and trusted by the packs, so every field is a closed grammar, never "anything but a newline":
# pip splits requirement files with `splitlines()`, which also ends a line at CR, FF, VT, FS, GS, RS, NEL and U+2028/9.
_BUILT_BY = re.compile(r"[\x20-\x7e]*[\x21-\x7e][\x20-\x7e]*", re.ASCII)       # printable ASCII with at least one non-space
# A URL is https://host[:port]/segment/.../<wheel>: every path segment is one or more unreserved characters or `%XX` escapes
# (no empty segment, no credentials, query or fragment); the decoded segments are checked again in `_url_problem`.
_URL = re.compile(r"https://[A-Za-z0-9.\-]+(?::([1-9][0-9]{0,4}))?((?:/(?:[A-Za-z0-9._~+\-]|%[0-9A-Fa-f]{2})+)+)", re.ASCII)


def _url_problem(url: str, wheel_name: str) -> str | None:
    """Why `url` cannot be pinned, or None. A percent-encoded dot segment or separator is as bad as a plain one: many
    servers and HTTP libraries normalise `%2e%2e` and `%2f` before they request the file."""
    match = _URL.fullmatch(url)
    if not match:
        return "the URL must be https://host[:port]/path (no credentials, query, fragment or empty segment)"
    if match.group(1) is not None and not 1 <= int(match.group(1)) <= 65535:
        return "the port must be a number from 1 to 65535"
    segments = match.group(2).split("/")[1:]
    if segments[-1] != wheel_name:
        return "the URL must end in the wheel's file name"
    for raw in segments:
        decoded = urllib.parse.unquote(raw)        # invalid UTF-8 becomes U+FFFD, which is not ASCII: refused below
        if decoded in (".", "..") or any(c in decoded for c in "/\\") or not decoded.isprintable() or not decoded.isascii():
            return "a path segment is a dot segment or holds a separator or control character, even when percent-encoded"
    return None


def render(*, wheel: Path, url: str, commit: str, built_by: str, built_on: str) -> str:
    """The text of the lock for the built `wheel` that is served at `url`; ValueError for anything that is not a
    release wheel, an https URL naming that wheel, a full commit id and a plain date."""
    wheel = Path(wheel)
    match = _WHEEL.fullmatch(wheel.name)
    if not match:
        raise ValueError(f"{wheel.name} is not a release wheel of the kit (a dev version is not pinned)")
    problem = _url_problem(url, wheel.name)
    if problem:
        raise ValueError(problem)
    if not _COMMIT.fullmatch(commit):
        raise ValueError("the commit must be a full 40-character lower-case id (a branch or tag can move)")
    try:
        valid_date = built_on.isascii() and datetime.date.fromisoformat(built_on).isoformat() == built_on
    except ValueError:
        valid_date = False
    if not valid_date:
        raise ValueError("built-on is a calendar day as YYYY-MM-DD")
    if not _BUILT_BY.fullmatch(built_by):
        raise ValueError("built-by is one line of printable ASCII (no control or separator character)")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    return (
        "# Pin of gatedtrain-pack-kit for a pack's CI that installs the kit from a wheel URL instead of PyPI. Owner-side; do not edit by hand.\n"
        f"# version: {match.group(1)}\n"
        f"# commit: {commit}\n"
        f"# built by: {built_by}\n"
        f"# built on: {built_on}\n"
        f"# sha256: {digest}\n"
        f"# source: {url}\n"
        "# regenerate: python tools/make_kit_lock.py (see the kit README)\n"
        f"gatedtrain-pack-kit @ {url}#sha256={digest}\n"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--wheel", type=Path, required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--built-by", required=True)
    ap.add_argument("--built-on", default=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    try:
        text = render(wheel=args.wheel, url=args.url, commit=args.commit, built_by=args.built_by,
                      built_on=args.built_on)
    except (ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if args.out is None:
        sys.stdout.write(text)
        return 0
    try:
        with open(args.out, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        print("refused: the output file exists; remove it first (the lock is never overwritten)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
