"""`python -m gatedtrain_pack_kit new <modality> <name>` prints a pack skeleton as JSON and writes nothing (print-only,
like every gatedtrain `setup` command); `check <dir>` lists what a pack lacks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import contract


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gatedtrain-pack-kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="print a pack skeleton (writes nothing)")
    new.add_argument("modality", choices=contract.MODALITIES)
    new.add_argument("name")
    chk = sub.add_parser("check", help="list what a pack checkout lacks of the contract")
    chk.add_argument("directory", type=Path)
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2          # --help is 0, a usage error is 2
    if args.cmd == "new":
        try:
            print(json.dumps(contract.skeleton(args.modality, args.name), indent=2))
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        return 0
    if contract.PROVISIONAL:
        print("provisional: the pack contract follows the text-task pack only and may change", file=sys.stderr)
    findings = contract.check_pack(args.directory)
    print("\n".join(findings) if findings else "complete")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
