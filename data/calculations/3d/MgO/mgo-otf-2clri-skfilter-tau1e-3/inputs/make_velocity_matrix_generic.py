#!/usr/bin/env python3
"""Generic PyATB velocity_matrix.txt generator reading lattice directly from ABACUS STRU."""
import os
import sys
import numpy as np
from scipy.sparse import csc_matrix
from pyatb.io.abacus_read_xr import abacus_readHR, abacus_readSR, abacus_readrR
from pyatb.tb import tb
from pyatb.tb.multixr import multiXR

BOHR_TO_ANG = 0.529177210903

def parse_stru_lattice(stru_path):
    lines = [ln.split("#")[0].strip() for ln in open(stru_path)]
    lat0_bohr = None
    latvec = []
    i = 0
    while i < len(lines):
        if lines[i] == "LATTICE_CONSTANT":
            i += 1
            while i < len(lines) and not lines[i]:
                i += 1
            lat0_bohr = float(lines[i].split()[0])
        elif lines[i] == "LATTICE_VECTORS":
            i += 1
            while i < len(lines) and len(latvec) < 3:
                if lines[i]:
                    latvec.append([float(x) for x in lines[i].split()[:3]])
                i += 1
            continue
        i += 1
    assert lat0_bohr is not None and len(latvec) == 3, f"Failed to parse lattice from {stru_path}"
    return lat0_bohr * BOHR_TO_ANG, np.array(latvec, dtype=float)

def read_bz(path):
    ks = []
    for line in open(path):
        p = line.split()
        if len(p) < 5:
            continue
        try:
            ks.append([float(x) for x in p[2:5]])
        except ValueError:
            continue
    return np.array(ks, dtype=float)

def read_band_out(path):
    lines = open(path).read().splitlines()
    nk = int(lines[0])
    nband = int(lines[3])
    pos = 5
    e = np.empty((nk, nband))
    for ik in range(nk):
        while pos < len(lines) and len(lines[pos].split()) < 3:
            pos += 1
        for ib in range(nband):
            e[ik, ib] = float(lines[pos].split()[2])
            pos += 1
    return e

def main():
    stru_path, prod_dir, dataset_dir, out_path = sys.argv[1:5]
    lat0_ang, latvec = parse_stru_lattice(stru_path)
    hr = abacus_readHR(1, os.path.join(prod_dir, "hrs1_nao.csr"), "Ry")
    sr = abacus_readSR(1, os.path.join(prod_dir, "sr_nao.csr"))
    rr = abacus_readrR(os.path.join(prod_dir, "rr.csr"), "Bohr")
    sources = [hr, sr, *rr]
    n = sr.basis_num
    coords = [np.asarray(src.R_direct_coor, dtype=np.int64) for src in sources]
    union = np.unique(np.vstack(coords), axis=0)
    index = {tuple(r): i for i, r in enumerate(union)}
    packed = n * (n + 1) // 2
    aligned = []
    for name, vec, data in zip(["H", "S", "r_x", "r_y", "r_z"], coords, [src.XR for src in sources]):
        row = np.array([index[tuple(c)] for c in vec], dtype=np.int64)
        entries = data.tocoo(copy=False)
        mat = csc_matrix((entries.data, (row[entries.row], entries.col)),
                         shape=(len(union), packed), dtype=complex)
        op = multiXR(name)
        op.set_XR(len(union), union, n, mat)
        aligned.append(op)

    model = tb(1, lat0_ang, latvec, 64)
    model.set_solver_HSR(*aligned[:2], isSparse=False)
    model.set_solver_rR(*aligned[2:], isSparse=False)
    kpts = read_bz(os.path.join(dataset_dir, "bz_sampling_out"))
    nk = len(kpts)
    eps, vel = model.tb_solver.get_velocity_matrix(kpts)
    herm = max(np.abs(vel[ik, a] - vel[ik, a].conj().T).max() for ik in range(nk) for a in range(3))
    print(f"[{os.path.basename(out_path)}] pyatb: nk={nk} nbands={n} eps(eV)=[{eps.min():.4f}, {eps.max():.4f}] max|v-v^dag|={herm:.3e}")
    assert herm < 1e-6

    with open(out_path, "w") as f:
        f.write(f"{nk}\n1\n{n}\n{n}\n")
        for ik in range(nk):
            for ia in range(3):
                f.write(f"{ia + 1} {ik + 1} 1\n")
                m = vel[ik, ia]
                for i in range(n):
                    f.write("".join(f"{m[i, j].real:.16e} {m[i, j].imag:.16e} " for j in range(n)).rstrip() + "\n")
    print(f"Wrote {out_path} ({os.path.getsize(out_path)/1e6:.2f} MB, lat0_ang={lat0_ang:.6f})")

if __name__ == "__main__":
    main()
