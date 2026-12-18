#!/usr/bin/env python3
"""Build the upload-provenance index (time, author, GitHub account, commit of every record).

Calculation records and basis records alike are indexed. The index is derived
from the git history when the site is built and is not committed: a record's
adding commit exists only after the record is committed, so a committed copy
could never describe the commit that ships it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from library import load_records, upload_provenance


def build_index(root: Path, *, skip_uncommitted: bool = False) -> dict:
    sets, cases = load_records(root)
    provenance, repository = upload_provenance(root, [*sets, *cases], skip_uncommitted=skip_uncommitted)
    return {
        "schema_version": 1,
        "repository": repository,
        "records": {record_id: {**entry, "repository": repository} for record_id, entry in sorted(provenance.items())},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, help="write the index here instead of database/upload-index.json")
    parser.add_argument("--skip-uncommitted", action="store_true", help="local preview before committing: leave out records that are not in HEAD")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write the index")
    mode.add_argument("--check", action="store_true", help="verify that every committed record and basis set has upload provenance with a known GitHub account")
    args = parser.parse_args()
    index = build_index(args.root, skip_uncommitted=args.skip_uncommitted)
    if args.check and args.skip_uncommitted:
        parser.error("--check verifies committed records; do not combine it with --skip-uncommitted")
    if args.check:
        print(f"upload index OK: {len(index['records'])} records")
        return 0
    target = args.output or args.root / "database/upload-index.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"upload index written: {target} ({len(index['records'])} records)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
