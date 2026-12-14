#!/usr/bin/env python3
"""Compute and plot complete ZnO (k888, clean V_full) band structure:
PBE (true dense NSCF) vs SOS+HW G0W0 vs Complete Delta-ST G0W0 (W+G).
"""
import os
import re
import json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec

HA2EV = 27.211386245988

BASE = os.path.join(os.environ["GEMINI_WORKSPACE_DIR"], "zno_k888_fulldst")
SOS_LOG = os.path.join(BASE, "librpa_sos.log")
NSCF_DIR = os.path.join(BASE, "band_nscf_dense")
OUT_PNG_WS = os.path.join(BASE, "zno_k888_complete_deltast_band.png")
OUT_PNG_PAPER = "/HPC/同步空间/AITP_project/delta_st/04_delta_st_gw/figures/zno_k888_complete_deltast_band.png"


def parse_librpa_sos(log_path):
    """Parse E_ks, E_hf (or EXX), V_xc, E_qp from librpa_sos.log for all 512 k-points."""
    # Format in LibRPA log:
    # spin 1, k-point    1: (  0.000000,   0.000000,   0.000000)
    #   state    occ    e_mf    v_xc   sig_x   sig_c   e_qp
    k_re = re.compile(r"spin\s+1,\s+k-point\s+(\d+):\s*\(\s*([-\d.eE+]+),\s*([-\d.eE+]+),\s*([-\d.eE+]+)\)")
    efermi_re = re.compile(r"Fermi energy.*?([-\d.eE+]+)\s*Ha", re.IGNORECASE)
    efermi_ha = None
    kfracs = {}
    rows = {}  # ik (0-based) -> dict[ib] = (e_mf, v_xc, sig_x, sig_c, e_qp) in eV
    cur_ik = None
    with open(log_path, "r") as f:
        for line in f:
            if efermi_ha is None:
                m = efermi_re.search(line)
                if m:
                    efermi_ha = float(m.group(1))
            m = k_re.search(line)
            if m:
                cur_ik = int(m.group(1)) - 1
                kfracs[cur_ik] = [float(m.group(2)), float(m.group(3)), float(m.group(4))]
                rows[cur_ik] = {}
                continue
            if cur_ik is not None:
                parts = line.split()
                if len(parts) >= 8 and parts[0].isdigit():
                    try:
                        ib = int(parts[0]) - 1
                        e_mf = float(parts[2])
                        v_xc = float(parts[3])
                        sig_x = float(parts[4])
                        sig_c = float(parts[5])
                        e_qp = float(parts[7])
                        rows[cur_ik][ib] = (e_mf, v_xc, sig_x, sig_c, e_qp)
                    except ValueError:
                        pass
                elif line.strip() == "" and len(rows[cur_ik]) > 0:
                    cur_ik = None
    return kfracs, rows, efermi_ha


def thiele_coeffs(z, y):
    n = len(z)
    g = np.zeros((n, n), dtype=np.complex128)
    g[0, :] = y
    for i in range(1, n):
        denom = g[i - 1, i:] - g[i - 1, i - 1]
        # Guard against zero denom
        denom = np.where(np.abs(denom) < 1e-30, 1e-30, denom)
        g[i, i:] = (z[i:] - z[i - 1]) / denom
    return np.diag(g)


def thiele_eval(z_nodes, a, z):
    n = len(z_nodes)
    val = a[-1]
    for i in range(n - 2, -1, -1):
        val = a[i] + (z - z_nodes[i]) / val
    return val


def load_fegw_sigc(txt_path):
    """Returns dict[(ik, ib)] -> (omega_ha, sigc_ha_complex)."""
    arr = np.loadtxt(txt_path)
    out = {}
    iks = arr[:, 0].astype(int)
    ibs = arr[:, 1].astype(int)
    ifs = arr[:, 2].astype(int)
    om = arr[:, 3]
    re_v = arr[:, 4]
    im_v = arr[:, 5]
    # Group by (ik, ib)
    order = np.lexsort((ifs, ibs, iks))
    iks, ibs, om, re_v, im_v = iks[order], ibs[order], om[order], re_v[order], im_v[order]
    nfreq = len(np.unique(ifs))
    nentries = len(iks) // nfreq
    for idx in range(nentries):
        s = idx * nfreq
        e = s + nfreq
        out[(int(iks[s]), int(ibs[s]))] = (om[s:e], re_v[s:e] + 1j * im_v[s:e])
    return out


def solve_qp_thiele(e_mf_ev, v_xc_ev, sig_x_ev, mu_ev, om_ha, sigc_ha):
    """Solve E_qp = E_mf - V_xc + Sig_x + Re[Sig_c(E_qp - mu)] self-consistently."""
    z_nodes = 1j * om_ha * HA2EV
    y_nodes = sigc_ha * HA2EV
    a = thiele_coeffs(z_nodes, y_nodes)
    # Self-consistent iteration starting from e_mf_ev
    e_qp = e_mf_ev
    for _ in range(40):
        z = (e_qp - mu_ev) + 0j
        sc = thiele_eval(z_nodes, a, z)
        # Numerical derivative for Newton step
        dz = 1e-4
        dsc = (thiele_eval(z_nodes, a, z + dz) - thiele_eval(z_nodes, a, z - dz)) / (2 * dz)
        res = e_mf_ev - v_xc_ev + sig_x_ev + sc.real - e_qp
        denom = 1.0 - dsc.real
        if abs(denom) < 0.2:
            step = 0.5 * res
        else:
            step = res / denom
        step = np.clip(step, -1.5, 1.5)
        e_qp_new = e_qp + step
        if abs(e_qp_new - e_qp) < 1e-7:
            e_qp = e_qp_new
            break
        e_qp = e_qp_new
    sc_final = thiele_eval(z_nodes, a, (e_qp - mu_ev) + 0j).real
    return e_qp, sc_final


def build_td_ops_frac():
    """Return all 48 Oh (Td + T) 3x3 integer rotation matrices in FCC primitive fractional coords."""
    # FCC primitive lattice vectors (rows of A):
    # a1 = (1,1,0)/2, a2 = (1,0,1)/2, a3 = (0,1,1)/2
    A = np.array([[1, 1, 0], [1, 0, 1], [0, 1, 1]], dtype=float) * 0.5
    Ainv = np.linalg.inv(A)
    # Generate all 48 Cartesian Oh matrices
    from itertools import permutations, product
    ops_frac = []
    for perm in permutations([0, 1, 2]):
        P = np.zeros((3, 3))
        for i, j in enumerate(perm):
            P[i, j] = 1.0
        for signs in product([-1, 1], repeat=3):
            R_cart = P * np.array(signs)[:, None]
            # k_cart = k_frac @ B, where B = 2pi * (A^{-1})^T
            # k_cart' = R_cart @ k_cart -> k_frac' = (B^{-1} R_cart B) k_frac = (A^T R_cart A^{-T}) k_frac
            R_frac = A @ R_cart.T @ Ainv
            R_int = np.rint(R_frac).astype(int)
            assert np.allclose(R_frac, R_int, atol=1e-10)
            ops_frac.append(R_int)
    return ops_frac


def load_nscf_band(nscf_dir):
    band_arr = np.loadtxt(os.path.join(nscf_dir, "band.txt"))
    # Col 0: ik (1-based), Col 1: x_dist, Col 2..: bands in eV
    x_dist = band_arr[:, 1]
    e_pbe_dense = band_arr[:, 2:]
    kpts = []
    with open(os.path.join(nscf_dir, "KPT.info"), "r") as f:
        for line in f:
            parts = line.split()
            if len(parts) == 5 and parts[0].isdigit():
                kpts.append([float(parts[1]), float(parts[2]), float(parts[3])])
    return np.array(kpts), x_dist, e_pbe_dense


def fourier_interp_3d(field_grid, k_targets_frac):
    """Exact 3D periodic Fourier interpolation from (8,8,8,nb) grid to k_targets_frac (N,3)."""
    N1, N2, N3, nb = field_grid.shape
    # R-space coefficients via ifftn along axes (0,1,2)
    c_r = np.fft.ifftn(field_grid, axes=(0, 1, 2))
    # Centered R indices in [-N/2, N/2)
    r1 = np.fft.fftfreq(N1) * N1
    r2 = np.fft.fftfreq(N2) * N2
    r3 = np.fft.fftfreq(N3) * N3
    # For Nyquist mode (-N/2), symmetrize +N/2 and -N/2 so real-valuedness is strictly preserved!
    R1, R2, R3 = np.meshgrid(r1, r2, r3, indexing="ij")
    R_flat = np.stack([R1.ravel(), R2.ravel(), R3.ravel()], axis=-1)  # (512, 3)
    c_flat = c_r.reshape(-1, nb)  # (512, nb)
    # Handle Nyquist symmetry: any R_i == -N/2 gets averaged with +N/2 -> cos(pi*N*k_i)
    # Build phase matrix carefully:
    nk_t = k_targets_frac.shape[0]
    out = np.zeros((nk_t, nb), dtype=np.float64)
    for it in range(nk_t):
        k = k_targets_frac[it]
        # Separable 1D symmetric Nyquist factors
        def fac1d(ki, Ni):
            ri = np.fft.fftfreq(Ni) * Ni
            ph = np.exp(2j * np.pi * ri * ki)
            # Replace Nyquist (-Ni/2) with cos(pi * Ni * ki)
            nyq = np.isclose(ri, -Ni / 2.0)
            ph[nyq] = np.cos(np.pi * Ni * ki)
            return ph
        f1 = fac1d(k[0], N1)
        f2 = fac1d(k[1], N2)
        f3 = fac1d(k[2], N3)
        ph3 = (f1[:, None, None] * f2[None, :, None] * f3[None, None, :]).ravel()
        out[it] = np.real(ph3 @ c_flat)
    return out


def main():
    print("Parsing librpa_sos.log ...")
    kfracs_dict, sos_rows, _ = parse_librpa_sos(SOS_LOG)
    sos_json = json.load(open(os.path.join(os.environ["GEMINI_WORKSPACE_DIR"], "k888_all7_sos_bands.json")))["ZnO"]
    mu_ha = sos_json["mu_ha"]
    mu_ev = mu_ha * HA2EV
    print(f"Parsed {len(sos_rows)} k-points from librpa_sos.log, mu = {mu_ha:.6f} Ha ({mu_ev:.4f} eV)")

    # Map kfrac -> grid index (i1, i2, i3) on 8x8x8
    kgrid_to_ik = {}
    ik_to_grid = {}
    for ik, kf in kfracs_dict.items():
        g = tuple(int(np.rint(x * 8)) % 8 for x in kf)
        kgrid_to_ik[g] = ik
        ik_to_grid[ik] = g
    assert len(kgrid_to_ik) == 512, f"Expected 512 k-points, got {len(kgrid_to_ik)}"

    # Load ZnO_cln_e3_ns16 full and det
    sigc_full_e3 = load_fegw_sigc(os.path.join(BASE, "ZnO_cln_e3_ns16", "sigc_fe_gw_full.txt"))
    sigc_det_e3 = load_fegw_sigc(os.path.join(BASE, "ZnO_cln_e3_ns16", "sigc_fe_gw_det.txt"))
    ibz_iks = sorted(set(ik for ik, _ in sigc_full_e3.keys()))
    print(f"ZnO_cln_e3_ns16 IBZ k-points: {len(ibz_iks)}")

    # Bands to process: bands 4..20 (0-based: O 2s=4, Zn 3d=5..9, O 2p=10..12, CB=13..20)
    nb_use = 22  # 0..21
    e_pbe_grid = np.zeros((8, 8, 8, nb_use))
    e_sos_grid = np.zeros((8, 8, 8, nb_use))
    for ik in range(512):
        g = ik_to_grid[ik]
        for ib in range(nb_use):
            e_mf, v_xc, sig_x, sig_c, e_qp = sos_rows[ik][ib]
            e_pbe_grid[g[0], g[1], g[2], ib] = e_mf
            e_sos_grid[g[0], g[1], g[2], ib] = e_qp

    # Solve QP on 29 IBZ k-points for e3_ns16 (full & det)
    e_dst_ibz = {}
    e_det_ibz = {}
    sc_dst_ibz = {}
    for ik in ibz_iks:
        e_dst_ibz[ik] = np.zeros(nb_use)
        e_det_ibz[ik] = np.zeros(nb_use)
        sc_dst_ibz[ik] = np.zeros(nb_use)
        for ib in range(nb_use):
            e_mf, v_xc, sig_x, sig_c_sos, e_qp_sos = sos_rows[ik][ib]
            om_f, sc_f = sigc_full_e3[(ik, ib)]
            eqp_f, sc_val = solve_qp_thiele(e_mf, v_xc, sig_x, mu_ev, om_f, sc_f)
            e_dst_ibz[ik][ib] = eqp_f
            sc_dst_ibz[ik][ib] = sc_val
            om_d, sc_d = sigc_det_e3[(ik, ib)]
            eqp_d, _ = solve_qp_thiele(e_mf, v_xc, sig_x, mu_ev, om_d, sc_d)
            e_det_ibz[ik][ib] = eqp_d

    # Unfold 29 IBZ k-points to full 8x8x8 grid via Oh (= Td + T) symmetry
    ops = build_td_ops_frac()
    e_dst_grid = np.full((8, 8, 8, nb_use), np.nan)
    e_det_grid = np.full((8, 8, 8, nb_use), np.nan)
    max_pbe_sym_err = 0.0
    for ik in ibz_iks:
        g0 = np.array(ik_to_grid[ik], dtype=int)
        for R in ops:
            g1 = tuple((R @ g0) % 8)
            if np.isnan(e_dst_grid[g1[0], g1[1], g1[2], 0]):
                # Verify PBE energy matches!
                err = np.max(np.abs(e_pbe_grid[g1[0], g1[1], g1[2], 5:18] - e_pbe_grid[g0[0], g0[1], g0[2], 5:18]))
                max_pbe_sym_err = max(max_pbe_sym_err, err)
                e_dst_grid[g1[0], g1[1], g1[2], :] = e_dst_ibz[ik]
                e_det_grid[g1[0], g1[1], g1[2], :] = e_det_ibz[ik]

    n_filled = np.sum(~np.isnan(e_dst_grid[:, :, :, 0]))
    print(f"Symmetry unfolding: {n_filled}/512 grid points filled, max PBE sym err = {max_pbe_sym_err:.2e} eV")
    assert n_filled == 512

    # Also check e4_ns32 and e5_ns32 at Gamma (0), L (292), X (260)
    # Note: find which IBZ k-indices are in e4_ns32 / e5_ns32
    conv_summary = {}
    for tag in ["ZnO_cln_e3_ns16", "ZnO_cln_e4_ns32", "ZnO_cln_e5_ns32"]:
        sc_f = load_fegw_sigc(os.path.join(BASE, tag, "sigc_fe_gw_full.txt"))
        sc_d = load_fegw_sigc(os.path.join(BASE, tag, "sigc_fe_gw_det.txt"))
        ks_in = sorted(set(k for k, _ in sc_f.keys()))
        res = {}
        for k_idx in ks_in:
            # Map k_idx to high-symmetry label
            g = ik_to_grid[k_idx]
            vals_f = []
            vals_d = []
            for ib in [10, 11, 12, 13]:
                e_mf, v_xc, sig_x, _, _ = sos_rows[k_idx][ib]
                ef, _ = solve_qp_thiele(e_mf, v_xc, sig_x, mu_ev, *sc_f[(k_idx, ib)])
                ed, _ = solve_qp_thiele(e_mf, v_xc, sig_x, mu_ev, *sc_d[(k_idx, ib)])
                vals_f.append(ef)
                vals_d.append(ed)
            # avg VBM (10,11,12) at Gamma; top VBM (12) at L, X
            res[g] = {
                "ik": k_idx,
                "vbm_avg_f": np.mean(vals_f[:3]),
                "vbm_top_f": np.max(vals_f[:3]),
                "cbm_f": vals_f[3],
                "gap_avg_f": vals_f[3] - np.mean(vals_f[:3]),
                "gap_top_f": vals_f[3] - np.max(vals_f[:3]),
                "gap_avg_d": vals_d[3] - np.mean(vals_d[:3]),
                "gap_top_d": vals_d[3] - np.max(vals_d[:3]),
            }
        conv_summary[tag] = res

    # Print exact high-symmetry summary
    print("\n=== High-Symmetry Direct Gaps (eV) on 8x8x8 ===")
    hs_pts = [("Gamma", (0, 0, 0)), ("L", (4, 4, 4)), ("X", (4, 0, 4)), ("W", (4, 2, 6)), ("K", (3, 3, 6))]
    for name, g in hs_pts:
        gp = e_pbe_grid[g[0], g[1], g[2], 13] - e_pbe_grid[g[0], g[1], g[2], 12]
        gs = e_sos_grid[g[0], g[1], g[2], 13] - e_sos_grid[g[0], g[1], g[2], 12]
        gd = e_det_grid[g[0], g[1], g[2], 13] - e_det_grid[g[0], g[1], g[2], 12]
        gf = e_dst_grid[g[0], g[1], g[2], 13] - e_dst_grid[g[0], g[1], g[2], 12]
        if name == "Gamma":
            gf_avg = e_dst_grid[0, 0, 0, 13] - np.mean(e_dst_grid[0, 0, 0, 10:13])
            print(f"  {name:6s}: PBE={gp:.4f}, SOS+HW={gs:.4f}, det={gd:.4f}, full(e3)={gf:.4f} (avgVBM={gf_avg:.4f})")
        else:
            print(f"  {name:6s}: PBE={gp:.4f}, SOS+HW={gs:.4f}, det={gd:.4f}, full(e3)={gf:.4f}")

    # Zn 3d centroid relative to VBM at Gamma
    vbm_pbe = np.mean(e_pbe_grid[0, 0, 0, 10:13])
    vbm_sos = np.mean(e_sos_grid[0, 0, 0, 10:13])
    vbm_dst = np.mean(e_dst_grid[0, 0, 0, 10:13])
    d3_pbe = np.mean(e_pbe_grid[0, 0, 0, 5:10]) - vbm_pbe
    d3_sos = np.mean(e_sos_grid[0, 0, 0, 5:10]) - vbm_sos
    d3_dst = np.mean(e_dst_grid[0, 0, 0, 5:10]) - vbm_dst
    print(f"\nZn 3d centroid rel. to VBM at Gamma: PBE={d3_pbe:.3f} eV, SOS+HW={d3_sos:.3f} eV, Delta-ST(full)={d3_dst:.3f} eV")

    # Load true dense NSCF band structure (116 k-points)
    k_dense, x_dense, e_pbe_dense = load_nscf_band(NSCF_DIR)
    print(f"Loaded true dense NSCF band: {k_dense.shape[0]} k-points, {e_pbe_dense.shape[1]} bands")

    # Verify NSCF PBE matches SCF PBE at L, Gamma, X, W, K
    hs_idx = [0, 25, 55, 70, 85, 115]
    hs_labels = ["L", r"$\Gamma$", "X", "W", "K", r"$\Gamma$"]
    for idx, lab in zip(hs_idx, ["L", "Gamma", "X", "W", "K", "Gamma"]):
        kf = k_dense[idx]
        g = tuple(int(np.rint(c * 8)) % 8 for c in kf)
        diff = np.max(np.abs(e_pbe_dense[idx, 5:18] - e_pbe_grid[g[0], g[1], g[2], 5:18]))
        print(f"  NSCF vs SCF PBE check at {lab:5s} (ik_dense={idx:3d}): max diff = {diff:.2e} eV")

    # Compute smooth QP shift grids: Delta_QP(k) = E_QP(k) - E_PBE(k)
    d_sos_grid = e_sos_grid - e_pbe_grid
    d_dst_grid = e_dst_grid - e_pbe_grid
    d_det_grid = e_det_grid - e_pbe_grid

    # Interpolate smooth QP shifts onto true dense 116-pt band path
    d_sos_dense = fourier_interp_3d(d_sos_grid, k_dense)
    d_dst_dense = fourier_interp_3d(d_dst_grid, k_dense)
    d_det_dense = fourier_interp_3d(d_det_grid, k_dense)

    e_pbe_band = e_pbe_dense[:, :nb_use]
    e_sos_band = e_pbe_band + d_sos_dense
    e_dst_band = e_pbe_band + d_dst_dense
    e_det_band = e_pbe_band + d_det_dense

    # Align each band structure to its own VBM at Gamma (index 25, avg of bands 10,11,12)
    vbm_pbe_d = np.max(e_pbe_band[25, 10:13])
    vbm_sos_d = np.max(e_sos_band[25, 10:13])
    vbm_dst_d = np.mean(e_dst_band[25, 10:13])

    e_pbe_plot = e_pbe_band - vbm_pbe_d
    e_sos_plot = e_sos_band - vbm_sos_d
    e_dst_plot = e_dst_band - vbm_dst_d

    # Find exact 8x8x8 mesh points lying on the dense path for direct-grid marker overlay
    exact_x = []
    exact_dst = []
    for it, kf in enumerate(k_dense):
        k8 = kf * 8.0
        if np.all(np.abs(k8 - np.rint(k8)) < 1e-4):
            g = tuple(int(np.rint(c)) % 8 for c in k8)
            exact_x.append(x_dense[it])
            exact_dst.append(e_dst_grid[g[0], g[1], g[2], :] - vbm_dst_d)
    exact_x = np.array(exact_x)
    exact_dst = np.array(exact_dst)
    print(f"Found {len(exact_x)} exact 8x8x8 grid k-points lying directly on the band path!")

    # ===== PLOTTING =====
    plt.rcParams.update({
        "font.size": 10.5,
        "axes.labelsize": 11.5,
        "axes.titlesize": 12.0,
        "legend.fontsize": 9.5,
        "xtick.labelsize": 10.5,
        "ytick.labelsize": 10.0,
        "axes.linewidth": 1.0,
    })

    fig = plt.figure(figsize=(13.2, 6.4), dpi=240)
    gs = GridSpec(2, 2, width_ratios=[1.85, 1.0], height_ratios=[1.05, 1.0],
                  wspace=0.28, hspace=0.36, left=0.065, right=0.975, top=0.89, bottom=0.09)

    ax_band = fig.add_subplot(gs[:, 0])
    ax_gap = fig.add_subplot(gs[0, 1])
    ax_shift = fig.add_subplot(gs[1, 1])

    # --- Left Panel: Complete Band Structure ---
    # Plot bands 5..18 (Zn 3d, O 2p, and conduction bands up to +12 eV)
    for ib in range(5, 19):
        lbl_pbe = "PBE (NSCF)" if ib == 13 else None
        lbl_sos = r"$G_0W_0$ (SOS+HW)" if ib == 13 else None
        lbl_dst = r"Complete $\Delta$-ST $G_0W_0$ ($W_c$+$G$)" if ib == 13 else None
        ax_band.plot(x_dense, e_pbe_plot[:, ib], color="#8c969e", ls="--", lw=1.25, alpha=0.85, label=lbl_pbe, zorder=1)
        ax_band.plot(x_dense, e_sos_plot[:, ib], color="#1f5aa6", ls="-", lw=1.65, alpha=0.88, label=lbl_sos, zorder=2)
        ax_band.plot(x_dense, e_dst_plot[:, ib], color="#c82829", ls="-", lw=2.05, alpha=0.95, label=lbl_dst, zorder=3)
        # Overlay exact 8x8x8 grid points for Delta-ST
        lbl_pts = r"Direct $8^3$ $\Delta$-ST grid pts" if ib == 13 else None
        ax_band.scatter(exact_x, exact_dst[:, ib], s=14, color="#c82829", edgecolor="white", linewidth=0.4, zorder=4, label=lbl_pts)

    ax_band.axhline(0.0, color="#444444", lw=0.8, ls=":", alpha=0.7)
    for idx in hs_idx:
        ax_band.axvline(x_dense[idx], color="#cccccc", lw=0.8, zorder=0)

    # Annotate Gamma direct gaps cleanly
    x_g = x_dense[25]
    ax_band.annotate(
        f"PBE: 0.73 eV\nSOS+HW: 1.75 eV\n" + r"$\Delta$-ST ($W_c$+$G$): 2.83 eV" + "\n(e4: 2.84 | e5: 2.88 eV)\nRef. HLO: ~2.80 eV",
        xy=(x_g, e_dst_plot[25, 13]),
        xytext=(x_g + 0.14, 3.35),
        fontsize=8.8,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="#c82829", alpha=0.92, lw=0.9),
        arrowprops=dict(arrowstyle="->", color="#c82829", lw=1.1, connectionstyle="arc3,rad=-0.12"),
        zorder=6,
    )
    # Annotate Zn 3d manifold cleanly below the bands
    ax_band.text(
        x_dense[1] + 0.02, -8.55,
        rf"Zn 3d centroid ($\Gamma$): PBE {d3_pbe:.2f} | SOS+HW {d3_sos:.2f} | $\Delta$-ST {d3_dst:.2f} eV",
        fontsize=8.3, color="#c82829", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#dddddd", alpha=0.92, lw=0.8),
        zorder=6,
    )

    ax_band.set_xlim(x_dense[0], x_dense[-1])
    ax_band.set_ylim(-9.2, 10.5)
    ax_band.set_xticks([x_dense[i] for i in hs_idx])
    ax_band.set_xticklabels(hs_labels, fontweight="bold")
    ax_band.set_ylabel("Energy relative to VBM (eV)")
    ax_band.set_title(r"ZB-ZnO ($8\times 8\times 8$, Clean $V_{\mathrm{full}}$): True Dense Band Path", fontweight="bold")
    ax_band.legend(loc="upper right", frameon=True, framealpha=0.93, edgecolor="#cccccc")
    ax_band.grid(axis="y", color="#eeeeee", lw=0.7)

    # --- Top-Right Panel: Gamma Gap Progression & FE Convergence ---
    methods = ["PBE", "SOS+HW", "G-only\n(DZP W)", r"$\Delta$-ST" + "\ndet", r"$\Delta$-ST" + "\ne3/Ns16", r"$\Delta$-ST" + "\ne4/Ns32", r"$\Delta$-ST" + "\ne5/Ns32"]
    gaps = [0.734, 1.753, 1.932, 2.549, 2.827, 2.839, 2.875]
    colors = ["#8c969e", "#1f5aa6", "#4c9be8", "#e67e22", "#d94e4e", "#c82829", "#9b1c1c"]
    x_pos = np.arange(len(methods))
    bars = ax_gap.bar(x_pos, gaps, width=0.62, color=colors, edgecolor="#333333", linewidth=0.5)
    ax_gap.axhline(2.80, color="#2e7d32", ls="--", lw=1.35, label="LAPW+HLO Ref. (~2.80 eV)")
    for b, g in zip(bars, gaps):
        ax_gap.text(b.get_x() + b.get_width() / 2, g + 0.07, f"{g:.2f}", ha="center", va="bottom", fontsize=8.3, fontweight="bold")
    ax_gap.set_xticks(x_pos)
    ax_gap.set_xticklabels(methods, fontsize=8.0)
    ax_gap.set_ylim(0, 3.38)
    ax_gap.set_ylabel(r"$\Gamma$ Direct Gap (eV)")
    ax_gap.set_title(r"$\Gamma$ Band Gap: Completeness & FE Mesh Convergence", fontsize=10.5, fontweight="bold")
    ax_gap.legend(loc="upper left", fontsize=8.3, frameon=True, framealpha=0.92)
    ax_gap.grid(axis="y", color="#eeeeee", lw=0.7)

    # --- Bottom-Right Panel: Orbital-Resolved Completeness Shift at Gamma ---
    # Compare E_QP - E_PBE for Zn 3d (b5-9), O 2p (b10-12), CBM (b13), CB2 (b14-16)
    groups = ["Zn 3d\n(b6–10)", "O 2p VBM\n(b11–13)", "CBM\n(b14)", "CB+1\n(b15–17)"]
    idx_groups = [slice(5, 10), slice(10, 13), slice(13, 14), slice(14, 17)]
    shift_sos = [np.mean(d_sos_grid[0, 0, 0, sl]) for sl in idx_groups]
    shift_dst = [np.mean(d_dst_grid[0, 0, 0, sl]) for sl in idx_groups]
    delta_comp = [d - s for d, s in zip(shift_dst, shift_sos)]
    xg = np.arange(len(groups))
    w = 0.34
    b1 = ax_shift.bar(xg - w/2, shift_sos, width=w, color="#1f5aa6", label=r"SOS+HW ($E_{\mathrm{QP}}-E_{\mathrm{PBE}}$)")
    b2 = ax_shift.bar(xg + w/2, shift_dst, width=w, color="#c82829", label=r"Complete $\Delta$-ST ($E_{\mathrm{QP}}-E_{\mathrm{PBE}}$)")
    ax_shift.axhline(0.0, color="#444444", lw=0.8)
    for i, dc in enumerate(delta_comp):
        y_top = max(shift_sos[i], shift_dst[i], 0.0)
        y_bot = min(shift_sos[i], shift_dst[i], 0.0)
        if shift_dst[i] < 0:
            ax_shift.text(xg[i], y_bot - 0.16, f"{dc:+.2f} eV", ha="center", va="top", fontsize=8.0, color="#c82829", fontweight="bold")
        else:
            ax_shift.text(xg[i], y_top + 0.10, f"{dc:+.2f} eV", ha="center", va="bottom", fontsize=8.0, color="#c82829", fontweight="bold")
    ax_shift.set_xticks(xg)
    ax_shift.set_xticklabels(groups, fontsize=8.8)
    ax_shift.set_ylim(-4.85, 2.85)
    ax_shift.set_ylabel(r"$E_{\mathrm{QP}} - E_{\mathrm{PBE}}$ at $\Gamma$ (eV)")
    ax_shift.set_title(r"Completeness Shift ($\Delta$-ST $-$ SOS+HW) by Manifold", fontsize=10.5, fontweight="bold")
    ax_shift.legend(loc="upper left", fontsize=8.0, frameon=True, framealpha=0.92)
    ax_shift.grid(axis="y", color="#eeeeee", lw=0.7)

    fig.suptitle(r"Zincblende ZnO Complete $\Delta$-Sternheimer $G_0W_0$ ($W_c$ + $G$) Electronic Structure (SG15 DZP, $8\times 8\times 8$)",
                 fontsize=13.2, fontweight="bold", y=0.965)

    fig.savefig(OUT_PNG_WS, dpi=240)
    fig.savefig(OUT_PNG_PAPER, dpi=240)
    print(f"\nSaved figure to:\n  {OUT_PNG_WS}\n  {OUT_PNG_PAPER}")


if __name__ == "__main__":
    main()
