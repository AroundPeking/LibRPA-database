"""Metal band figures in the style of the metal-GW note.

PBE (dashed teal) and G0W0 (solid red) overlaid, energies relative to the PBE
Fermi level, window-only per-k band reconnection, dots on path points that
belong to the SCF k mesh. Output is SVG with text kept as text.
"""
from __future__ import annotations

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["svg.fonttype"] = "none"
plt.rcParams["font.family"] = "sans-serif"
TEAL, RED, GREY = "#1f9e9e", "#d62728", "#9aa5b1"


def path_coordinate(kfrac: np.ndarray) -> np.ndarray:
    d = np.linalg.norm(np.diff(kfrac, axis=0), axis=1)
    return np.concatenate([[0.0], np.cumsum(d)])


def window_bands(rel: np.ndarray, lo: float, hi: float, index_range=None) -> list[int]:
    if index_range:  # explicit band range of the note; the plot window clips the curves
        return [i for i in range(rel.shape[1]) if index_range[0] <= i <= index_range[1]]
    return [i for i in range(rel.shape[1]) if rel[:, i].min() >= lo and rel[:, i].max() <= hi]
    return bands


def reconnect(rel_ref: np.ndarray | None, rel_target: np.ndarray, sel: list[int]):
    """Per-k energy ordering inside the selected window (database-style reconnection)."""
    out_ref = np.full((rel_target.shape[0], len(sel)), np.nan)
    out_tgt = np.full_like(out_ref, np.nan)
    for ik in range(rel_target.shape[0]):
        out_tgt[ik] = np.sort(rel_target[ik, sel])
        if rel_ref is not None:
            out_ref[ik] = np.sort(rel_ref[ik, sel])
    return out_ref, out_tgt


def mesh_rows(kfrac: np.ndarray, n: int) -> list[int]:
    scaled = np.round(kfrac * n, 6)
    return [ik for ik in range(kfrac.shape[0]) if np.all(np.abs(scaled[ik] - np.round(scaled[ik])) < 1e-6)]


def direction_changes(kfrac: np.ndarray) -> list[int]:
    rows = [0]
    for ik in range(1, len(kfrac) - 1):
        a, b = kfrac[ik] - kfrac[ik - 1], kfrac[ik + 1] - kfrac[ik]
        if np.linalg.norm(a) > 1e-9 and np.linalg.norm(b) > 1e-9 and np.linalg.norm(a / np.linalg.norm(a) - b / np.linalg.norm(b)) > 1e-3:
            rows.append(ik)
    rows.append(len(kfrac) - 1)
    return sorted(set(rows))


HS = {"\u0393": (0, 0, 0), "X": (.5, 0, .5), "W": (.5, .25, .75), "L": (.5, .5, .5), "K": (.375, .375, .75),
      "M": (.5, 0, 0), "S": (.5, .5, 0), "Y": (0, .5, 0)}


def nearest_label(k) -> str:
    best, name = 9.0, ""
    for label, v in HS.items():
        d = np.linalg.norm(np.subtract(k, v))
        if d < best:
            best, name = d, label
    return name if best < 0.03 else ""


def metal_band_svg(kfrac, ks_rel, gw_rel, ef_note, ticks, window, lo, hi, bands, mesh, labels, title, fmt="svg"):
    """Return SVG text. ticks: [(row, label)]; mesh: rows on the SCF grid."""
    x = path_coordinate(kfrac)
    ref, tgt = reconnect(ks_rel, gw_rel, bands)
    fig, ax = plt.subplots(figsize=(7.0, 4.8))
    for n in range(ref.shape[1] if ref is not None else tgt.shape[1]):
        if ref is not None:
            ax.plot(x, ref[:, n], color=TEAL, ls="--", lw=1.2, label=(labels[0] if (n == 0 and len(labels) > 1) else None))
        ax.plot(x, tgt[:, n], color=RED, ls="-", lw=1.4, label=labels[-1] if n == 0 else None)
    if mesh:
        for n in range(tgt.shape[1]):
            ax.plot(x[mesh], tgt[mesh, n], ls="none", marker="o", ms=3.0, color=RED)
            if ref is not None:
                ax.plot(x[mesh], ref[mesh, n], ls="none", marker="o", ms=3.0, color=TEAL)
    for row, label in ticks:
        ax.axvline(x[row], color=GREY, lw=0.9, alpha=0.7)
    ax.axhline(0.0, color=GREY, lw=0.9, ls=":")
    ax.set_xticks([x[row] for row, _ in ticks], [label for _, label in ticks])
    ax.set_xlim(x[0], x[-1]); ax.set_ylim(lo, hi)
    ax.set_xlabel("k-path"); ax.set_ylabel("E - E$_F$ (eV)")
    ax.set_title(title, fontsize=11)
    ax.legend(loc="best", fontsize=9, framealpha=0.9)
    fig.tight_layout()
    from io import StringIO
    if fmt == "png":
        fig.savefig(window[3], dpi=110, format="png"); plt.close(fig); return ""
    buf = StringIO(); fig.savefig(buf, format="svg"); plt.close(fig)
    return buf.getvalue()


# ---- database-standard single-method figure (style of scripts/plot_bands.py) ----
import html
import math

METAL_STYLE = {"KS": ("#00A6B4", "9 5"), "EXX": ("#222222", "11 4 2 4"), "GW": ("#E64B35", "")}


def metal_ranks(rel: np.ndarray, lo: float, hi: float, semicore_cutoff: float | None = None):
    """Bands entirely inside the window (and above the semicore cutoff); per-k energy rank inside that set."""
    bands = [i for i in range(rel.shape[1]) if rel[:, i].min() >= lo and rel[:, i].max() <= hi
             and not (semicore_cutoff is not None and rel[:, i].max() < semicore_cutoff)]
    ranks = np.sort(rel[:, bands], axis=1)
    return bands, ranks.T


def render_metal_svg(ranks: np.ndarray, nk: int, method: str, title: str, ticks, lo: float, hi: float,
                     mesh_rows_: list[int], subtitle: str = "Window-only energy-rank display; energies relative to the PBE Fermi level") -> str:
    color, dash = METAL_STYLE[method]
    width, height = 1080, 740
    left, right, top, bottom = 105, 1045, 88, 636
    xmap = lambda i: left + (i - 1) / max(nk - 1, 1) * (right - left)
    ymap = lambda e: top + (hi - e) / (hi - lo) * (bottom - top)
    font = 'font-family="Times New Roman, DejaVu Serif, serif"'
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="{left}" y="42" {font} font-size="29" font-weight="bold">{html.escape(title)} | {method}</text>',
             f'<defs><clipPath id="metal-clip"><rect x="{left}" y="{top}" width="{right-left}" height="{bottom-top}"/></clipPath></defs>',
             f'<text x="{left}" y="68" {font} font-size="17" fill="#555555">{html.escape(subtitle)}</text>']
    step_target = (hi - lo) / 6
    power = 10 ** math.floor(math.log10(step_target))
    step = next(s * power for s in (1, 2, 2.5, 5, 10) if s * power >= step_target)
    for i in range(math.ceil(lo / step) * 2, math.floor(hi / step) * 2 + 1):
        value = i * step / 2
        y = ymap(value)
        major = i % 2 == 0
        if major:
            parts.append(f'<line x1="{left}" y1="{y:.3f}" x2="{right}" y2="{y:.3f}" stroke="#dddddd" stroke-width="1"/>')
            parts.append(f'<text x="{left-13}" y="{y+7:.3f}" text-anchor="end" {font} font-size="21">{value:g}</text>')
        length = 8 if major else 4
        for origin, end in ((left, left + length), (right, right - length)):
            parts.append(f'<line x1="{origin}" y1="{y:.3f}" x2="{end}" y2="{y:.3f}" stroke="black" stroke-width="1.8"/>')
    for row, label in ticks:
        x = xmap(row + 1)
        parts.append(f'<line x1="{x:.3f}" y1="{top}" x2="{x:.3f}" y2="{bottom}" stroke="#aaaaaa" stroke-width="1.4"/>')
        parts.append(f'<text x="{x:.3f}" y="{bottom+29}" text-anchor="middle" {font} font-size="24">{html.escape(label)}</text>')
        for y, end in ((top, top + 8), (bottom, bottom - 8)):
            parts.append(f'<line x1="{x:.3f}" y1="{y}" x2="{x:.3f}" y2="{end}" stroke="black" stroke-width="1.8"/>')
    parts.append(f'<line x1="{left}" y1="{ymap(0):.3f}" x2="{right}" y2="{ymap(0):.3f}" stroke="#888888" stroke-width="1.2" stroke-dasharray="7 5"/>')
    for rank, column in enumerate(ranks, 1):
        points, drawing = [], False
        for k, value in enumerate(column):
            if not math.isfinite(value):
                drawing = False
                continue
            points.append(f'{"M" if not drawing else "L"}{xmap(k):.3f},{ymap(value):.3f}')
            drawing = True
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        if points:
            parts.append(f'<path id="{method}-rank-{rank}" d="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2.5"{dash_attr} clip-path="url(#metal-clip)"/>')
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    dots = []
    for column in ranks:
        for row in mesh_rows_:
            if row < nk and math.isfinite(column[row]):
                dots.append(f'<circle cx="{xmap(row):.3f}" cy="{ymap(column[row]):.3f}" r="6.0"/>')
    if dots:
        parts.append(f'<g id="{method}-grid-dots" fill="{color}" clip-path="url(#metal-clip)">' + "".join(dots) + '</g>')
    parts.extend([f'<rect x="{left}" y="{top}" width="{right-left}" height="{bottom-top}" fill="none" stroke="black" stroke-width="2.5"/>',
                  f'<text x="{(left+right)/2}" y="{bottom+64}" text-anchor="middle" {font} font-size="24">native k-point index</text>',
                  f'<text x="31" y="{(top+bottom)/2}" text-anchor="middle" transform="rotate(-90 31 {(top+bottom)/2})" {font} font-size="25">E − E<tspan baseline-shift="sub" font-size="18">F</tspan> (eV)</text>',
                  f'<rect x="{right-190}" y="{top+13}" width="177" height="46" fill="white" stroke="black" stroke-width="1.7"/>',
                  f'<line x1="{right-178}" y1="{top+36}" x2="{right-116}" y2="{top+36}" stroke="{color}" stroke-width="2.5"{dash_attr}/>',
                  (f'<circle cx="{right-147}" cy="{top+36}" r="6.0" fill="{color}"/>' if dots else ''),
                  f'<text x="{right-102}" y="{top+43}" {font} font-size="23">{method}</text>',
                  f'<line x1="{right-178}" y1="{top+50}" x2="{right-116}" y2="{top+50}" stroke="#888888" stroke-width="1.2" stroke-dasharray="7 5"/>',
                  f'<text x="{right-102}" y="{top+57}" {font} font-size="23">E<tspan baseline-shift="sub" font-size="16">F</tspan></text>', '</svg>'])
    return "\n".join(parts) + "\n"


HS_2D = {"\u0393": (0, 0, 0), "M": (.5, 0, 0), "K": (1 / 3, 1 / 3, 0)}
HS_3D = {"\u0393": (0, 0, 0), "X": (.5, 0, .5), "W": (.5, .25, .75), "L": (.5, .5, .5), "K": (.375, .375, .75)}


def hs_ticks(kfrac: np.ndarray, table: dict) -> list[tuple[int, str]]:
    """Rows (0-based) of the high-symmetry points, read from the actual path coordinates.

    Consecutive rows that repeat the same point (shared segment endpoints) are merged
    into one tick placed between them.
    """
    hits = []
    for ik, k in enumerate(kfrac):
        for label, v in table.items():
            if np.allclose(k, v, atol=1e-4):
                hits.append((ik, label))
    merged = []  # [label, first row, last row]
    for ik, label in hits:
        if merged and merged[-1][0] == label and ik - merged[-1][2] <= 1:
            merged[-1][2] = ik
        else:
            merged.append([label, ik, ik])
    return [(int(round((a + b) / 2)), label) for label, a, b in merged]


def metal_window(rel: np.ndarray, minimum: int = 10, semicore_cutoff: float | None = None) -> tuple[float, float]:
    """Window grown from the bands crossing the Fermi level alternately below and above,
    until at least `minimum` bands lie fully inside. Bands entirely below `semicore_cutoff`
    (deep semicore states) are never selected."""
    tops, bottoms = rel.max(axis=0), rel.min(axis=0)
    excluded = {i for i in range(rel.shape[1]) if semicore_cutoff is not None and tops[i] < semicore_cutoff}
    rel = rel[:, [i for i in range(rel.shape[1]) if i not in excluded]] if excluded else rel
    tops, bottoms = rel.max(axis=0), rel.min(axis=0)
    chosen = {i for i in range(rel.shape[1]) if bottoms[i] <= 1e-3 and tops[i] >= -1e-3}
    lo = min(bottoms[i] for i in chosen)
    hi = max(tops[i] for i in chosen)
    turn = "below"
    while len(chosen) < min(minimum, rel.shape[1]):
        def side(name):
            if name == "below":
                opts = [(lo - b, i) for i, (b, tp) in enumerate(zip(bottoms, tops)) if i not in chosen and tp <= hi]
            else:
                opts = [(tp - hi, i) for i, (b, tp) in enumerate(zip(bottoms, tops)) if i not in chosen and b >= lo]
            return min(opts) if opts else None
        # Alternate strictly below/above so the window stays centred on the Fermi level;
        # a side whose next band lies more than 20 eV away (a core level) is skipped.
        order_ = [turn, "above" if turn == "below" else "below"]
        pick = None
        for name in order_:
            candidate = side(name)
            if candidate and candidate[0] <= 20.0:
                pick = candidate
                turn = "above" if name == "below" else "below"
                break
        if pick is None:
            rest = [c for c in (side("below"), side("above")) if c]
            if not rest:
                rest = [(i, i) for i in range(rel.shape[1]) if i not in chosen]
                if not rest:
                    break
                i = rest[0][1]
                lo, hi = min(lo, bottoms[i]), max(hi, tops[i])
                chosen.add(i)
                continue
            i = min(rest)[1]
        else:
            i = pick[1]
        lo, hi = min(lo, bottoms[i]), max(hi, tops[i])
        chosen.add(i)
    return float(lo), float(hi)
    return lo, hi
