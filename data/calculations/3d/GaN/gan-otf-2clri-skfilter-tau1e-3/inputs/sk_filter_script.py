import os, re, shutil
import numpy as np

WORK = "/HPC/ghj/mgo_lindep_cure_20261206"
ROOT = "/HPC/ghj/otf_3d20_gw_20261204"
HA2EV = 27.211386245988

def read_abacus_csr(path):
    with open(path) as f:
        lines = f.readlines()
    nbasis = nR = None; idx = 0
    while idx < len(lines):
        s = lines[idx].strip()
        if "number of localized basis" in s: nbasis = int(s.split()[0])
        elif "number of Bravais lattice vector R" in s: nR = int(s.split()[0])
        elif "CSR Format" in s:
            while idx < len(lines) and (not lines[idx].strip() or lines[idx].strip().startswith("#")): idx += 1
            break
        idx += 1
    def skip_nc(i):
        while i < len(lines) and (not lines[i].strip() or lines[i].strip().startswith("#")): i += 1
        return i
    def skip_tag(i, tag):
        while i < len(lines) and tag not in lines[i]: i += 1
        return i + 1
    def read_until_c(i):
        t = []
        while i < len(lines):
            s = lines[i].strip()
            if s.startswith("#"): break
            if s: t.extend(s.split())
            i += 1
        return t, i
    mats = {}
    for _ in range(nR):
        idx = skip_nc(idx)
        rx, ry, rz, nnz = map(int, lines[idx].split()[:4]); idx += 1
        idx = skip_tag(idx, "# CSR values"); vt, idx = read_until_c(idx)
        idx = skip_tag(idx, "# CSR column indices"); ct, idx = read_until_c(idx)
        idx = skip_tag(idx, "# CSR row pointers")
        rt = []
        while len(rt) < nbasis + 1 and idx < len(lines):
            s = lines[idx].strip()
            if s and not s.startswith("#"): rt.extend(s.split())
            idx += 1
        if nnz == 0: continue
        vals = np.array(vt, dtype=np.float64); cols = np.array(ct, dtype=np.int64); rp = np.array(rt[:nbasis+1], dtype=np.int64)
        mat = np.zeros((nbasis, nbasis))
        for i in range(nbasis):
            if rp[i+1] > rp[i]: mat[i, cols[rp[i]:rp[i+1]]] = vals[rp[i]:rp[i+1]]
        mats[(rx, ry, rz)] = mat
    return nbasis, mats

def read_vxck(path, nb):
    with open(path) as f:
        txt = f.read()
    rows = re.split(r"Row\s+\d+", txt)[1:]
    M = np.zeros((nb, nb), dtype=np.complex128)
    for i, r in enumerate(rows):
        pairs = re.findall(r"\(([^,]+),([^)]+)\)", r)
        vals = [complex(float(a), float(b)) for a, b in pairs]
        M[i, i:i+len(vals)] = vals
    return M + np.triu(M, 1).conj().T

MATS = [
    ("GaP",  13, 1e-3),
    ("GaAs", 18, 1e-3),
    ("LiF",   5, 1e-3),
    ("GaN",  13, 1e-3),
]

for mat, nocc, tau in MATS:
    base = f"{ROOT}/{mat}"
    nb, S_R = read_abacus_csr(f"{base}/producer/OUT.ABACUS/sr_nao.csr")
    _, H_R = read_abacus_csr(f"{base}/producer/OUT.ABACUS/hrs1_nao.csr")

    with open(f"{base}/producer/OUT.ABACUS/KPT.info") as f:
        kfrac = []
        for l in f:
            p = l.split()
            if len(p) >= 5 and p[0].isdigit():
                try: kfrac.append((float(p[1]), float(p[2]), float(p[3])))
                except ValueError: pass

    with open(f"{base}/producer/OUT.librpa/band_out.txt") as f:
        band_lines = f.readlines()
    nk = int(band_lines[0].strip())
    nspin = int(band_lines[1].strip())
    nbands = int(band_lines[2].strip())
    nbasis = int(band_lines[3].strip())
    efermi_line = band_lines[4]
    occ_orig = np.zeros((nk, nbands))
    eb_ref = np.zeros((nk, nbands))
    pos = 5
    for ik in range(nk):
        pos += 1
        for ib in range(nbands):
            parts = band_lines[pos].split()
            occ_orig[ik, ib] = float(parts[1])
            eb_ref[ik, ib] = float(parts[2])
            pos += 1

    with open(f"{base}/producer/OUT.librpa/KS_eigenvector_0.dat", "rb") as f:
        raw_eig = f.read()
    expected_data = nk * nspin * nbands * nbasis * 16
    start = len(raw_eig) - expected_data
    hdr_bytes = raw_eig[:start]
    C_orig = np.frombuffer(raw_eig[start:], dtype=np.complex128).reshape(nk, nbands, nbasis)

    S_list, H_list, Vxc_ks_list = [], [], []
    smin = 1e9; smax = 0.0
    for ik in range(nk):
        k = np.array(kfrac[ik])
        Sk = np.zeros((nb, nb), dtype=np.complex128)
        Hk = np.zeros((nb, nb), dtype=np.complex128)
        for (rx, ry, rz), M in S_R.items():
            Sk += M * np.exp(1j * 2.0 * np.pi * (k[0]*rx + k[1]*ry + k[2]*rz))
        for (rx, ry, rz), M in H_R.items():
            Hk += M * np.exp(1j * 2.0 * np.pi * (k[0]*rx + k[1]*ry + k[2]*rz))
        Sk = 0.5 * (Sk + Sk.conj().T)
        Hk = 0.5 * (Hk + Hk.conj().T)
        ev_s = np.linalg.eigvalsh(Sk)
        smin = min(smin, float(ev_s[0])); smax = max(smax, float(ev_s[-1]))
        S_list.append(Sk); H_list.append(Hk)
        Vxc_ks_list.append(read_vxck(f"{base}/producer/OUT.ABACUS/vxck{ik+1}_nao.txt", nb))

    # Build tau_S = 1e-3 case
    cdir = f"{WORK}/{mat}_sk_tau1e-3"
    ddir = f"{cdir}/dataset"
    gdir = f"{cdir}/gw"
    os.makedirs(f"{ddir}/OUT.ABACUS", exist_ok=True)
    os.makedirs(f"{gdir}/librpa.d", exist_ok=True)
    for sub in ["assets", "bands", "producer"]:
        dst = f"{cdir}/{sub}"
        if os.path.islink(dst) or os.path.exists(dst): os.unlink(dst)
        os.symlink(f"{base}/{sub}", dst)
    for fn in os.listdir(f"{base}/dataset"):
        if fn in ("band_out.txt", "KS_eigenvector_0.dat", "OUT.ABACUS"):
            continue
        dst = f"{ddir}/{fn}"
        if os.path.islink(dst) or os.path.exists(dst): os.unlink(dst)
        os.symlink(f"{base}/dataset/{fn}", dst)
    shutil.copy2(f"{base}/gw/librpa.in", f"{gdir}/librpa.in")

    C_new = np.zeros((nk, nbands, nbasis), dtype=np.complex128)
    E_new_ha = np.full((nk, nbands), 100.0, dtype=np.float64)
    Vxc_new_ha = np.zeros((nk, nbands), dtype=np.float64)
    tot_drop = 0; max_c2 = 0.0; max_dE_occ = 0.0; max_dE_c1 = 0.0
    for ik in range(nk):
        ev_s, U_s = np.linalg.eigh(S_list[ik])
        keep = ev_s >= tau
        n_keep = int(np.sum(keep))
        tot_drop += (nbasis - n_keep)
        X = U_s[:, keep] * (ev_s[keep] ** -0.5)
        Ho = X.conj().T @ H_list[ik] @ X
        Ho = 0.5 * (Ho + Ho.conj().T)
        ev_h, V = np.linalg.eigh(Ho)
        C_col = X @ V
        C_new[ik, :n_keep, :] = C_col.T
        e_ha = ev_h * 0.5
        E_new_ha[ik, :n_keep] = e_ha
        max_c2 = max(max_c2, float(np.max(np.sum(np.abs(C_col)**2, axis=0))))
        max_dE_occ = max(max_dE_occ, float(np.max(np.abs(e_ha[:nocc] - eb_ref[ik, :nocc])) * HA2EV * 1000))
        max_dE_c1 = max(max_dE_c1, float(abs(e_ha[nocc] - eb_ref[ik, nocc]) * HA2EV * 1000))
        T = C_orig[ik].conj() @ S_list[ik] @ C_col
        v_diag = np.real(np.einsum("ib,ij,jb->b", T.conj(), Vxc_ks_list[ik], T)) * 0.5
        Vxc_new_ha[ik, :n_keep] = v_diag

    with open(f"{ddir}/KS_eigenvector_0.dat", "wb") as f:
        f.write(hdr_bytes); f.write(C_new.tobytes())
    with open(f"{ddir}/band_out.txt", "w") as f:
        f.write(f"{nk}\n{nspin}\n{nbands}\n{nbasis}\n{efermi_line}")
        for ik in range(nk):
            f.write(f"{ik+1:6d}{1:6d}\n")
            for ib in range(nbands):
                e_ha = E_new_ha[ik, ib]
                f.write(f"{ib+1:5d}   {occ_orig[ik, ib]:17.15f}   {e_ha:22.15f}   {e_ha*HA2EV:22.15f}\n")
    with open(f"{ddir}/OUT.ABACUS/vxc_out.dat", "w") as f:
        f.write(f"{nk}\n{nspin}\n{nbands}\n")
        for ik in range(nk):
            for ib in range(nbands):
                v_ha = Vxc_new_ha[ik, ib]
                f.write(f"{v_ha:.16e}\t{v_ha*HA2EV:.16e}\n")

    slurm = f"""#!/bin/bash
#SBATCH --job-name={mat.lower()}-sk-1e3
#SBATCH --partition=regular
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=56
#SBATCH --mem=0
#SBATCH --exclusive
#SBATCH --time=08:00:00
#SBATCH --output={cdir}/gw-%j.out
#SBATCH --error={cdir}/gw-%j.err

set -euo pipefail
unset LIBRPA_DIAG_STOP_AFTER_TAU0

cd "{gdir}"
rm -f GW_band_spin_*.dat KS_band_spin_*.dat EXX_band_spin_*.dat energy_qp librpa_para_* run.out run.err
source /HPC/minyez/mgo/software/env_librpa.sh
export OMP_NUM_THREADS=56 MKL_NUM_THREADS=1 MKL_DYNAMIC=TRUE OMP_DYNAMIC=FALSE OMP_MAX_ACTIVE_LEVELS=1 OMP_PLACES=cores OMP_PROC_BIND=close
ulimit -s unlimited

"$OMPI_ROOT/bin/mpirun" -np 1 --map-by slot:PE=56 --bind-to core "/HPC/minyez/mgo/software/build_intel_openmpi/chi0_main.head_star_fix_20261202.exe" > run.out 2> run.err

grep -q "libRPA finished successfully" run.out
test -s GW_band_spin_1.dat
echo "GW_SK_{mat}_DONE"
"""
    with open(f"{cdir}/run_gw.slurm", "w") as f:
        f.write(slurm)
    print(f"{mat:4s} (nk={nk}, nb={nb}): lmin={smin:.2e} cond={smax/smin:.2e} | drop={tot_drop}/{nk*nb} | max|c|^2={max_c2:6.1f} | dE_KS occ={max_dE_occ:5.2f} c1={max_dE_c1:6.2f} meV")
