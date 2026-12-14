import os, sys, struct, time, itertools, math
import numpy as np

t0 = time.time()
cdir = os.path.expanduser("~/ghj/fe_gw_ibx_ssh/cases/ZnO_k888")
ferpa = f"{cdir}/ferpa_chi0_e3"
chi0_dir = f"{ferpa}/chi0_ibz"
coul_dir = f"{cdir}/ref_coul_clean_run/OUT.librpa"
out_dir = f"{cdir}/wc_raw_w_dst_e3_clean"
os.makedirs(out_dir, exist_ok=True)

ibz_q1 = [2,3,4,5,10,11,12,13,14,15,16,19,20,21,22,23,28,29,30,37,84,85,86,93,94,95,102,167]
nfreq = 16
nk = 512

# Exact 16-frequency macroscopic dielectric head eps_head(i*omega) from ZnO_k888 librpa_sos.log (native C++ head+wing)
eps_head_iw = np.array([
    7.15135423, 6.46289947, 5.59013912, 4.85060648,
    4.24575438, 3.69543386, 3.14166262, 2.56951506,
    2.02867817, 1.60007209, 1.31597436, 1.15017824,
    1.06336481, 1.02330788, 1.00712061, 1.00137503,
], dtype=float)

# 1. Load tfgrid.txt
with open(f"{cdir}/tfgrid.txt") as f:
    lines = [l.strip() for l in f if l.strip()]
assert int(lines[0].split()[0]) == nfreq
f2t_cos = np.array([[float(x) for x in lines[3 + 2*nfreq + r].split()] for r in range(nfreq)])
print(f"Loaded tfgrid: f2t_cos={f2t_cos.shape}")

# 2. Load q_frac from bz_sampling_out
bz = [l.strip() for l in open(f"{coul_dir}/bz_sampling_out") if l.strip()]
assert int(bz[1].split()[0]) == nk
q_frac = np.array([[float(x) for x in bz[2 + i].split()[2:5]] for i in range(nk)])
def q_key(qf):
    return tuple(int(np.rint(x * 8)) % 8 for x in qf)
q_lookup = {q_key(q_frac[i]): i for i in range(nk)}
assert len(q_lookup) == nk

# 3. Load ABFS channels
chans = []
with open(f"{chi0_dir}/STERNHEIMER_ABFS_CHANNELS.dat") as f:
    for line in f:
        if line.startswith("#") or not line.strip(): continue
        p = line.split()
        chans.append((int(p[0]), int(p[1]), int(p[4]), int(p[5]), int(p[6])))
naux = len(chans)
max_l = max(c[2] for c in chans)
shells = {}
for idx, atom, l, rad, m in chans:
    shells.setdefault((atom, l, rad), [None]*(2*l+1))[m] = idx
print(f"Loaded ABFS channels: naux={naux}, max_l={max_l}, nshells={len(shells)}")

# 4. Build 24 Td + 24 Td*T ops for Zincblende
A_row = np.array([[2.292, 2.292, 0.0],
                  [2.292, 0.0, 2.292],
                  [0.0, 2.292, 2.292]])
A_col = A_row.T
A_inv = np.linalg.inv(A_col)
tau_frac = np.array([[0.0, 0.0, 0.0], [0.25, 0.25, 0.25]])

ops = []
for perm in itertools.permutations(range(3)):
    for signs in itertools.product((-1.0, 1.0), repeat=3):
        R = np.zeros((3, 3))
        for i in range(3): R[i, perm[i]] = signs[i]
        R_frac = np.rint(A_inv @ R @ A_col).astype(int)
        R_rec = np.rint(np.linalg.inv(R_frac).T).astype(int)
        d_sym = R_frac @ tau_frac[1] - tau_frac[1]
        if np.max(np.abs(d_sym - np.rint(d_sym))) < 1e-10:
            dR_O = np.rint(d_sym)
            ops.append((R, R_rec, dR_O, False))
            ops.append((R, -R_rec, dR_O, True))
assert len(ops) == 48

def eval_real_ylm(l, vecs):
    x, y, z = vecs[:, 0], vecs[:, 1], vecs[:, 2]
    phi = np.arctan2(y, x)
    sin_t = np.sqrt(np.maximum(0.0, 1.0 - z*z))
    out = np.zeros((len(vecs), 2*l + 1))
    for m in range(l + 1):
        pmm = np.ones_like(z)
        for i in range(1, m + 1):
            pmm *= -(2*i - 1) * sin_t
        if l == m:
            plm = pmm
        else:
            pmmp1 = z * (2*m + 1) * pmm
            if l == m + 1:
                plm = pmmp1
            else:
                pll = None
                for ll in range(m + 2, l + 1):
                    pll = ((2*ll - 1) * z * pmmp1 - (ll + m - 1) * pmm) / (ll - m)
                    pmm, pmmp1 = pmmp1, pll
                plm = pll
        norm = math.sqrt((2*l + 1) / (4.0 * math.pi) * math.factorial(l - m) / math.factorial(l + m))
        if m == 0:
            out[:, 0] = norm * plm
        else:
            out[:, 2*m - 1] = math.sqrt(2.0) * norm * plm * np.cos(m * phi)
            out[:, 2*m]     = math.sqrt(2.0) * norm * plm * np.sin(m * phi)
    return out

rng = np.random.default_rng(42)
pts = rng.normal(size=(250, 3))
pts /= np.linalg.norm(pts, axis=1, keepdims=True)
Y_ref = {l: eval_real_ylm(l, pts) for l in range(max_l + 1)}
D_l_cache = {}
for oi, (R, R_rec, dR_O, is_tr) in enumerate(ops):
    key = tuple(R.ravel())
    if key not in D_l_cache:
        pts_inv = (R.T @ pts.T).T
        dl = {}
        for l in range(max_l + 1):
            dl[l], _, _, _ = np.linalg.lstsq(Y_ref[l], eval_real_ylm(l, pts_inv), rcond=None)
        D_l_cache[key] = dl

def build_D(op_idx, q_dst):
    R, R_rec, dR_O, is_tr = ops[op_idx]
    dl = D_l_cache[tuple(R.ravel())]
    q_phase = -q_dst if is_tr else q_dst
    D = np.zeros((naux, naux), dtype=np.complex128)
    for (atom, l, rad), idxs in shells.items():
        dR = dR_O if atom == 1 else np.zeros(3)
        ph = np.exp(-1j * 2.0 * np.pi * np.dot(q_phase, dR))
        if is_tr:
            ph = np.conj(ph)
        D[np.ix_(idxs, idxs)] = ph * dl[l]
    return D, is_tr

def read_v1_coul(path):
    with open(path, "rb") as f:
        marker, iq, na, vflag, natom, nblocks = struct.unpack("<6i", f.read(24))
        assert marker == -20129433 and na == naux
        atom_naux = list(struct.unpack(f"<{natom}i", f.read(4 * natom)))
        shifts = np.cumsum([0] + atom_naux)
        entries = [struct.unpack("<iq", f.read(12)) for _ in range(nblocks)]
        pair_map = {}; idx = 0
        for I in range(natom):
            for J in range(I, natom): pair_map[idx] = (I, J); idx += 1
        V = np.zeros((naux, naux), dtype=np.complex128)
        for pidx, off in entries:
            I, J = pair_map[pidx]
            ni, nj = atom_naux[I], atom_naux[J]
            f.seek(off)
            blk = np.fromfile(f, dtype=np.complex128, count=ni * nj).reshape((ni, nj))
            V[shifts[I]:shifts[I+1], shifts[J]:shifts[J+1]] = blk
            if I != J:
                V[shifts[J]:shifts[J+1], shifts[I]:shifts[I+1]] = blk.conj().T
    return 0.5 * (V + V.conj().T)

def read_v1_chi0(path):
    with open(path, "rb") as f:
        marker, iq, ifreq, na, cflag, natom = struct.unpack("<6i", f.read(24))
        omega, weight = struct.unpack("<2d", f.read(16))
        (nblocks,) = struct.unpack("<i", f.read(4))
        atom_naux = struct.unpack(f"<{natom}i", f.read(4 * natom))
        blocks = [struct.unpack("<iq", f.read(12)) for _ in range(nblocks)]
        mat = np.zeros((na, na), dtype=np.complex128)
        offsets = np.cumsum([0] + list(atom_naux))
        idx = 0
        for ia in range(natom):
            for ja in range(ia, natom):
                _, off = blocks[idx]
                f.seek(off)
                nr, nc = atom_naux[ia], atom_naux[ja]
                arr = np.fromfile(f, dtype=np.complex128, count=nr * nc).reshape((nr, nc))
                mat[offsets[ia]:offsets[ia+1], offsets[ja]:offsets[ja+1]] = arr
                if ia != ja:
                    mat[offsets[ja]:offsets[ja+1], offsets[ia]:offsets[ia+1]] = arr.conj().T
                idx += 1
    return 0.5 * (mat + mat.conj().T)

# Verify Td+TR rotation on V_cut (symmetric truncated Coulomb)
max_vc_err = 0.0
for q1 in [2, 10, 28, 167]:
    iq0 = q1 - 1
    Vc_src = read_v1_coul(f"{coul_dir}/v1_coulomb_cut_iq_{q1}_rank0.dat")
    for oi, (R, R_rec, dR_O, is_tr) in enumerate(ops):
        q_dst = R_rec @ q_frac[iq0]
        iq_dst = q_lookup[q_key(q_dst)]
        Vc_dst = read_v1_coul(f"{coul_dir}/v1_coulomb_cut_iq_{iq_dst+1}_rank0.dat")
        D, tr = build_D(oi, q_dst)
        M_in = Vc_src.conj() if tr else Vc_src
        err = np.max(np.abs(D @ M_in @ D.conj().T - Vc_dst))
        if err > max_vc_err: max_vc_err = err
print(f"Verified Td+TR rotation on V_cut (4 IBZ stars x 48 ops): max_err = {max_vc_err:.3e}")
assert max_vc_err < 1e-10, f"V_cut rotation error too large: {max_vc_err}"

# Map all 511 non-Gamma q-points
star_map = {}
for q1 in ibz_q1:
    iq0 = q1 - 1
    for oi, (R, R_rec, dR_O, is_tr) in enumerate(ops):
        q_dst = R_rec @ q_frac[iq0]
        iq_dst = q_lookup[q_key(q_dst)]
        star_map.setdefault(iq_dst, []).append((iq0, oi, q_dst))
assert len(star_map) == 511 and 0 not in star_map

# Load and little-group-symmetrize all 28x16 IBZ M_FE matrices
M_ibz = {}
for q1 in ibz_q1:
    iq0 = q1 - 1
    lg_ops = [(oi, q_dst) for (src, oi, q_dst) in star_map[iq0] if src == iq0]
    D_lg = [build_D(oi, q_dst) for oi, q_dst in lg_ops]
    M_arr = np.zeros((nfreq, naux, naux), dtype=np.complex128)
    for iw in range(nfreq):
        M_raw = read_v1_chi0(f"{chi0_dir}/v1_sternheimer_chi0_iq_{q1}_ifreq_{iw+1}_rank0.dat")
        M_sym = np.zeros_like(M_raw)
        for D, tr in D_lg:
            M_in = M_raw.conj() if tr else M_raw
            M_sym += D @ M_in @ D.conj().T
        M_sym /= len(D_lg)
        M_arr[iw] = 0.5 * (M_sym + M_sym.conj().T)
    M_ibz[iq0] = M_arr
print(f"Loaded and little-group-symmetrized 28x16 IBZ M_FE ({time.time()-t0:.1f}s)")

def mat_powers(M, thr=1e-8):
    lam, U = np.linalg.eigh(M)
    m = lam > thr
    Up, lp = U[:, m], lam[m]
    M_h = (Up * np.sqrt(lp)) @ Up.conj().T
    M_mh = (Up * (1.0 / np.sqrt(lp))) @ Up.conj().T
    return M_h, M_mh

# Build iq = 1..511
for iq in range(1, nk):
    iq0, oi, q_dst = star_map[iq][0]
    D, tr = build_D(oi, q_dst)
    V = read_v1_coul(f"{coul_dir}/v1_coulomb_full_iq_{iq+1}_rank0.dat")
    Vc = read_v1_coul(f"{coul_dir}/v1_coulomb_cut_iq_{iq+1}_rank0.dat")
    _, V_mh = mat_powers(V, 1e-4)
    Vc_h, _ = mat_powers(Vc, 1e-8)
    W_iw = np.zeros((nfreq, naux, naux), dtype=np.complex128)
    for iw in range(nfreq):
        M_in = M_ibz[iq0][iw].conj() if tr else M_ibz[iq0][iw]
        M_q = D @ M_in @ D.conj().T
        M_q = 0.5 * (M_q + M_q.conj().T)
        S = V_mh @ M_q @ V_mh
        S = 0.5 * (S + S.conj().T)
        eS, US = np.linalg.eigh(S)
        eS = np.minimum(eS, 0.0)
        eps_m1_mI = (US * (eS / (1.0 - eS))) @ US.conj().T
        Wc_dst = Vc_h @ eps_m1_mI @ Vc_h
        W_iw[iw] = 0.5 * (Wc_dst + Wc_dst.conj().T)
    W_tau = np.tensordot(f2t_cos, W_iw, axes=([1], [0]))
    if iq in (1, 2, 166):
        print(f"iq={iq:3d}: ||W_iw[0]||={np.linalg.norm(W_iw[0]):.3e}, ||W_tau[0]||={np.linalg.norm(W_tau[0]):.3e}")
    for itau in range(nfreq):
        Wt = 0.5 * (W_tau[itau] + W_tau[itau].conj().T)
        Wt.astype(np.complex128).tofile(f"{out_dir}/W_q_{iq}_itau_{itau}.bin")

# Build iq = 0 (Gamma) with exact macroscopic dielectric head eps_head(i*omega) + smallest-q (q_2) Delta-ST body!
V0 = read_v1_coul(f"{coul_dir}/v1_coulomb_full_iq_1_rank0.dat")
Vc0 = read_v1_coul(f"{coul_dir}/v1_coulomb_cut_iq_1_rank0.dat")
lam0, U0 = np.linalg.eigh(Vc0)
u_head = U0[:, -1]  # G=0 dominant mode of V_cut(q=0)
lam_head = lam0[-1]
print(f"Gamma V_cut top 3 eigenvalues: {lam0[-3:]}")

# Average M_ibz[1] (q_2 = (1/8, 0, 0)) over all 48 Td+TR ops to get isotropic q->0 body
M_q0_body = np.zeros((nfreq, naux, naux), dtype=np.complex128)
for oi, (R, R_rec, dR_O, is_tr) in enumerate(ops):
    q_dst = R_rec @ q_frac[1]
    D, tr = build_D(oi, q_dst)
    for iw in range(nfreq):
        Min = M_ibz[1][iw].conj() if tr else M_ibz[1][iw]
        M_q0_body[iw] += D @ Min @ D.conj().T
M_q0_body /= len(ops)

# Project out u_head from V0 and M_q0_body, compute body eps^-1 - I, and insert exact (1/eps_head - 1) on u_head!
P_perp = np.eye(naux, dtype=np.complex128) - np.outer(u_head, u_head.conj())
V0_perp = 0.5 * (P_perp @ V0 @ P_perp + (P_perp @ V0 @ P_perp).conj().T)
Vc0_perp = 0.5 * (P_perp @ Vc0 @ P_perp + (P_perp @ Vc0 @ P_perp).conj().T)
_, V0_perp_mh = mat_powers(V0_perp, 1e-4)
Vc0_perp_h, _ = mat_powers(Vc0_perp, 1e-8)

W0_iw = np.zeros((nfreq, naux, naux), dtype=np.complex128)
for iw in range(nfreq):
    Mb = 0.5 * (M_q0_body[iw] + M_q0_body[iw].conj().T)
    S_b = V0_perp_mh @ Mb @ V0_perp_mh
    S_b = 0.5 * (S_b + S_b.conj().T)
    eS, US = np.linalg.eigh(S_b)
    eS = np.minimum(eS, 0.0)
    eps_b_m1_mI = (US * (eS / (1.0 - eS))) @ US.conj().T
    Wc_body = Vc0_perp_h @ eps_b_m1_mI @ Vc0_perp_h
    Wc_head = lam_head * (1.0 / eps_head_iw[iw] - 1.0) * np.outer(u_head, u_head.conj())
    W0_iw[iw] = 0.5 * ((Wc_head + Wc_body) + (Wc_head + Wc_body).conj().T)

W0_tau = np.tensordot(f2t_cos, W0_iw, axes=([1], [0]))
print(f"iq=  0 (Gamma head+body): ||W_iw[0]||={np.linalg.norm(W0_iw[0]):.3e}, ||W_tau[0]||={np.linalg.norm(W0_tau[0]):.3e}")
for itau in range(nfreq):
    Wt = 0.5 * (W0_tau[itau] + W0_tau[itau].conj().T)
    Wt.astype(np.complex128).tofile(f"{out_dir}/W_q_0_itau_{itau}.bin")

print(f"DONE building ALL 512x16 raw W_q_tau_dst in {time.time()-t0:.1f}s")
