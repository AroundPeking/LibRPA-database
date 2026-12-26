#!/usr/bin/env python3
"""Build and validate the standalone ML-GW catalog (database/ml-gw/data.json).

Source-of-truth files live under data/ml-gw/:
  data/ml-gw/models/<model-id>/model.json
  data/ml-gw/cases/<case-id>/record.json  (+ STRU, bands.json, figures/*)

Usage:
  python3 scripts/build_ml_gw.py --write   # regenerate database/ml-gw/data.json
  python3 scripts/build_ml_gw.py --check   # verify schema, hashes, sanitization, and index sync
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "ml-gw"
OUT_PATH = ROOT / "database" / "ml-gw" / "data.json"

SCHEMA_VERSION = "1.0"
PRIVATE_PATH_RE = re.compile("|".join("/" + seg + "/" for seg in ("home", "work1", "public/home", "Users")))
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_MODEL_KEYS = ("id", "name", "version", "architecture", "target", "training_set", "solver", "validation_metrics")
REQUIRED_CASE_KEYS = ("id", "model_id", "material", "formula", "elements", "dimension", "twist_angle_deg", "stacking", "natoms", "norb", "n_occ", "status", "metrics", "files")


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def is_finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_text_sanitized(path: Path, rel: str, errors: list[str]) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return
    if PRIVATE_PATH_RE.search(text):
        errors.append(f"{rel}: contains private filesystem path")


def validate_stru(path: Path, rel: str, expected_natoms: int, errors: list[str]) -> None:
    validate_text_sanitized(path, rel, errors)
    text = path.read_text(encoding="utf-8", errors="replace")
    for required in ("LATTICE_CONSTANT", "LATTICE_VECTORS", "ATOMIC_POSITIONS"):
        if required not in text:
            errors.append(f"{rel}: missing required ABACUS STRU section {required}")
    # Count atoms declared in ATOMIC_POSITIONS
    lines = [ln.split("#")[0].split("//")[0].strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    try:
        idx = lines.index("ATOMIC_POSITIONS") + 2  # skip coordinate mode
        total = 0
        while idx < len(lines):
            if re.fullmatch(r"[A-Z][A-Z_]+", lines[idx]):
                break
            count = int(lines[idx + 2])
            total += count
            idx += 3 + count
        if total != expected_natoms:
            errors.append(f"{rel}: STRU atom count {total} != record natoms {expected_natoms}")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{rel}: failed to parse STRU atom count ({exc})")


def validate_bands_json(path: Path, rel: str, errors: list[str]) -> dict:
    validate_text_sanitized(path, rel, errors)
    data = json.loads(path.read_text(encoding="utf-8"))
    s_path = data.get("s_path")
    ticks = data.get("ticks")
    labels = data.get("labels")
    if not isinstance(s_path, list) or len(s_path) < 10 or not all(is_finite(x) for x in s_path):
        errors.append(f"{rel}: s_path must be a finite list with >= 10 k-points")
    if not isinstance(ticks, list) or not isinstance(labels, list) or len(ticks) != len(labels):
        errors.append(f"{rel}: ticks and labels must be lists of equal length")
    nk = len(s_path) if isinstance(s_path, list) else 0
    for key in ("bands_pbe", "bands_ml_gw"):
        arr = data.get(key)
        if not isinstance(arr, list) or len(arr) != nk:
            errors.append(f"{rel}: {key} length must match s_path ({nk})")
            continue
        nb = len(arr[0]) if arr and isinstance(arr[0], list) else 0
        if nb < 2:
            errors.append(f"{rel}: {key} must have at least 2 bands")
        for row in arr:
            if not isinstance(row, list) or len(row) != nb or not all(is_finite(v) for v in row):
                errors.append(f"{rel}: {key} contains non-finite or ragged rows")
                break
    return {
        "n_kpoints": nk,
        "n_bands": len(data.get("bands_ml_gw", [[]])[0]) if data.get("bands_ml_gw") else 0,
        "labels": labels or [],
        "emin_ev": data.get("emin_ev"),
        "emax_ev": data.get("emax_ev"),
    }


def resolve_file_entry(entry: dict, ctx: str, errors: list[str], *, write_mode: bool) -> dict:
    rel = entry.get("path")
    if not isinstance(rel, str) or not rel.startswith("data/ml-gw/"):
        errors.append(f"{ctx}: file path must start with 'data/ml-gw/', got {rel!r}")
        return dict(entry)
    full = ROOT / rel
    if not full.is_file():
        errors.append(f"{ctx}: missing declared file {rel}")
        return dict(entry)
    digest, size = sha256_file(full)
    if not write_mode:
        if entry.get("sha256") != digest:
            errors.append(f"{ctx}: sha256 mismatch for {rel}")
        if entry.get("size_bytes") != size:
            errors.append(f"{ctx}: size_bytes mismatch for {rel}")
    out = dict(entry)
    out["name"] = entry.get("name") or full.name
    out["size_bytes"] = size
    out["sha256"] = digest
    return out


def build_payload(*, write_mode: bool) -> tuple[dict, list[str]]:
    errors: list[str] = []
    models_dir = DATA_DIR / "models"
    cases_dir = DATA_DIR / "cases"
    if not models_dir.is_dir() or not cases_dir.is_dir():
        return {}, [f"Missing {DATA_DIR}/models or {DATA_DIR}/cases"]

    models: list[dict] = []
    model_ids: set[str] = set()
    for model_path in sorted(models_dir.glob("*/model.json")):
        rel = model_path.relative_to(ROOT).as_posix()
        validate_text_sanitized(model_path, rel, errors)
        raw = json.loads(model_path.read_text(encoding="utf-8"))
        for key in REQUIRED_MODEL_KEYS:
            if key not in raw:
                errors.append(f"{rel}: missing required key {key!r}")
        mid = raw.get("id")
        if mid != model_path.parent.name:
            errors.append(f"{rel}: id {mid!r} must match directory name {model_path.parent.name!r}")
        model_ids.add(str(mid))
        resolved_files = [
            resolve_file_entry(f, rel, errors, write_mode=write_mode)
            for f in (raw.get("files") or [])
        ]
        model_out = dict(raw)
        model_out["files"] = resolved_files
        model_out["record_path"] = rel
        models.append(model_out)
        if write_mode and resolved_files != raw.get("files"):
            updated = dict(raw)
            updated["files"] = resolved_files
            model_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    cases: list[dict] = []
    for record_path in sorted(cases_dir.glob("*/record.json")):
        rel = record_path.relative_to(ROOT).as_posix()
        validate_text_sanitized(record_path, rel, errors)
        raw = json.loads(record_path.read_text(encoding="utf-8"))
        for key in REQUIRED_CASE_KEYS:
            if key not in raw:
                errors.append(f"{rel}: missing required key {key!r}")
        cid = raw.get("id")
        if cid != record_path.parent.name:
            errors.append(f"{rel}: id {cid!r} must match directory name {record_path.parent.name!r}")
        if raw.get("model_id") not in model_ids:
            errors.append(f"{rel}: unknown model_id {raw.get('model_id')!r}")

        files_in = raw.get("files") or []
        resolved_files = [
            resolve_file_entry(f, rel, errors, write_mode=write_mode)
            for f in files_in
        ]
        # Verify required structure and bands files
        stru_entry = next((f for f in resolved_files if f.get("role") == "structure"), None)
        bands_entry = next((f for f in resolved_files if f.get("role") == "bands_json"), None)
        if stru_entry is None:
            errors.append(f"{rel}: missing file with role='structure'")
        else:
            stru_path = ROOT / stru_entry["path"]
            if stru_path.is_file():
                validate_stru(stru_path, stru_entry["path"], int(raw.get("natoms") or 0), errors)
        band_summary = None
        if bands_entry is None:
            errors.append(f"{rel}: missing file with role='bands_json'")
        else:
            bands_path = ROOT / bands_entry["path"]
            if bands_path.is_file():
                band_summary = validate_bands_json(bands_path, bands_entry["path"], errors)

        if write_mode and resolved_files != files_in:
            updated = dict(raw)
            updated["files"] = resolved_files
            record_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        rec_sha, rec_size = sha256_file(record_path)
        case_out = dict(raw)
        case_out["files"] = resolved_files
        case_out["record_file"] = {
            "path": rel,
            "name": "record.json",
            "role": "metadata",
            "size_bytes": rec_size,
            "sha256": rec_sha,
        }
        if band_summary is not None:
            case_out["band_summary"] = band_summary
        cases.append(case_out)

    # Sort cases by twist angle descending (largest angle / smallest cell first), then stacking
    cases.sort(key=lambda c: (-float(c.get("twist_angle_deg") or 0.0), str(c.get("stacking") or ""), str(c.get("id") or "")))

    payload = {
        "schema_version": SCHEMA_VERSION,
        "section": "ml-gw",
        "disclaimer": (
            "Machine-learned GW quasiparticle predictions generated by equivariant Hamiltonian "
            "Δ-learning (HamGNNGW) from untwisted ABACUS+LibRPA G0W0 training data. Maintained "
            "separately from the first-principles ab-initio catalog."
        ),
        "updated_at": "2026-12-26",
        "models": models,
        "cases": cases,
    }
    return payload, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="Write database/ml-gw/data.json and update file hashes")
    group.add_argument("--check", action="store_true", help="Validate data/ml-gw/ and verify database/ml-gw/data.json is up to date")
    args = parser.parse_args(argv)

    payload, errors = build_payload(write_mode=args.write)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if args.write:
        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(rendered, encoding="utf-8")
        print(f"Wrote {OUT_PATH.relative_to(ROOT)} ({len(payload['models'])} models, {len(payload['cases'])} cases)")
        return 0

    if not OUT_PATH.is_file():
        print(f"ERROR: {OUT_PATH.relative_to(ROOT)} does not exist; run with --write", file=sys.stderr)
        return 1
    current = OUT_PATH.read_text(encoding="utf-8")
    if current != rendered:
        print(f"ERROR: {OUT_PATH.relative_to(ROOT)} is stale; run python3 scripts/build_ml_gw.py --write", file=sys.stderr)
        return 1
    print(f"OK: {OUT_PATH.relative_to(ROOT)} verified ({len(payload['models'])} models, {len(payload['cases'])} cases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
