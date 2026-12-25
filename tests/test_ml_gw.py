"""Tests for the standalone ML-GW catalog builder and MCP tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "mcp"))

import server  # noqa: E402


class MlGwCatalogTests(unittest.TestCase):
    def test_build_ml_gw_check_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_ml_gw.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("OK:", proc.stdout)


class MlGwMcpToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_url = os.environ.get("LIBRPA_DB_ML_GW_URL")
        os.environ["LIBRPA_DB_ML_GW_URL"] = str(ROOT / "database" / "ml-gw" / "data.json")
        server._ml_gw_cache["data"] = None
        server._ml_gw_cache["fetched"] = 0.0
        server._ml_gw_cache["url"] = None

    def tearDown(self) -> None:
        if self._old_url is None:
            os.environ.pop("LIBRPA_DB_ML_GW_URL", None)
        else:
            os.environ["LIBRPA_DB_ML_GW_URL"] = self._old_url
        server._ml_gw_cache["data"] = None
        server._ml_gw_cache["url"] = None

    def test_list_ml_gw_cases_and_filters(self) -> None:
        all_cases = server.tool_list_ml_gw_cases({})
        self.assertEqual(all_cases["section"], "ML-GW")
        self.assertEqual(len(all_cases["models"]), 1)
        self.assertEqual(all_cases["count"], 8)
        ids = {c["id"] for c in all_cases["cases"]}
        self.assertEqual(
            ids,
            {
                "mos2-2l-twist-21p79-3r",
                "mos2-2l-twist-21p79-2h",
                "mos2-2l-twist-13p17-3r",
                "mos2-2l-twist-9p43-3r",
                "mos2-2l-twist-7p34-3r",
                "mos2-2l-twist-6p01-3r",
                "mos2-2l-twist-5p09-3r",
                "mos2-2l-twist-4p41-3r",
            },
        )

        only_2h = server.tool_list_ml_gw_cases({"stacking": "2H"})
        self.assertEqual(only_2h["count"], 1)
        self.assertEqual(only_2h["cases"][0]["id"], "mos2-2l-twist-21p79-2h")

        small_angle = server.tool_list_ml_gw_cases({"twist_angle_max": 15.0})
        self.assertEqual(small_angle["count"], 6)
        self.assertEqual(
            {c["id"] for c in small_angle["cases"]},
            {
                "mos2-2l-twist-13p17-3r",
                "mos2-2l-twist-9p43-3r",
                "mos2-2l-twist-7p34-3r",
                "mos2-2l-twist-6p01-3r",
                "mos2-2l-twist-5p09-3r",
                "mos2-2l-twist-4p41-3r",
            },
        )

    def test_get_ml_gw_case(self) -> None:
        case = server.tool_get_ml_gw_case({"case_id": "mos2-2l-twist-21p79-3r"})
        self.assertEqual(case["natoms"], 42)
        self.assertEqual(case["norb"], 1078)
        self.assertAlmostEqual(case["metrics"]["ml_gw"]["ind_gap_ev"], 1.9700, places=4)
        self.assertEqual(case["model"]["id"], "hamgnngw-v8p1-ep386")
        roles = {f["role"] for f in case["files"]}
        self.assertTrue({"structure", "bands_json", "figure"} <= roles)
        self.assertIn("#/ml-gw/mos2-2l-twist-21p79-3r", case["page_url"])

        with self.assertRaises(KeyError):
            server.tool_get_ml_gw_case({"case_id": "does-not-exist"})

    def test_get_ml_gw_bands_and_windowing(self) -> None:
        full = server.tool_get_ml_gw_bands({"case_id": "mos2-2l-twist-13p17-3r"})
        self.assertTrue(full["sha256_verified"])
        self.assertGreaterEqual(full["n_kpoints"], 40)
        self.assertEqual(full["n_bands_returned"], full["n_bands_total"])
        self.assertEqual(len(full["bands_pbe"]), full["n_kpoints"])
        self.assertEqual(len(full["bands_ml_gw"]), full["n_kpoints"])
        self.assertEqual(len(full["bands_ml_gw"][0]), full["n_bands_returned"])

        windowed = server.tool_get_ml_gw_bands(
            {
                "case_id": "mos2-2l-twist-13p17-3r",
                "method": "ml_gw",
                "emin_ev": -0.5,
                "emax_ev": 2.4,
            }
        )
        self.assertNotIn("bands_pbe", windowed)
        self.assertIn("bands_ml_gw", windowed)
        self.assertGreater(windowed["n_bands_returned"], 0)
        self.assertLessEqual(windowed["n_bands_returned"], full["n_bands_total"])

    def test_ml_gw_resources(self) -> None:
        res_all = server._read_resource("librpa://ml-gw")
        parsed_all = json.loads(res_all["contents"][0]["text"])
        self.assertEqual(parsed_all["count"], 8)

        res_one = server._read_resource("librpa://ml-gw/mos2-2l-twist-21p79-2h")
        parsed_one = json.loads(res_one["contents"][0]["text"])
        self.assertEqual(parsed_one["stacking"], "2H-like")


if __name__ == "__main__":
    unittest.main()
