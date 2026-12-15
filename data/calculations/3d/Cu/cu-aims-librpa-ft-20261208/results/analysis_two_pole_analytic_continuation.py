"""Two-pole SK rational analytic continuation (port of LibRPA AnalyContTwoPole) and QP solve."""
from __future__ import annotations

import numpy as np


def two_pole_fit(xs, data, n_iter=10, weight_scale=2.0):
    """Return (p0, p1, q1, q2) of Sigma(z) = (p0 + p1 z) / (1 + q1 z + q2 z^2)."""
    xs = np.asarray(xs, dtype=complex)
    f = np.asarray(data, dtype=complex)
    scale = np.max(np.abs(f))
    if scale == 0:
        return 0j, 0j, 0j, 0j
    wt = 1.0 / (1.0 + weight_scale * np.abs(xs.imag))
    q_val = np.ones_like(xs)
    sol = None
    for _ in range(max(1, n_iter)):
        s = wt / np.maximum(np.abs(q_val), 1.0e-6)
        z2 = xs * xs
        A = np.stack([s, s * xs, -s * f * xs, -s * f * z2], axis=1)
        sol = np.linalg.lstsq(A, s * f, rcond=None)[0]
        q_val = 1 + sol[2] * xs + sol[3] * z2
    return tuple(sol)


def two_pole_eval(p, x):
    p0, p1, q1, q2 = p
    return (p0 + p1 * x) / (1 + q1 * x + q2 * x * x)


def solve_qp(p, e0, e_fermi, e_init, diff_init=1e-3, thres=1e-5, n_iter_max=10000, damp_max=0.1):
    """Damped fixed-point QP solve (LibRPA qpe_solver_pade_self_consistent, adaptive damping)."""
    damp_min = 1e-4
    damp = damp_max
    e_trial_last = e_init
    abs_diff_last = np.inf
    diff_last = np.nan
    n_stall = 0
    diff = diff_init
    force_max = False
    e_qp_this, sigc_this = e_init, 0j
    for n_iter in range(1, n_iter_max + 1):
        damp_this = damp_max if force_max else damp
        force_max = False
        n_backtrack = 12
        for i in range(n_backtrack + 1):
            e_trial = e_trial_last + damp_this * diff
            sigc_this = two_pole_eval(p, e_trial - e_fermi)
            e_qp_this = e0 + sigc_this.real
            abs_diff = abs(e_qp_this - e_trial)
            worse = np.isfinite(abs_diff_last) and (not np.isfinite(abs_diff) or abs_diff > abs_diff_last)
            if not worse or damp_this <= damp_min or i == n_backtrack:
                break
            damp_this = max(damp_min, 0.5 * damp_this)
        diff = e_qp_this - e_trial
        damp = damp_this
        e_trial_last = e_trial
        if abs_diff < thres:
            return e_qp_this, sigc_this, 0
        if not np.isfinite(abs_diff):
            return e_qp_this, sigc_this, 1
        sign_changed = np.isfinite(diff_last) and diff * diff_last < 0
        if sign_changed:
            damp = max(damp_min, 0.5 * damp); n_stall = 0
        elif abs_diff < abs_diff_last:
            damp = min(damp_max, max(damp_min, 1.25 * damp)); n_stall = 0
        elif damp <= damp_min and np.isfinite(abs_diff_last):
            n_stall += 1
            if n_stall >= 8:
                damp = damp_max; force_max = True; n_stall = 0
        else:
            n_stall = 0
        diff_last, abs_diff_last = diff, abs_diff
    return e_qp_this, sigc_this, 1


def read_self_energy(path):
    """Return (freqs, sigc[k, band, freq]) from LibRPA self_energy_omega.dat."""
    tokens = open(path).read().split()
    nfreq, nspin, nk, nb = (int(tokens[0]), int(tokens[1]), int(tokens[2]), int(tokens[3]))
    pos = 4
    freqs = np.array([float(tokens[pos + i]) for i in range(nfreq)]); pos += nfreq
    vals = np.array([float(v) for v in tokens[pos:pos + nk * nb * nfreq * 2]])
    vals = vals.reshape(nk, nb, nfreq, 2)
    return freqs, vals[..., 0] + 1j * vals[..., 1]
