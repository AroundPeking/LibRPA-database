#!/usr/bin/env python3
"""Build and validate the ML-GW training-dataset catalog.

Source-of-truth files live under data/ml-gw/dataset/:
  source_manifest.json                 df_dcu provenance (raw energy_qp hashes, paths)
  configs/<config-id>/record.json     one untwisted MoS2 training configuration
  configs/<config-id>/STRU            exact ABACUS structure from the producer run
  configs/<config-id>/bands.json      frontier PBE / G0W0 QP energies on the SCF k-mesh
  configs/<config-id>/INPUT           ABACUS PBE SCF input used by the producer run
  configs/<config-id>/KPT             SCF Monkhorst-Pack k-mesh
  inputs/                            shared SG15 pseudopotentials, NAO orbitals, librpa.in
  inputs_manifest.json               hashes and parsed parameters of every input file

The dataset is intentionally a separate catalog from both the first-principles
materials catalog (database/data.json) and the ML-GW prediction cases
(database/ml-gw/data.json). The website links it as its own tab inside ML-GW.

Usage:
  python3 scripts/build_ml_gw_dataset.py --write   # regenerate database/ml-gw/dataset.json
  python3 scripts/build_ml_gw_dataset.py --check   # verify schema, hashes and index sync
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "ml-gw" / "dataset"
OUT_PATH = ROOT / "database" / "ml-gw" / "dataset.json"

SCHEMA_VERSION = "1.0"
PRIVATE_PATH_RE = re.compile(r"/(?:work1|public/home|Users|home)/")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_KEYS = (
    "id", "name", "title", "material", "formula", "dimension", "layers",
    "stacking", "twist_angle_deg", "split", "natoms", "norb", "n_occ",
    "k_mesh", "frontier_window", "metrics", "files", "provenance", "ab_initio_setup",
)
REQUIRED_ROLES = ("structure", "bands_json", "dft_input", "kpoints", "gw_input",
                  "pseudopotential", "nao_basis")


def parse_dft_input(path: Path) -> dict:
    """Read the key/value pairs of an ABACUS INPUT file."""
    out = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#")[0].strip()
        parts = line.split()
        if len(parts) >= 2 and parts[0] != "INPUT_PARAMETERS":
            out[parts[0]] = " ".join(parts[1:])
    return out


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


def validate_sanitized(path: Path, rel: str, errors: list[str]) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return
    if PRIVATE_PATH_RE.search(text):
        errors.append(f"{rel}: contains private filesystem path")


def resolve_file(entry: dict, ctx: str, errors: list[str], *, write_mode: bool) -> dict:
    rel = entry.get("path")
    if not isinstance(rel, str) or not rel.startswith("data/ml-gw/dataset/"):
        errors.append(f"{ctx}: file path must start with 'data/ml-gw/dataset/', got {rel!r}")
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


def validate_stru(path: Path, rel: str, expected_natoms: int, errors: list[str]) -> None:
    validate_sanitized(path, rel, errors)
    text = path.read_text(encoding="utf-8", errors="replace")
    for required in ("LATTICE_CONSTANT", "LATTICE_VECTORS", "ATOMIC_POSITIONS"):
        if required not in text:
            errors.append(f"{rel}: missing required ABACUS STRU section {required}")
    lines = [ln.split("#")[0].split("//")[0].strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    try:
        idx = lines.index("ATOMIC_POSITIONS") + 2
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


def validate_bands(path: Path, rel: str, errors: list[str]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    s_path = data.get("s_path")
    ticks = data.get("ticks")
    labels = data.get("labels")
    if not isinstance(s_path, list) or len(s_path) < 6 or not all(is_finite(x) for x in s_path):
        errors.append(f"{rel}: s_path must be a finite list with >= 6 k-points")
    if not isinstance(ticks, list) or not isinstance(labels, list) or len(ticks) != len(labels):
        errors.append(f"{rel}: ticks and labels must be lists of equal length")
    nk = len(s_path) if isinstance(s_path, list) else 0
    for key in ("bands_pbe", "bands_gw"):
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
    return {"n_kpoints": nk, "n_bands": len(data.get("bands_gw", [[]])[0]) if data.get("bands_gw") else 0,
            "labels": labels or []}


def build_payload(*, write_mode: bool) -> tuple[dict, list[str]]:
    errors: list[str] = []
    configs_dir = DATA_DIR / "configs"
    manifest_path = DATA_DIR / "source_manifest.json"
    if not configs_dir.is_dir() or not manifest_path.is_file():
        return {}, [f"Missing {configs_dir} or {manifest_path}"]
    validate_sanitized(manifest_path, manifest_path.relative_to(ROOT).as_posix(), errors)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_by_id = {c["id"]: c for c in manifest.get("configs", [])}

    inputs_manifest_path = DATA_DIR / "inputs_manifest.json"
    inputs_manifest = None
    if not inputs_manifest_path.is_file():
        errors.append("data/ml-gw/dataset/inputs_manifest.json is missing")
    else:
        rel = inputs_manifest_path.relative_to(ROOT).as_posix()
        validate_sanitized(inputs_manifest_path, rel, errors)
        inputs_manifest = json.loads(inputs_manifest_path.read_text(encoding="utf-8"))
        manifest_shared = {s["path"]: s for s in manifest.get("shared_inputs", [])}
        for entry in inputs_manifest.get("shared_inputs", []):
            src = manifest_shared.get(entry.get("path"))
            if not src or src.get("sha256") != entry.get("sha256"):
                errors.append(f"inputs_manifest.json: shared input {entry.get('path')!r} disagrees with source_manifest.json")
            fpath = ROOT / str(entry.get("path", ""))
            if not fpath.is_file():
                errors.append(f"inputs_manifest.json: missing shared input {entry.get('path')}")
            else:
                digest, size = sha256_file(fpath)
                if digest != entry.get("sha256") or size != entry.get("size_bytes"):
                    errors.append(f"inputs_manifest.json: sha256/size mismatch for {entry.get('path')}")
        by_cfg = {c["id"]: c for c in inputs_manifest.get("configs", [])}
        for cid, src in manifest_by_id.items():
            c = by_cfg.get(cid) or {}
            if c.get("input_sha256") != src.get("input_sha256") or c.get("kpt_sha256") != src.get("kpt_sha256"):
                errors.append(f"inputs_manifest.json: INPUT/KPT hashes disagree with source_manifest.json for {cid}")
                break

    configs: list[dict] = []
    seen: set[str] = set()
    for record_path in sorted(configs_dir.glob("*/record.json")):
        rel = record_path.relative_to(ROOT).as_posix()
        validate_sanitized(record_path, rel, errors)
        raw = json.loads(record_path.read_text(encoding="utf-8"))
        for key in REQUIRED_KEYS:
            if key not in raw:
                errors.append(f"{rel}: missing required key {key!r}")
        cid = raw.get("id")
        if cid != record_path.parent.name:
            errors.append(f"{rel}: id {cid!r} must match directory name {record_path.parent.name!r}")
        if cid in seen:
            errors.append(f"{rel}: duplicate config id {cid!r}")
        seen.add(str(cid))
        if cid not in manifest_by_id:
            errors.append(f"{rel}: config absent from source_manifest.json")
        else:
            src = manifest_by_id[cid]
            if raw.get("provenance", {}).get("energy_qp_sha256") != src.get("energy_qp_sha256"):
                errors.append(f"{rel}: energy_qp_sha256 disagrees with source_manifest.json")
            if raw.get("split") != src.get("split"):
                errors.append(f"{rel}: split disagrees with source_manifest.json")
        if raw.get("split") not in ("train", "val", "test"):
            errors.append(f"{rel}: unknown split {raw.get('split')!r}")
        if raw.get("reconstruction_diag_mae_mev") is not None and not is_finite(raw["reconstruction_diag_mae_mev"]):
            errors.append(f"{rel}: reconstruction_diag_mae_mev must be finite or null")
        metrics = raw.get("metrics") or {}
        for method in ("pbe", "g0w0"):
            m = metrics.get(method) or {}
            for key in ("gap_ev", "direct_k_gap_ev", "transition", "vbm_label", "cbm_label"):
                if key not in m:
                    errors.append(f"{rel}: metrics.{method} missing {key!r}")
            if m.get("gap_ev") is not None and not is_finite(m["gap_ev"]):
                errors.append(f"{rel}: metrics.{method}.gap_ev must be finite")
            if m.get("transition") != f"{m.get('vbm_label')}-{m.get('cbm_label')}":
                errors.append(f"{rel}: metrics.{method}.transition disagrees with k labels")

        files_in = raw.get("files") or []
        resolved = [resolve_file(f, rel, errors, write_mode=write_mode) for f in files_in]
        stru = next((f for f in resolved if f.get("role") == "structure"), None)
        bands = next((f for f in resolved if f.get("role") == "bands_json"), None)
        if stru is None:
            errors.append(f"{rel}: missing file with role='structure'")
        elif (ROOT / stru["path"]).is_file():
            validate_stru(ROOT / stru["path"], stru["path"], int(raw.get("natoms") or 0), errors)
        band_summary = None
        if bands is None:
            errors.append(f"{rel}: missing file with role='bands_json'")
        elif (ROOT / bands["path"]).is_file():
            band_summary = validate_bands(ROOT / bands["path"], bands["path"], errors)

        roles = Counter(f.get("role") for f in resolved)
        for role in REQUIRED_ROLES:
            if not roles.get(role):
                errors.append(f"{rel}: missing reproducibility input with role={role!r}")
        if roles.get("pseudopotential", 0) != 2 or roles.get("nao_basis", 0) != 2:
            errors.append(f"{rel}: expected 2 pseudopotentials and 2 NAO basis files")
        setup = raw.get("ab_initio_setup") or {}
        for key in ("frontend", "functional", "basis_type", "ecutwfc_ry", "kmesh", "nbands",
                    "ks_solver", "pseudopotentials", "nao_basis", "gw_engine", "input_files"):
            if key not in setup:
                errors.append(f"{rel}: ab_initio_setup missing {key!r}")
        dft = next((f for f in resolved if f.get("role") == "dft_input"), None)
        kpt = next((f for f in resolved if f.get("role") == "kpoints"), None)
        if dft and (ROOT / dft["path"]).is_file():
            validate_sanitized(ROOT / dft["path"], dft["path"], errors)
            params = parse_dft_input(ROOT / dft["path"])
            for key, expected in (("dft_functional", str(setup.get("functional", "")).lower()),
                                  ("basis_type", setup.get("basis_type")),
                                  ("ks_solver", setup.get("ks_solver"))):
                if params.get(key) != expected:
                    errors.append(f"{dft['path']}: {key}={params.get(key)!r} disagrees with ab_initio_setup {expected!r}")
            if float(params.get("ecutwfc", -1)) != setup.get("ecutwfc_ry") or int(params.get("nbands", -1)) != setup.get("nbands"):
                errors.append(f"{dft['path']}: ecutwfc/nbands disagree with ab_initio_setup")
        if kpt and (ROOT / kpt["path"]).is_file():
            lines = [ln.strip() for ln in (ROOT / kpt["path"]).read_text(encoding="utf-8").splitlines() if ln.strip()]
            try:
                mesh = [int(x) for x in lines[-1].split()[:3]]
            except (ValueError, IndexError):
                mesh = []
            if mesh != list(raw.get("k_mesh") or []):
                errors.append(f"{kpt['path']}: k-mesh {mesh} disagrees with record k_mesh {raw.get('k_mesh')}")

        if write_mode and resolved != files_in:
            updated = dict(raw)
            updated["files"] = resolved
            record_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        rec_sha, rec_size = sha256_file(record_path)
        out = dict(raw)
        out["files"] = resolved
        out["record_file"] = {"path": rel, "name": "record.json", "role": "metadata",
                              "size_bytes": rec_size, "sha256": rec_sha}
        if band_summary is not None:
            out["band_summary"] = band_summary
        configs.append(out)

    if manifest.get("configs") and set(manifest_by_id) != seen:
        errors.append("source_manifest.json config ids do not match the staged config directories")
    configs.sort(key=lambda c: (c.get("layers") or 0, c.get("id") or ""))
    splits = Counter(c.get("split") for c in configs)
    layers = Counter(c.get("layers") for c in configs)
    transitions = Counter(c["metrics"]["g0w0"]["transition"] for c in configs if c.get("metrics", {}).get("g0w0"))

    payload = {
        "schema_version": SCHEMA_VERSION,
        "section": "ml-gw-dataset",
        "title": "ML-GW training dataset · untwisted MoS₂",
        "disclaimer": (
            "First-principles ABACUS PBE + LibRPA SOS-G0W0 (strict 2D) training configurations "
            "for HamGNNGW. Gaps are extracted from energy_qp QP energies on the SCF k-mesh inside "
            "an 8-band frontier window; high-energy analytic-continuation outliers outside that "
            "window are excluded. Kept separate from the first-principles materials catalog and "
            "from the ML-predicted twisted moiré cases."
        ),
        "updated_at": "2026-12-27",
        "model_id": "hamgnngw-v8p1-ep386",
        "source": {
            "cluster": "df_dcu",
            "project": "AITP ML-GW (ml_2d_gw_20261214)",
            "dataset_dir": "datasets/mos2_v3_all_122",
            "summary": "runs/mos2_v8p1_122cfg/dataset_summary.json",
            "manifest_path": "data/ml-gw/dataset/source_manifest.json",
            "raw_energy_qp_note": "Raw energy_qp files stay on df_dcu; each config records its SHA-256 and path for verification.",
            "inputs_manifest_path": "data/ml-gw/dataset/inputs_manifest.json",
        },
        "reproducibility": {
            "shared_inputs": inputs_manifest.get("shared_inputs", []) if inputs_manifest else [],
            "input_manifest": {
                "path": "data/ml-gw/dataset/inputs_manifest.json",
                "name": "inputs_manifest.json", "role": "input_manifest",
                "label": "SHA-256 manifest and parsed ABACUS INPUT parameters for every config",
                **({"sha256": sha256_file(inputs_manifest_path)[0],
                    "size_bytes": sha256_file(inputs_manifest_path)[1]} if inputs_manifest_path.is_file() else {}),
            },
            "per_config_inputs": ["INPUT", "KPT"],
            "required_roles": list(REQUIRED_ROLES),
            "recipe": [
                "Download STRU, INPUT, KPT, Mo.upf, S.upf and both .orb files for one config into an ABACUS producer directory.",
                "Run ABACUS PBE SCF with INPUT/KPT to produce OUT.ABACUS/*.csr and the LibrPA reader outputs.",
                "Place librpa.in in a sibling gw/ directory (input_dir = ../producer) and run LibRPA SOS-G0W0 to obtain energy_qp.",
                "Compare energy_qp with the SHA-256 and the frontier PBE/G0W0 values archived for that config.",
            ],
        },
        "counts": {
            "total": len(configs), "train": splits.get("train", 0), "val": splits.get("val", 0),
            "test": splits.get("test", 0), "monolayer": layers.get(1, 0), "bilayer": layers.get(2, 0),
        },
        "g0w0_transitions": dict(transitions.most_common()),
        "configs": configs,
    }
    return payload, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="Write database/ml-gw/dataset.json and update file hashes")
    group.add_argument("--check", action="store_true", help="Validate the staged dataset and verify the catalog is current")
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
        print(f"Wrote {OUT_PATH.relative_to(ROOT)} ({len(payload['configs'])} configs)")
        return 0

    if not OUT_PATH.is_file():
        print(f"ERROR: {OUT_PATH.relative_to(ROOT)} does not exist; run with --write", file=sys.stderr)
        return 1
    if OUT_PATH.read_text(encoding="utf-8") != rendered:
        print(f"ERROR: {OUT_PATH.relative_to(ROOT)} is stale; run python3 scripts/build_ml_gw_dataset.py --write", file=sys.stderr)
        return 1
    print(f"OK: {OUT_PATH.relative_to(ROOT)} verified ({len(payload['configs'])} configs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
