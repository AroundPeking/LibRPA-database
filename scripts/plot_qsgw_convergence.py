#!/usr/bin/env python3
"""Parse LibRPA QSGW iteration logs and render standardized database convergence SVGs.

Standard-library only. Visual language matches ``scripts/plot_bands.py``:
- 1080x740 white-background SVG with explicit inline presentation attributes
  (no CSS <style> classes, so static SVG renderers and CI gates agree).
- Times New Roman / DejaVu Serif typography, 2.5 px black frame, 1.8 px inward
  major/minor ticks on all four sides, #dddddd horizontal gridlines.
- Database method palette: Iter 0 (KS/DFT) in cyan (#00A6B4) with dashed
  baseline; QSGW (Iter >= 1) in vermilion (#E64B35) solid line + filled dots;
  convergence residuals in black (#222222) and deep indigo (#393F94).
- Adaptive layout:
  * Single completed QSGW iteration (max_iter == 1): clean single-panel
    gap-evolution figure with compact serif diagnostics box.
  * Multi-iteration (max_iter >= 2): stacked two-panel figure sharing an
    integer iteration axis (top: band gap E_g in eV, or Fermi level E_F for
    metallic runs where E_g is identically zero; bottom: log10 residuals
    max |Delta eps| in eV and ||R||_2 in Ha with optional tolerance line).
    Metallic runs swap the flat gap panel for the E_F evolution so the panel
    shows the same self-consistent change that the archived band tables do.
- The final-gap label is right-anchored inside the frame, never over the legend.
- Always emits a deterministic JSON audit sidecar with source SHA-256 and
  verbatim parsed iteration rows.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
from pathlib import Path

FONT_ATTR = 'font-family="Times New Roman, DejaVu Serif, serif"'
KS_COLOR = "#00A6B4"
QSGW_COLOR = "#E64B35"
DELTA_COLOR = "#222222"
RESIDUAL_COLOR = "#393F94"

EXPECTED_COLUMNS = (
    "iter",
    "max_delta_eV",
    "residual_l2_Ha",
    "residual_max_Ha",
    "efermi_eV",
    "gap_eV",
    "electron_count",
    "beta",
    "converged",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_qsgw_iterations(path: Path) -> list[dict]:
    """Parse LibRPA ``qsgw_iterations.dat`` strictly and return verbatim rows."""
    rows: list[dict] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if len(fields) < 9:
            raise ValueError(
                f"{path.name}:{line_no}: expected at least 9 columns "
                f"({', '.join(EXPECTED_COLUMNS)}), found {len(fields)}"
            )
        try:
            iter_val = int(fields[0])
            max_delta_ev = float(fields[1])
            residual_l2_ha = float(fields[2])
            residual_max_ha = float(fields[3])
            efermi_ev = float(fields[4])
            gap_ev = float(fields[5])
            electron_count = float(fields[6])
            beta = float(fields[7])
            converged_int = int(fields[8])
        except ValueError as exc:
            raise ValueError(f"{path.name}:{line_no}: non-numeric field") from exc

        floats = (max_delta_ev, residual_l2_ha, residual_max_ha, efermi_ev, gap_ev, electron_count, beta)
        if any(not math.isfinite(val) for val in floats):
            raise ValueError(f"{path.name}:{line_no}: non-finite numeric value")
        if iter_val < 0:
            raise ValueError(f"{path.name}:{line_no}: iteration index must be non-negative")
        if rows and iter_val <= rows[-1]["iter"]:
            raise ValueError(f"{path.name}:{line_no}: iteration indices must strictly increase")
        if converged_int not in (0, 1):
            raise ValueError(f"{path.name}:{line_no}: converged flag must be 0 or 1")

        rows.append({
            "iter": iter_val,
            "max_delta_ev": max_delta_ev,
            "residual_l2_ha": residual_l2_ha,
            "residual_max_ha": residual_max_ha,
            "efermi_ev": efermi_ev,
            "gap_ev": gap_ev,
            "electron_count": electron_count,
            "beta": beta,
            "converged": bool(converged_int),
        })

    if not rows:
        raise ValueError(f"{path.name}: contains no iteration rows")
    if not any(row["iter"] >= 1 for row in rows):
        raise ValueError(f"{path.name}: requires at least one completed QSGW iteration (iter >= 1)")
    return rows


def _nice_step(span: float, target_ticks: int = 5) -> float:
    raw = max(span, 1e-6) / max(target_ticks, 1)
    power = 10.0 ** math.floor(math.log10(raw))
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        if mult * power >= raw:
            return mult * power
    return 10.0 * power


def _gap_y_bounds(gaps: list[float], single_iter: bool) -> tuple[float, float, float]:
    """Bounds for the top-panel linear axis (E_g, or E_F for metallic runs)."""
    gmin, gmax = min(gaps), max(gaps)
    # A constant series (e.g. a metallic run whose E_g is identically zero)
    # would otherwise land exactly on the 2.5 px bottom frame: the clip path
    # hides half of every marker and the top panel looks empty. Constant
    # series get a fixed window around the value instead, so the curve sits
    # well inside the panel and reads as intentional.
    if gmax - gmin <= 1e-6:
        step = _nice_step(1.0, 5)
        lower = math.floor((gmin - 0.3) / step) * step
        upper = math.ceil((gmax + 0.7) / step) * step
        return lower, upper, step
    span = max(gmax - gmin, 0.5)
    pad_low = max(0.45, 0.22 * span) if single_iter else max(0.35, 0.16 * span)
    pad_high = max(0.65, 0.28 * span) if single_iter else max(0.45, 0.20 * span)
    lower = max(0.0, gmin - pad_low) if gmin >= 0 else gmin - pad_low
    upper = gmax + pad_high
    step = _nice_step(upper - lower, 5 if single_iter else 4)
    lower = math.floor(lower / step) * step
    upper = math.ceil(upper / step) * step
    if upper - lower < step:
        upper = lower + step
    return lower, upper, step


def _draw_linear_y_axis(parts: list[str], left: float, right: float, top: float, bottom: float,
                        lower: float, upper: float, step: float) -> None:
    ymap = lambda v: top + (upper - v) / (upper - lower) * (bottom - top)
    first = math.ceil(lower / step - 1e-9)
    last = math.floor(upper / step + 1e-9)
    for i in range(first * 2, last * 2 + 1):
        val = i * step / 2.0
        if val < lower - 1e-9 or val > upper + 1e-9:
            continue
        y = ymap(val)
        major = (i % 2 == 0)
        if major:
            if abs(y - top) > 1.0 and abs(y - bottom) > 1.0:
                parts.append(f'<line x1="{left}" y1="{y:.3f}" x2="{right}" y2="{y:.3f}" stroke="#dddddd" stroke-width="1"/>')
            parts.append(f'<text x="{left - 13}" y="{y + 7:.3f}" text-anchor="end" {FONT_ATTR} font-size="21">{val:g}</text>')
        length = 8 if major else 4
        for origin, end in ((left, left + length), (right, right - length)):
            parts.append(f'<line x1="{origin}" y1="{y:.3f}" x2="{end}" y2="{y:.3f}" stroke="black" stroke-width="1.8"/>')


def _render_single_panel(rows: list[dict], title: str, subtitle: str,
                         ks_label: str, tol_ev: float | None) -> str:
    width, height = 1080, 740
    left, right, top, bottom = 105, 1045, 88, 636
    gaps = [r["gap_ev"] for r in rows]
    lower, upper, step = _gap_y_bounds(gaps, single_iter=True)

    xlow, xhigh = -0.35, 1.48
    xmap = lambda x: left + (x - xlow) / (xhigh - xlow) * (right - left)
    ymap = lambda v: top + (upper - v) / (upper - lower) * (bottom - top)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{left}" y="42" {FONT_ATTR} font-size="29" font-weight="bold">{html.escape(title)} | QSGW Convergence</text>',
        f'<text x="{left}" y="68" {FONT_ATTR} font-size="17" fill="#555555">{html.escape(subtitle)}</text>',
        f'<defs><clipPath id="qsgw-clip"><rect x="{left}" y="{top}" width="{right - left}" height="{bottom - top}"/></clipPath></defs>',
    ]

    _draw_linear_y_axis(parts, left, right, top, bottom, lower, upper, step)

    # X-axis ticks (0 and 1) with vertical guide lines matching plot_bands.py
    tick_specs = [(0, f"0 ({ks_label})"), (1, "1 (QSGW)")]
    for xval, label in tick_specs:
        x = xmap(xval)
        parts.append(f'<line x1="{x:.3f}" y1="{top}" x2="{x:.3f}" y2="{bottom}" stroke="#aaaaaa" stroke-width="1.4"/>')
        parts.append(f'<text x="{x:.3f}" y="{bottom + 31}" text-anchor="middle" {FONT_ATTR} font-size="23">{html.escape(label)}</text>')
        for y0, y1 in ((top, top + 8), (bottom, bottom - 8)):
            parts.append(f'<line x1="{x:.3f}" y1="{y0}" x2="{x:.3f}" y2="{y1}" stroke="black" stroke-width="1.8"/>')

    row0 = next((r for r in rows if r["iter"] == 0), None)
    row1 = next(r for r in rows if r["iter"] >= 1)

    # Dashed KS reference baseline
    if row0 is not None:
        y0 = ymap(row0["gap_ev"])
        parts.append(
            f'<line id="ks-baseline" x1="{left}" y1="{y0:.3f}" x2="{right}" y2="{y0:.3f}" '
            f'stroke="{KS_COLOR}" stroke-width="1.8" stroke-dasharray="9 5" clip-path="url(#qsgw-clip)"/>'
        )
        # Connecting segment Iter 0 -> Iter 1
        x0, x1 = xmap(row0["iter"]), xmap(row1["iter"])
        y1 = ymap(row1["gap_ev"])
        parts.append(
            f'<path id="qsgw-gap-curve" d="M{x0:.3f},{y0:.3f} L{x1:.3f},{y1:.3f}" '
            f'fill="none" stroke="{QSGW_COLOR}" stroke-width="2.8" clip-path="url(#qsgw-clip)"/>'
        )
        # Subtle delta bracket to the right of Iter 1 with generous right margin
        bx = x1 + 26
        ymid = 0.5 * (y0 + y1)
        delta_gap = row1["gap_ev"] - row0["gap_ev"]
        parts.append(f'<line x1="{bx:.3f}" y1="{y0:.3f}" x2="{bx:.3f}" y2="{y1:.3f}" stroke="#555555" stroke-width="1.4" stroke-dasharray="4 3"/>')
        parts.append(f'<line x1="{bx - 6:.3f}" y1="{y0:.3f}" x2="{bx + 6:.3f}" y2="{y0:.3f}" stroke="#555555" stroke-width="1.4"/>')
        parts.append(f'<line x1="{bx - 6:.3f}" y1="{y1:.3f}" x2="{bx + 6:.3f}" y2="{y1:.3f}" stroke="#555555" stroke-width="1.4"/>')
        parts.append(
            f'<text x="{bx + 11:.3f}" y="{ymid + 6:.3f}" text-anchor="start" {FONT_ATTR} font-size="19" fill="#333333">'
            f'ΔE<tspan dy="4" font-size="14">g</tspan><tspan dy="-4"> = {delta_gap:+.3f} eV</tspan></text>'
        )

        # Iter 0 point and label
        parts.append(f'<circle id="qsgw-iter-0" cx="{x0:.3f}" cy="{y0:.3f}" r="8.0" fill="{KS_COLOR}" stroke="black" stroke-width="1.5"/>')
        parts.append(
            f'<text x="{x0:.3f}" y="{y0 - 17:.3f}" text-anchor="middle" {FONT_ATTR} font-size="21" font-weight="bold" fill="{KS_COLOR}">'
            f'{row0["gap_ev"]:.3f} eV</text>'
        )

    # Iter 1 point and label
    x1, y1 = xmap(row1["iter"]), ymap(row1["gap_ev"])
    parts.append(f'<circle id="qsgw-iter-1" cx="{x1:.3f}" cy="{y1:.3f}" r="8.0" fill="{QSGW_COLOR}" stroke="black" stroke-width="1.5"/>')
    parts.append(
        f'<text x="{x1:.3f}" y="{y1 - 17:.3f}" text-anchor="middle" {FONT_ATTR} font-size="21" font-weight="bold" fill="{QSGW_COLOR}">'
        f'{row1["gap_ev"]:.3f} eV</text>'
    )

    # Outer frame
    parts.append(f'<rect x="{left}" y="{top}" width="{right - left}" height="{bottom - top}" fill="none" stroke="black" stroke-width="2.5"/>')

    # Axis titles
    parts.append(f'<text x="{(left + right) / 2:.1f}" y="{bottom + 66}" text-anchor="middle" {FONT_ATTR} font-size="24">QSGW iteration</text>')
    parts.append(
        f'<text x="31" y="{(top + bottom) / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 31 {(top + bottom) / 2:.1f})" {FONT_ATTR} font-size="25">'
        f'Band gap E<tspan baseline-shift="sub" font-size="18">g</tspan> (eV)</text>'
    )

    # Crisp black-bordered white legend box (top-left, guaranteed clear for rising gap)
    lx, ly, lw, lh = left + 16, top + 14, 248, 76
    parts.extend([
        f'<rect x="{lx}" y="{ly}" width="{lw}" height="{lh}" fill="white" stroke="black" stroke-width="1.7"/>',
        f'<line x1="{lx + 14}" y1="{ly + 24}" x2="{lx + 68}" y2="{ly + 24}" stroke="{KS_COLOR}" stroke-width="2.2" stroke-dasharray="9 5"/>',
        f'<circle cx="{lx + 41}" cy="{ly + 24}" r="5.5" fill="{KS_COLOR}" stroke="black" stroke-width="1.2"/>',
        f'<text x="{lx + 80}" y="{ly + 31}" {FONT_ATTR} font-size="19">Iter 0 ({html.escape(ks_label)})</text>',
        f'<line x1="{lx + 14}" y1="{ly + 54}" x2="{lx + 68}" y2="{ly + 54}" stroke="{QSGW_COLOR}" stroke-width="2.6"/>',
        f'<circle cx="{lx + 41}" cy="{ly + 54}" r="5.5" fill="{QSGW_COLOR}" stroke="black" stroke-width="1.2"/>',
        f'<text x="{lx + 80}" y="{ly + 61}" {FONT_ATTR} font-size="19">QSGW (Iter {row1["iter"]})</text>',
    ])

    # Crisp black-bordered white diagnostics box (bottom-right)
    status_str = "Converged" if row1["converged"] else "In progress (Iter 1)"
    diag_lines = [
        f"max |Δε| = {row1['max_delta_ev']:.3f} eV",
        f"‖R‖₂ = {row1['residual_l2_ha']:.3f} Ha",
        f"Status: {status_str}",
    ]
    if tol_ev is not None:
        diag_lines.insert(2, f"Tolerance = {tol_ev:g} eV")
    dw = 278
    dh = 22 + 24 * len(diag_lines)
    dx, dy = right - dw - 16, bottom - dh - 14
    parts.append(f'<rect x="{dx}" y="{dy}" width="{dw}" height="{dh}" fill="white" stroke="black" stroke-width="1.7"/>')
    for idx, line in enumerate(diag_lines):
        parts.append(
            f'<text x="{dx + 14}" y="{dy + 26 + idx * 24}" {FONT_ATTR} font-size="17" fill="#222222">{html.escape(line)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def _render_multi_panel(rows: list[dict], title: str, subtitle: str,
                        ks_label: str, tol_ev: float | None) -> str:
    width, height = 1080, 740
    left, right = 105, 1045
    top1, bottom1 = 88, 396
    top2, bottom2 = 424, 636

    iters = [r["iter"] for r in rows]
    max_iter = max(iters)
    xlow, xhigh = min(iters) - 0.3, max_iter + 0.3
    xmap = lambda x: left + (x - xlow) / (xhigh - xlow) * (right - left)

    gaps = [r["gap_ev"] for r in rows]
    # Metallic runs have no band gap: every gap_eV is exactly 0. Drawing that
    # constant series as the headline quantity makes the whole self-consistent
    # calculation look frozen even though the archived KS / G0W0 / QSGW band
    # tables differ strongly. Use the Fermi level (also logged per iteration)
    # as the top-panel observable instead and state explicitly that E_g = 0.
    metallic = all(abs(g) <= 1e-9 for g in gaps)
    top_key = "efermi_ev" if metallic else "gap_ev"
    top_values = [r[top_key] for r in rows]
    g_low, g_high, g_step = _gap_y_bounds(top_values, single_iter=False)
    ymap1 = lambda v: top1 + (g_high - v) / (g_high - g_low) * (bottom1 - top1)

    qsgw_rows = [r for r in rows if r["iter"] >= 1]
    pos_vals = [v for r in qsgw_rows for v in (r["max_delta_ev"], r["residual_l2_ha"]) if v > 0]
    if tol_ev is not None and tol_ev > 0:
        pos_vals.append(tol_ev)
    if not pos_vals:
        pos_vals = [1e-4, 1.0]
    log_min = math.floor(math.log10(min(pos_vals))) - 0.3
    log_max = math.ceil(math.log10(max(pos_vals))) + 0.3
    if log_max - log_min < 1.5:
        log_min -= 0.5
        log_max += 0.5
    ymap2 = lambda v: top2 + (log_max - math.log10(v)) / (log_max - log_min) * (bottom2 - top2)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{left}" y="42" {FONT_ATTR} font-size="29" font-weight="bold">{html.escape(title)} | QSGW Convergence</text>',
        f'<text x="{left}" y="68" {FONT_ATTR} font-size="17" fill="#555555">{html.escape(subtitle)}</text>',
        f'<defs>'
        f'<clipPath id="qsgw-clip-top"><rect x="{left}" y="{top1}" width="{right - left}" height="{bottom1 - top1}"/></clipPath>'
        f'<clipPath id="qsgw-clip-bot"><rect x="{left}" y="{top2}" width="{right - left}" height="{bottom2 - top2}"/></clipPath>'
        f'</defs>',
    ]

    # Top panel Y-axis
    _draw_linear_y_axis(parts, left, right, top1, bottom1, g_low, g_high, g_step)

    # Bottom panel log10 Y-axis
    dec_first = math.ceil(log_min)
    dec_last = math.floor(log_max)
    for exp in range(dec_first, dec_last + 1):
        y = ymap2(10.0 ** exp)
        if abs(y - top2) > 1.0 and abs(y - bottom2) > 1.0:
            parts.append(f'<line x1="{left}" y1="{y:.3f}" x2="{right}" y2="{y:.3f}" stroke="#dddddd" stroke-width="1"/>')
        parts.append(
            f'<text x="{left - 13}" y="{y + 7:.3f}" text-anchor="end" {FONT_ATTR} font-size="20">'
            f'10<tspan dy="-7" font-size="13">{exp}</tspan></text>'
        )
        for origin, end in ((left, left + 8), (right, right - 8)):
            parts.append(f'<line x1="{origin}" y1="{y:.3f}" x2="{end}" y2="{y:.3f}" stroke="black" stroke-width="1.8"/>')

    # Shared integer X ticks on both panels
    stride = 1 if max_iter <= 12 else max(2, math.ceil(max_iter / 10))
    tick_iters = [i for i in iters if i % stride == 0 or i == max_iter]
    for it in tick_iters:
        x = xmap(it)
        for pt, pb in ((top1, bottom1), (top2, bottom2)):
            parts.append(f'<line x1="{x:.3f}" y1="{pt}" x2="{x:.3f}" y2="{pb}" stroke="#eeeeee" stroke-width="1.2"/>')
            for y0, y1 in ((pt, pt + 7), (pb, pb - 7)):
                parts.append(f'<line x1="{x:.3f}" y1="{y0}" x2="{x:.3f}" y2="{y1}" stroke="black" stroke-width="1.8"/>')
        label = f"0 ({ks_label})" if it == 0 else str(it)
        parts.append(f'<text x="{x:.3f}" y="{bottom2 + 30}" text-anchor="middle" {FONT_ATTR} font-size="22">{html.escape(label)}</text>')

    # Top panel: KS baseline + QSGW polyline & dots (E_g, or E_F for metals)
    row0 = next((r for r in rows if r["iter"] == 0), None)
    if row0 is not None:
        y0 = ymap1(row0[top_key])
        parts.append(
            f'<line id="ks-baseline" x1="{left}" y1="{y0:.3f}" x2="{right}" y2="{y0:.3f}" '
            f'stroke="{KS_COLOR}" stroke-width="1.6" stroke-dasharray="9 5" clip-path="url(#qsgw-clip-top)"/>'
        )
    # Keep the historical element id: it is the top-panel primary curve, which
    # switches from the gap to E_F for metallic runs.
    gap_d = " ".join(
        f'{"M" if idx == 0 else "L"}{xmap(r["iter"]):.3f},{ymap1(r[top_key]):.3f}'
        for idx, r in enumerate(rows)
    )
    parts.append(f'<path id="qsgw-gap-curve" d="{gap_d}" fill="none" stroke="{QSGW_COLOR}" stroke-width="2.6" clip-path="url(#qsgw-clip-top)"/>')
    for r in rows:
        cx, cy = xmap(r["iter"]), ymap1(r[top_key])
        color = KS_COLOR if r["iter"] == 0 else QSGW_COLOR
        parts.append(f'<circle id="qsgw-iter-{r["iter"]}" cx="{cx:.3f}" cy="{cy:.3f}" r="6.5" fill="{color}" stroke="black" stroke-width="1.3" clip-path="url(#qsgw-clip-top)"/>')
    # Annotate the final value. Anchor the label to the right inside the frame:
    # centred on the last point it used to spill past the right spine (and,
    # for flat metallic curves, over the legend box).
    last_row = rows[-1]
    label_x = min(xmap(last_row["iter"]) + 6, right - 14)
    label_y = ymap1(last_row[top_key]) - 14
    if label_y < top1 + 22:
        label_y = ymap1(last_row[top_key]) + 26
    parts.append(
        f'<text x="{label_x:.3f}" y="{label_y:.3f}" '
        f'text-anchor="end" {FONT_ATTR} font-size="19" font-weight="bold" fill="{QSGW_COLOR}">'
        f'{last_row[top_key]:.3f} eV</text>'
    )
    if metallic:
        parts.append(
            f'<text x="{left + 16}" y="{top1 + 30}" {FONT_ATTR} font-size="19" fill="#555555">'
            f'Metallic: E<tspan baseline-shift="sub" font-size="14">g</tspan> = 0 eV; '
            f'Fermi level E<tspan baseline-shift="sub" font-size="14">F</tspan> shown</text>'
        )

    # Bottom panel: tolerance line + max_delta_eV & residual_l2_Ha
    if tol_ev is not None and tol_ev > 0:
        yt = ymap2(tol_ev)
        parts.append(
            f'<line id="qsgw-tolerance" x1="{left}" y1="{yt:.3f}" x2="{right}" y2="{yt:.3f}" '
            f'stroke="#777777" stroke-width="1.5" stroke-dasharray="6 4" clip-path="url(#qsgw-clip-bot)"/>'
        )
    delta_pts = [(r["iter"], r["max_delta_ev"]) for r in qsgw_rows if r["max_delta_ev"] > 0]
    if delta_pts:
        dd = " ".join(f'{"M" if i == 0 else "L"}{xmap(it):.3f},{ymap2(v):.3f}' for i, (it, v) in enumerate(delta_pts))
        parts.append(f'<path id="qsgw-max-delta" d="{dd}" fill="none" stroke="{DELTA_COLOR}" stroke-width="2.3" clip-path="url(#qsgw-clip-bot)"/>')
        for it, v in delta_pts:
            cx, cy = xmap(it), ymap2(v)
            parts.append(f'<rect x="{cx - 5:.3f}" y="{cy - 5:.3f}" width="10" height="10" fill="{DELTA_COLOR}" clip-path="url(#qsgw-clip-bot)"/>')

    res_pts = [(r["iter"], r["residual_l2_ha"]) for r in qsgw_rows if r["residual_l2_ha"] > 0]
    if res_pts:
        rd = " ".join(f'{"M" if i == 0 else "L"}{xmap(it):.3f},{ymap2(v):.3f}' for i, (it, v) in enumerate(res_pts))
        parts.append(f'<path id="qsgw-residual-l2" d="{rd}" fill="none" stroke="{RESIDUAL_COLOR}" stroke-width="2.2" stroke-dasharray="9 5" clip-path="url(#qsgw-clip-bot)"/>')
        for it, v in res_pts:
            cx, cy = xmap(it), ymap2(v)
            parts.append(f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="5.5" fill="{RESIDUAL_COLOR}" clip-path="url(#qsgw-clip-bot)"/>')

    # Panel frames
    parts.append(f'<rect x="{left}" y="{top1}" width="{right - left}" height="{bottom1 - top1}" fill="none" stroke="black" stroke-width="2.5"/>')
    parts.append(f'<rect x="{left}" y="{top2}" width="{right - left}" height="{bottom2 - top2}" fill="none" stroke="black" stroke-width="2.5"/>')

    # Axis labels
    parts.append(f'<text x="{(left + right) / 2:.1f}" y="{bottom2 + 65}" text-anchor="middle" {FONT_ATTR} font-size="24">QSGW iteration</text>')
    top_axis_label = ('E<tspan baseline-shift="sub" font-size="16">F</tspan> (eV)'
                      if metallic else
                      'E<tspan baseline-shift="sub" font-size="16">g</tspan> (eV)')
    parts.append(
        f'<text x="31" y="{(top1 + bottom1) / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 31 {(top1 + bottom1) / 2:.1f})" {FONT_ATTR} font-size="23">'
        f'{top_axis_label}</text>'
    )
    parts.append(
        f'<text x="31" y="{(top2 + bottom2) / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 31 {(top2 + bottom2) / 2:.1f})" {FONT_ATTR} font-size="21">Residual</text>'
    )

    # Top-panel legend (bottom-right)
    top_series_legend = ("QSGW E<tspan baseline-shift=\"sub\" font-size=\"13\">F</tspan>"
                         if metallic else "QSGW gap")
    lx1, ly1 = right - 235, bottom1 - 74
    parts.extend([
        f'<rect x="{lx1}" y="{ly1}" width="220" height="62" fill="white" stroke="black" stroke-width="1.6"/>',
        f'<line x1="{lx1 + 12}" y1="{ly1 + 21}" x2="{lx1 + 56}" y2="{ly1 + 21}" stroke="{KS_COLOR}" stroke-width="2.0" stroke-dasharray="9 5"/>',
        f'<circle cx="{lx1 + 34}" cy="{ly1 + 21}" r="5" fill="{KS_COLOR}" stroke="black" stroke-width="1.1"/>',
        f'<text x="{lx1 + 66}" y="{ly1 + 27}" {FONT_ATTR} font-size="17">Iter 0 ({html.escape(ks_label)})</text>',
        f'<line x1="{lx1 + 12}" y1="{ly1 + 45}" x2="{lx1 + 56}" y2="{ly1 + 45}" stroke="{QSGW_COLOR}" stroke-width="2.4"/>',
        f'<circle cx="{lx1 + 34}" cy="{ly1 + 45}" r="5" fill="{QSGW_COLOR}" stroke="black" stroke-width="1.1"/>',
        f'<text x="{lx1 + 66}" y="{ly1 + 51}" {FONT_ATTR} font-size="17">'
        f'{top_series_legend}</text>',
    ])

    # Bottom-panel legend (top-right)
    lx2, ly2 = right - 250, top2 + 12
    parts.extend([
        f'<rect x="{lx2}" y="{ly2}" width="235" height="62" fill="white" stroke="black" stroke-width="1.6"/>',
        f'<line x1="{lx2 + 12}" y1="{ly2 + 21}" x2="{lx2 + 56}" y2="{ly2 + 21}" stroke="{DELTA_COLOR}" stroke-width="2.2"/>',
        f'<rect x="{lx2 + 29}" y="{ly2 + 16}" width="10" height="10" fill="{DELTA_COLOR}"/>',
        f'<text x="{lx2 + 66}" y="{ly2 + 27}" {FONT_ATTR} font-size="17">max |Δε| (eV)</text>',
        f'<line x1="{lx2 + 12}" y1="{ly2 + 45}" x2="{lx2 + 56}" y2="{ly2 + 45}" stroke="{RESIDUAL_COLOR}" stroke-width="2.1" stroke-dasharray="9 5"/>',
        f'<circle cx="{lx2 + 34}" cy="{ly2 + 45}" r="5" fill="{RESIDUAL_COLOR}"/>',
        f'<text x="{lx2 + 66}" y="{ly2 + 51}" {FONT_ATTR} font-size="17">‖R‖₂ (Ha)</text>',
    ])

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_qsgw_convergence_svg(
    rows: list[dict],
    title: str,
    ks_label: str = "PBE",
    tol_ev: float | None = None,
    subtitle: str | None = None,
) -> tuple[str, str]:
    """Render standardized QSGW convergence SVG and return ``(svg_text, layout_name)``."""
    max_iter = max(r["iter"] for r in rows)
    if subtitle is None:
        if max_iter == 1:
            subtitle = f"Quasiparticle band gap vs. iteration (Iter 0 = {ks_label}; Iter 1 archived)"
        else:
            subtitle = f"Quasiparticle band gap and self-consistency residuals across {max_iter} iterations"
    if max_iter == 1:
        return _render_single_panel(rows, title, subtitle, ks_label, tol_ev), "single_panel_iter1"
    return _render_multi_panel(rows, title, subtitle, ks_label, tol_ev), "two_panel_convergence"


def build_sidecar(
    rows: list[dict],
    calculation_id: str,
    input_sha256: str,
    iterations_path: Path,
    layout: str,
    tol_ev: float | None = None,
) -> dict:
    row0 = next((r for r in rows if r["iter"] == 0), None)
    final_row = rows[-1]
    return {
        "schema_version": 1,
        "calculation_id": calculation_id,
        "input_sha256": input_sha256,
        "iterations_path": iterations_path.name,
        "iterations_sha256": _sha256(iterations_path),
        "layout": layout,
        "iteration_count": final_row["iter"],
        "converged": final_row["converged"],
        "ks_gap_ev": row0["gap_ev"] if row0 is not None else None,
        "final_qsgw_gap_ev": final_row["gap_ev"],
        "delta_gap_ev": (final_row["gap_ev"] - row0["gap_ev"]) if row0 is not None else None,
        "tolerance_ev": tol_ev,
        "iterations": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iterations", type=Path, help="Path to LibRPA qsgw_iterations.dat")
    parser.add_argument("--output", type=Path, required=True, help="Output .svg file path")
    parser.add_argument("--calculation-id", required=True)
    parser.add_argument("--input-sha256", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--ks-label", default="PBE", help="Mean-field label for Iter 0 (default: PBE)")
    parser.add_argument("--subtitle", help="Optional custom subtitle line")
    parser.add_argument("--tol-ev", type=float, help="Optional eigenvalue convergence tolerance in eV")
    args = parser.parse_args()

    if args.output.suffix.lower() != ".svg":
        parser.error("QSGW convergence output must be .svg")

    rows = parse_qsgw_iterations(args.iterations)
    svg_text, layout = render_qsgw_convergence_svg(
        rows,
        title=args.title,
        ks_label=args.ks_label,
        tol_ev=args.tol_ev,
        subtitle=args.subtitle,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(svg_text, encoding="utf-8")

    sidecar = build_sidecar(
        rows,
        calculation_id=args.calculation_id,
        input_sha256=args.input_sha256,
        iterations_path=args.iterations,
        layout=layout,
        tol_ev=args.tol_ev,
    )
    args.output.with_suffix(".json").write_text(
        json.dumps(sidecar, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"QSGW convergence figure written: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
