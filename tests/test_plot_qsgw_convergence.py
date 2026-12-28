#!/usr/bin/env python3
"""Unit tests for standardized QSGW convergence and spin-polarized frontier plotting."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import plot_bands as pb  # noqa: E402
import plot_qsgw_convergence as pq  # noqa: E402


SINGLE_ITER_DAT = """\
# iter max_delta_eV residual_l2_Ha residual_max_Ha efermi_eV gap_eV electron_count beta converged
0 0 0 0 7.433532 2.328135 58 1.0 0
1 7.654461 13.492028 0.280241 7.841040 5.797841 58 1.0 0
"""

MULTI_ITER_DAT = """\
# iter max_delta_eV residual_l2_Ha residual_max_Ha efermi_eV gap_eV electron_count beta converged
0 0 0 0 7.43 2.328 58 1.0 0
1 7.654 13.492 0.280 7.84 5.798 58 1.0 0
2 1.420 2.150 0.045 7.91 6.210 58 0.5 0
3 0.280 0.340 0.008 7.93 6.315 58 0.5 0
4 0.0007 0.0012 0.0001 7.93 6.334 58 0.5 1
"""

METALLIC_DAT = """\
# iter max_delta_eV residual_l2_Ha residual_max_Ha efermi_eV gap_eV electron_count beta converged
0 0 0 0 7.00 0 58 1.0 0
1 7.654 13.492 0.280 7.84 0 58 1.0 0
2 1.420 2.150 0.045 7.91 0 58 0.5 0
3 0.280 0.340 0.008 7.93 0 58 0.5 0
4 0.0007 0.0012 0.0001 7.93 0 58 0.5 1
5 0.0005 0.0010 0.0001 7.93 0 58 0.5 1
"""


class TestPlotQSGWConvergence(unittest.TestCase):
    def test_parse_rejects_invalid_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.dat"
            p.write_text("# header only\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                pq.parse_qsgw_iterations(p)

            p.write_text("0 0 0 0 7.0 2.0 10 1.0 0\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                pq.parse_qsgw_iterations(p)

            p.write_text("0 0 0 0 7.0 2.0 10 1.0 0\n1 NaN 1.0 0.1 7.1 5.0 10 1.0 0\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                pq.parse_qsgw_iterations(p)

    def test_single_and_multi_iteration_svg_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for name, content, expected_layout in (
                ("single", SINGLE_ITER_DAT, "single_panel_iter1"),
                ("multi", MULTI_ITER_DAT, "two_panel_convergence"),
            ):
                dat = tmp_path / f"{name}.dat"
                out = tmp_path / f"{name}.svg"
                dat.write_text(content, encoding="utf-8")
                cmd = [
                    sys.executable,
                    str(ROOT / "scripts/plot_qsgw_convergence.py"),
                    str(dat),
                    "--output", str(out),
                    "--calculation-id", f"test-{name}",
                    "--input-sha256", "a" * 64,
                    "--title", "MnF2",
                    "--ks-label", "PBE",
                    "--tol-ev", "0.001",
                ]
                subprocess.run(cmd, check=True, capture_output=True)
                first_svg = out.read_bytes()
                first_json = out.with_suffix(".json").read_bytes()

                # Byte-idempotent on re-run
                subprocess.run(cmd, check=True, capture_output=True)
                self.assertEqual(out.read_bytes(), first_svg)
                self.assertEqual(out.with_suffix(".json").read_bytes(), first_json)

                text = first_svg.decode("utf-8")
                root = ET.fromstring(first_svg)
                self.assertEqual(root.get("width"), "1080")
                self.assertEqual(root.get("height"), "740")
                self.assertNotIn("<style", text)
                self.assertIn("Times New Roman, DejaVu Serif, serif", text)
                self.assertIn("#00A6B4", text)
                self.assertIn("#E64B35", text)

                meta = json.loads(first_json.decode("utf-8"))
                self.assertEqual(meta["layout"], expected_layout)
                self.assertEqual(meta["calculation_id"], f"test-{name}")
                self.assertEqual(len(meta["iterations"]), 2 if name == "single" else 5)

    def test_metallic_zero_gap_uses_fermi_level_curve(self) -> None:
        """A gap_eV = 0 series must plot the evolving E_F, not a dead-flat gap."""
        with tempfile.TemporaryDirectory() as tmp:
            dat = Path(tmp) / "metallic.dat"
            dat.write_text(METALLIC_DAT, encoding="utf-8")
            rows = pq.parse_qsgw_iterations(dat)
        svg, layout = pq.render_qsgw_convergence_svg(rows, "Metal")
        self.assertEqual(layout, "two_panel_convergence")
        root = ET.fromstring(svg.encode("utf-8"))
        curve = next(el for el in root.iter() if el.get("id") == "qsgw-gap-curve")
        ys = [float(v.split(",")[1]) for v in (curve.get("d") or "").replace("M", " ").replace("L", " ").split()]
        # Top panel spans y = 88 .. 396; demand comfortable interior padding.
        self.assertTrue(all(150 < y < 360 for y in ys), ys)
        # The whole point: the curve must actually move with the iteration.
        self.assertGreater(max(ys) - min(ys), 60, ys)
        markers = [el for el in root.iter() if (el.get("id") or "").startswith("qsgw-iter-")]
        self.assertEqual(len(markers), len(rows))
        self.assertTrue(all(88 < float(el.get("cy")) < 396 for el in markers))
        # The panel must say what is plotted and why the gap is absent.
        self.assertIn("Metallic: E", svg)
        self.assertIn("Fermi level E", svg)
        self.assertIn("QSGW E<tspan", svg)
        self.assertIn('baseline-shift="sub" font-size="16">F</tspan> (eV)', svg)
        self.assertIn("7.930 eV", svg)
        self.assertIn('text-anchor="end"', svg)
        # A regenerated figure is byte-identical on the second render.
        self.assertEqual(svg, pq.render_qsgw_convergence_svg(rows, "Metal")[0])

    def test_spin_frontier_svg_breaks_at_discontinuity(self) -> None:
        xs = [float(i) for i in range(1, 7)]
        kpts = [[-0.5, 0.5, 0.0], [0.0, 0.0, 0.0], [0.5, 0.5, 0.0],
                [0.5, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.5, 0.0]]
        occs = [[1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0] for _ in xs]
        e_up = [[-1.2, -0.5, -0.05, 5.8, 6.5, 7.2, 8.0] for _ in xs]
        e_dn = [[-1.2, -0.4, -0.05, 6.0, 6.6, 7.2, 8.0] for _ in xs]
        t1 = pb.BandTable(xs, e_up, occs, list(range(1, 7)), kpts)
        t2 = pb.BandTable(xs, e_dn, occs, list(range(1, 7)), kpts)
        a1 = pb.analyze_frontier(t1)
        a2 = pb.analyze_frontier(t2)
        labels = [{"x": 1.0, "label": "M′"}, {"x": 2.0, "label": "Γ"}, {"x": 3.0, "label": "M"},
                  {"x": 4.0, "label": "X"}, {"x": 5.0, "label": "Γ"}, {"x": 6.0, "label": "Y"}]
        svg = pb.render_spin_frontier_svg(t1, a1, t2, a2, labels, "MnF2", "QSGW",
                                          grid_kpoints=[1, 2, 3, 4, 5, 6], break_after_indices=(3,))
        root = ET.fromstring(svg.encode("utf-8"))
        self.assertEqual(root.get("width"), "1080")
        self.assertEqual(root.get("height"), "740")
        self.assertNotIn("<style", svg)
        # Every rendered band path must contain two M subpaths due to break after index 3
        paths = [el for el in root.iter() if el.tag.endswith("path") and "rank-" in (el.get("id") or "")]
        self.assertEqual(len(paths), 14)
        for p in paths:
            self.assertEqual((p.get("d") or "").count("M"), 2)


if __name__ == "__main__":
    unittest.main()
