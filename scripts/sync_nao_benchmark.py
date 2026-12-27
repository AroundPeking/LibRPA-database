#!/usr/bin/env python3
"""Sync verified k=8x8x8 LibRPA G0W0 results, archived inputs/orbitals/outputs,
and real dense band-structure outputs from server 66 into database/nao-benchmark/.

Rules enforced:
- Only completed k=8x8x8 runs (512 k-points, zero collapsed bands, finite QP
  eigenvalues) are ingested.
- Coarse regular-grid k-points are NEVER connected as band structures; system.bands
  is populated strictly from real dense LibRPA band outputs
  (KS_band_spin_1.dat / GW_band_spin_1.dat + dense k-path coordinates).
- Private server paths (cluster paths) are sanitized before archiving into
  database/nao-benchmark/files/<system>/<method>/.
- Exact raw .orb bytes and SHA-256 hashes are preserved for radial.mjs plots.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = REPO_ROOT / "database" / "nao-benchmark" / "data.json"
FILES_ROOT = REPO_ROOT / "database" / "nao-benchmark" / "files"

# "gw_tzdp" is a historical method id / archive directory name kept for
# SHA-256-verified URLs. The user-facing label comes from data.json methods
# (currently "GW-Tier1"); never derive display text from the directory name.
SYSTEM_BASIS_FAMILY = {
    ("MgO", "dojo_tzdp"): "SG15-matched TZDP",
    ("ZnO", "dojo_tzdp"): "SG15-matched TZDP",
}

REMOTE_HOST = "ghj@159.226.208.66"

REMOTE_EXTRACTOR = r'''
import base64, json, math, os, re

base = os.environ.get("NAO_BENCH_BASE", "./nao_bench_work")
cases = [
    ("Si",   "dojo_dzp",  f"{base}/val_k888_dzp/Si_dzp"),
    ("Si",   "dojo_tzdp", f"{base}/val_k888_tzdp/Si_tzdp_dojo"),
    ("Si",   "gw_tzdp",   f"{base}/val_k888_tzdp/Si_gw_tzdp"),
    ("MgO",  "dojo_dzp",  f"{base}/val_k888_dzp/MgO_dzp"),
    ("MgO",  "dojo_tzdp", f"{base}/val_k888_tzdp/MgO_tzdp_dojo"),
    ("MgO",  "gw_tzdp",   f"{base}/val_k888_tzdp/MgO_gw_tzdp"),
    ("CuCl", "dojo_dzp",  f"{base}/val_k888_dzp/CuCl_dzp"),
    ("CuCl", "dojo_tzdp", f"{base}/val_k888_tzdp/CuCl_tzdp_dojo"),
    ("CuCl", "gw_tzdp",   f"{base}/val_k888_tzdp/CuCl_gw_tzdp"),
    ("ZnO",  "dojo_dzp",  f"{base}/val_k888_dzp/ZnO_dzp"),
    ("ZnO",  "dojo_tzdp", f"{base}/val_k888_tzdp/ZnO_tzdp_dojo"),
    ("ZnO",  "gw_tzdp",   f"{base}/val_k888_tzdp/ZnO_gw_tzdp"),
]

def parse_lattice(stru_path):
    txt = open(stru_path).read()
    m = re.search(r"LATTICE_VECTORS\s*\n([^\n]+)\n([^\n]+)\n([^\n]+)", txt)
    if not m:
        return None
    A = [[float(x) for x in m.group(i).split()[:3]] for i in (1, 2, 3)]
    det = (
        A[0][0]*(A[1][1]*A[2][2] - A[1][2]*A[2][1])
        - A[0][1]*(A[1][0]*A[2][2] - A[1][2]*A[2][0])
        + A[0][2]*(A[1][0]*A[2][1] - A[1][1]*A[2][0])
    )
    def cross(u, v):
        return [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]]
    fac = 2.0 * math.pi / det
    return [
        [fac * c for c in cross(A[1], A[2])],
        [fac * c for c in cross(A[2], A[0])],
        [fac * c for c in cross(A[0], A[1])],
    ]

def parse_orb_files(abacus_dir):
    stru_path = os.path.join(abacus_dir, "STRU")
    input_path = os.path.join(abacus_dir, "INPUT")
    orb_dir = abacus_dir
    if os.path.isfile(input_path):
        m_dir = re.search(r"^\s*orbital_dir\s+(\S+)", open(input_path).read(), re.M)
        if m_dir:
            orb_dir = os.path.normpath(os.path.join(abacus_dir, m_dir.group(1)))
    txt = open(stru_path).read()
    m = re.search(r"NUMERICAL_ORBITAL\s*\n(.*?)(?:\n\s*\n|\n[A-Z_]+\s*\n|\Z)", txt, re.S)
    if not m:
        return []
    orbs = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fn = os.path.basename(line)
        full = os.path.join(orb_dir, line)
        if not os.path.isfile(full):
            full = os.path.join(orb_dir, fn)
        if os.path.isfile(full):
            el = ""
            m_el = re.search(r"^Element\s+([A-Z][a-z]?)\s*$", open(full).read(1024), re.M)
            if m_el:
                el = m_el.group(1)
            else:
                m2 = re.match(r"([A-Z][a-z]?)", fn)
                el = m2.group(1) if m2 else ""
            orbs.append((el, fn, full))
    return orbs

def parse_basis_spec(stru_path, n_nao):
    txt = open(stru_path).read()
    m = re.search(r"NUMERICAL_ORBITAL\s*\n(.*?)(?:\n\s*\n|\n[A-Z_]+\s*\n|\Z)", txt, re.S)
    if not m:
        return f"{n_nao} AO"
    specs = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fn = os.path.basename(line)
        m_orb = re.search(r"([A-Z][a-z]?)_.*_(\d+s\d+p(?:\d+d)?(?:\d+f)?(?:\d+g)?)", fn)
        if m_orb:
            specs.append(f"{m_orb.group(1)}: {m_orb.group(2)}")
        else:
            m_el = re.match(r"([A-Z][a-z]?)", fn)
            specs.append(m_el.group(1) if m_el else fn)
    return f"{', '.join(specs)} ({n_nao} AO)" if specs else f"{n_nao} AO"

def parse_librpa_out(path):
    if not os.path.isfile(path):
        return None
    txt = open(path).read()
    blocks = re.split(r"spin\s+1,\s+k-point\s+(\d+):\s*\(([^)]+)\)", txt)
    n_k = (len(blocks) - 1) // 3
    if n_k < 512:
        return None
    kdata = {}
    for i in range(n_k):
        kcoord = tuple(int(round(float(x) * 8)) % 8 for x in blocks[2 + 3*i].split(","))
        body = blocks[3 + 3*i]
        rows = []
        for line in body.splitlines():
            parts = line.split()
            if len(parts) >= 8 and parts[0].isdigit():
                try:
                    rows.append((
                        int(parts[0]),
                        float(parts[1]),
                        float(parts[2]),
                        float(parts[3]),
                        float(parts[4]),
                        float(parts[5]),
                        float(parts[6]),
                        float(parts[7]),
                    ))
                except ValueError:
                    pass
        if rows:
            kdata[kcoord] = rows
    if len(kdata) < 512:
        return None
    return kdata

def parse_band_dat(path):
    """Parse LibRPA KS_band_spin_1.dat or GW_band_spin_1.dat.
    Format: each line has `ik  kx  ky  kz  occ_1  E_1  occ_2  E_2 ... occ_N  E_N`
    with energies in eV.
    Returns (kvecs, eig_rows) where eig_rows[ik][ib] is float in eV.
    """
    if not os.path.isfile(path):
        return None
    kvecs = []
    rows = []
    with open(path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if len(parts) < 6:
                continue
            try:
                vals = [float(x) for x in parts]
            except ValueError:
                continue
            kvecs.append((vals[1], vals[2], vals[3]))
            pairs = vals[4:]
            rows.append([pairs[i + 1] for i in range(0, len(pairs) - 1, 2)])
    if len(kvecs) < 20:
        return None
    return kvecs, rows

def parse_dense_bands(case_dir, B, vbm_dft, vbm_gw, n_occ, n_nao):
    """Read real dense band outputs from <case_dir>/band/gw/ or <case_dir>/gw/."""
    ks_p = gw_p = None
    for gw_sub in (os.path.join(case_dir, "band", "gw"), os.path.join(case_dir, "gw")):
        kp = os.path.join(gw_sub, "KS_band_spin_1.dat")
        gp = os.path.join(gw_sub, "GW_band_spin_1.dat")
        if os.path.isfile(kp) and os.path.isfile(gp):
            ks_p, gw_p = kp, gp
            break
    if not (ks_p and gw_p):
        return None
    ks_res = parse_band_dat(ks_p)
    gw_res = parse_band_dat(gw_p)
    if not ks_res or not gw_res:
        return None
    kvecs, ks_rows = ks_res
    _, gw_rows = gw_res
    if len(ks_rows) != len(gw_rows) or not B:
        return None

    # Compute cumulative k-distance in reciprocal Cartesian coordinates
    k_dist = []
    cum = 0.0
    prev = None
    for kv in kvecs:
        cart = [sum(kv[a] * B[a][c] for a in range(3)) for c in range(3)]
        if prev is not None:
            cum += math.sqrt(sum((cart[c] - prev[c])**2 for c in range(3)))
        k_dist.append(round(cum, 4))
        prev = cart

    # High-symmetry ticks from band/kpath_ticks.json or band_hot/kpath_ticks.json
    ticks = []
    for ticks_p in (
        os.path.join(case_dir, "band", "kpath_ticks.json"),
        os.path.join(case_dir, "band_hot", "kpath_ticks.json"),
    ):
        if os.path.isfile(ticks_p):
            try:
                raw_ticks = json.load(open(ticks_p))
                for item in raw_ticks:
                    idx = int(item["index"])
                    if 0 <= idx < len(k_dist):
                        ticks.append({"pos": k_dist[idx], "label": item["label"]})
                break
            except Exception:
                ticks = []

    kpt_band_p = os.path.join(case_dir, "band", "abacus_nscf", "KPT")
    if not os.path.isfile(kpt_band_p):
        kpt_band_p = os.path.join(case_dir, "band_hot", "abacus_nscf", "KPT")

    nb = min(len(ks_rows[0]), len(gw_rows[0]))
    b_lo = max(0, n_occ - 4)
    b_hi = min(nb, n_occ + 6)
    ks_curves = []
    gw_curves = []
    for b in range(b_lo, b_hi):
        ks_curves.append([round(ks_rows[ik][b] - vbm_dft, 4) for ik in range(len(kvecs))])
        gw_curves.append([round(gw_rows[ik][b] - vbm_gw, 4) for ik in range(len(kvecs))])

    return {
        "source": "librpa_band",
        "k_dist": k_dist,
        "ticks": ticks,
        "ks": ks_curves,
        "gw": gw_curves,
        "band_files": {
            "KS_band_spin_1.dat": ks_p,
            "GW_band_spin_1.dat": gw_p,
            "KPT_band": kpt_band_p,
        },
    }

def read_b64(path):
    if not os.path.isfile(path):
        return None
    return base64.b64encode(open(path, "rb").read()).decode("ascii")

out = {}
for sys_id, mid, d in cases:
    out_p = os.path.join(d, "gw", "librpa.out")
    abacus_d = os.path.join(d, "abacus")
    gw_d = os.path.join(d, "gw")
    stru_p = os.path.join(abacus_d, "STRU")
    kd = parse_librpa_out(out_p)
    if kd is None:
        continue
    vbm_dft = max(max(r[2] for r in rows if r[1] > 0.5) for rows in kd.values())
    cbm_dft = min(min(r[2] for r in rows if r[1] <= 0.5) for rows in kd.values())
    vbm_gw  = max(max(r[7] for r in rows if r[1] > 0.5) for rows in kd.values())
    cbm_gw  = min(min(r[7] for r in rows if r[1] <= 0.5) for rows in kd.values())
    g_rows = kd[(0, 0, 0)]
    n_nao = len(g_rows)
    occs = [r for r in g_rows if r[1] > 0.5]
    virts = [r for r in g_rows if r[1] <= 0.5]
    ho, lu = occs[-1], virts[0]
    n_occ = ho[0]
    dft_g = lu[2] - ho[2]
    exx_g = (lu[2] - lu[3] + lu[4]) - (ho[2] - ho[3] + ho[4])
    gw_g  = lu[7] - ho[7]
    n_col = 0
    min_sc = 1e9
    for rows in kd.values():
        o = [r for r in rows if r[1] > 0.5]
        v = [r for r in rows if r[1] <= 0.5]
        for r in v[:min(8, len(v))]:
            if r[7] < o[-1][7] - 0.5:
                n_col += 1
            if r[5] < min_sc:
                min_sc = r[5]
    healthy = (
        n_col == 0
        and math.isfinite(gw_g)
        and math.isfinite(dft_g)
        and min_sc > -15.0
    )
    if not healthy:
        continue

    B = parse_lattice(stru_p)
    dense_band = parse_dense_bands(d, B, vbm_dft, vbm_gw, n_occ, n_nao)

    # Collect raw files to archive locally
    raw_files = []
    for fname, fpath, role in [
        ("INPUT", os.path.join(abacus_d, "INPUT"), "ABACUS input"),
        ("STRU", stru_p, "ABACUS structure"),
        ("KPT", os.path.join(abacus_d, "KPT"), "ABACUS k-mesh"),
        ("librpa.in", os.path.join(gw_d, "librpa.in"), "LibRPA input"),
        ("energy_qp", os.path.join(gw_d, "energy_qp"), "GW QP output"),
    ]:
        b64 = read_b64(fpath)
        if b64 is not None:
            raw_files.append({"name": fname, "role": role, "b64": b64})
    for el, fn, full in parse_orb_files(abacus_d):
        b64 = read_b64(full)
        if b64 is not None:
            raw_files.append({"name": fn, "role": "nao", "element": el, "b64": b64})
    if dense_band:
        for fname, fpath in dense_band["band_files"].items():
            b64 = read_b64(fpath)
            if b64 is not None:
                role = "Dense band k-path" if fname == "KPT_band" else "Dense band output"
                raw_files.append({"name": fname, "role": role, "b64": b64})

    out.setdefault(sys_id, {})[mid] = {
        "method": {
            "status": "verified",
            "basis_spec": parse_basis_spec(stru_p, n_nao),
            "ks_gap_gamma": round(dft_g, 3),
            "ks_gap_fund": round(cbm_dft - vbm_dft, 3),
            "gw_gap_gamma": round(gw_g, 3),
            "gw_gap_fund": round(cbm_gw - vbm_gw, 3),
            "exx_gap_gamma": round(exx_g, 3),
            "min_sc_cond": round(min_sc, 2),
        },
        "dense_band": (
            {k: v for k, v in dense_band.items() if k != "band_files"}
            if dense_band else None
        ),
        "raw_files": raw_files,
    }

print(json.dumps(out))
'''


def sanitize_text(name: str, text: str) -> str:
    """Redact private cluster paths before archiving into the public repository."""
    if name == "librpa.in":
        text = re.sub(r"/home/[^\s]+/abacus/OUT\.librpa", "./abacus/OUT.librpa", text)
        text = re.sub(r"/home/[^\s]+/abacus/OUT\.ABACUS/", "./abacus/OUT.ABACUS/", text)
        text = re.sub(r"/home/[^\s]+/", "./", text)
    elif name in ("INPUT", "STRU"):
        text = re.sub(r"/home/[^\s]+/", "./", text)
    return text


def archive_files(sys_id: str, mid: str, raw_files: list[dict], dry_run: bool) -> list[dict]:
    dest_dir = FILES_ROOT / sys_id / mid
    archived: list[dict] = []
    for item in raw_files:
        name = item["name"]
        role = item["role"]
        raw_bytes = base64.b64decode(item["b64"])
        # Preserve exact raw bytes for .orb files so radial.mjs SHA-256 verification is bit-exact.
        if role != "nao" and name in ("INPUT", "STRU", "KPT", "librpa.in"):
            text = sanitize_text(name, raw_bytes.decode("utf-8"))
            if "/home/" in text:
                raise RuntimeError(f"Unsanitized /home/ path remained in {sys_id}/{mid}/{name}")
            raw_bytes = text.encode("utf-8")
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        rel_path = f"database/nao-benchmark/files/{sys_id}/{mid}/{name}"
        if not dry_run:
            dest_dir.mkdir(parents=True, exist_ok=True)
            (dest_dir / name).write_bytes(raw_bytes)
        rec = {
            "name": name,
            "path": rel_path,
            "role": role,
            "size_bytes": len(raw_bytes),
            "sha256": sha256,
        }
        if item.get("element"):
            rec["element"] = item["element"]
        archived.append(rec)
    return archived


def fetch_remote() -> dict:
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=15", REMOTE_HOST, "python3 -"],
        input=REMOTE_EXTRACTOR,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SSH extraction failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def merge_into_data(data: dict, remote: dict, dry_run: bool = False) -> list[str]:
    changes: list[str] = []
    method_ids = [m["id"] for m in data.get("methods", [])]
    family_map = {m["id"]: m["basis_family"] for m in data.get("methods", []) if m.get("basis_family")}
    for sys_entry in data.get("systems", []):
        sid = sys_entry["id"]
        # Always drop any legacy coarse regular-grid bands; only real dense LibRPA bands allowed.
        if sys_entry.get("bands") and sys_entry["bands"].get("source") != "librpa_band":
            sys_entry["bands"] = None

        if sid not in remote:
            continue
        sys_methods = sys_entry.setdefault("methods", {})
        bands_obj = sys_entry.get("bands")
        for mid, payload in remote[sid].items():
            prev = sys_methods.get(mid) or {}
            new_m = dict(payload["method"])
            if prev.get("basis_spec") and ":" not in new_m.get("basis_spec", ""):
                new_m["basis_spec"] = prev["basis_spec"]
            # Keep the uniformly formatted "<Element>: <shells> (NN AO)" spec
            # and carry the basis family in its own field.
            new_m["basis_spec"] = re.sub(r" \((\d+ AO), [^)]+\)$", r" (\1)", new_m.get("basis_spec", ""))
            new_m["basis_family"] = SYSTEM_BASIS_FAMILY.get((sid, mid), family_map.get(mid, mid))
            archived = archive_files(sid, mid, payload.get("raw_files") or [], dry_run=dry_run)
            if archived:
                new_m["files"] = archived
            sys_methods[mid] = new_m
            changes.append(
                f"{sid}.{mid}: KS_G={new_m['ks_gap_gamma']:.3f}, GW_G={new_m['gw_gap_gamma']:.3f} eV ({len(archived)} files)"
            )
            dense = payload.get("dense_band")
            if dense:
                if not bands_obj:
                    ymax = max(6.0, math.ceil((new_m["gw_gap_gamma"] + 3.5) / 2.0) * 2.0)
                    bands_obj = {
                        "source": "librpa_band",
                        "k_dist": dense["k_dist"],
                        "ticks": dense["ticks"],
                        "emin_ev": -6.0,
                        "emax_ev": ymax,
                        "series": {},
                    }
                else:
                    bands_obj["source"] = "librpa_band"
                    bands_obj["k_dist"] = dense["k_dist"]
                    bands_obj["ticks"] = dense["ticks"]
                    bands_obj["emax_ev"] = max(
                        float(bands_obj.get("emax_ev", 8.0)),
                        math.ceil((new_m["gw_gap_gamma"] + 3.5) / 2.0) * 2.0,
                    )
                bands_obj.setdefault("series", {})[mid] = {
                    "ks": dense["ks"],
                    "gw": dense["gw"],
                }
        sys_entry["bands"] = bands_obj if bands_obj else None

        verified_ids = [
            m for m in method_ids
            if isinstance(sys_methods.get(m), dict)
            and sys_methods[m].get("status") == "verified"
        ]
        if len(verified_ids) == len(method_ids):
            sys_entry["status"] = "verified"
        elif verified_ids:
            sys_entry["status"] = "in_progress"
        else:
            sys_entry["status"] = "pending"

        label_map = {m["id"]: m["label"] for m in data.get("methods", [])}
        done_labels = [label_map.get(m, m) for m in verified_ids]
        todo_labels = [label_map.get(m, m) for m in method_ids if m not in verified_ids]
        band_note = (
            "Dense LibRPA band outputs included."
            if sys_entry.get("bands")
            else "Dense k-path band runs queued/pending."
        )
        if todo_labels:
            sys_entry["notes"] = (
                f"k=8×8×8 verified: {', '.join(done_labels)}. "
                f"In progress: {', '.join(todo_labels)}. {band_note}"
            )
        else:
            sys_entry["notes"] = (
                f"All {len(method_ids)} methods verified at k=8×8×8 ({', '.join(done_labels)}). {band_note}"
            )

    if changes:
        data["updated_at"] = dt.date.today().isoformat()
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print updates without writing files")
    args = parser.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    remote = fetch_remote()
    changes = merge_into_data(data, remote, dry_run=args.dry_run)
    for line in changes:
        print("  +", line)
    if not args.dry_run:
        DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Updated {DATA_PATH} ({len(changes)} verified entries synced).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
