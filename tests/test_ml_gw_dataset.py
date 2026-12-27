"""Tests for the ML-GW training-dataset catalog, builder, and MCP tools."""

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


class MlGwDatasetCatalogTests(unittest.TestCase):
    def test_builder_check_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_ml_gw_dataset.py"), "--check"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("OK:", proc.stdout)

    def test_catalog_shape(self) -> None:
        data = json.loads((ROOT / "database" / "ml-gw" / "dataset.json").read_text(encoding="utf-8"))
        self.assertEqual(data["section"], "ml-gw-dataset")
        self.assertEqual(data["counts"]["total"], 122)
        self.assertEqual(data["counts"]["train"] + data["counts"]["val"] + data["counts"]["test"], 122)
        self.assertEqual(data["counts"]["monolayer"] + data["counts"]["bilayer"], 122)
        self.assertEqual(data["source"]["cluster"], "df_dcu")
        self.assertGreater(data["g0w0_transitions"].get("G-K", 0), 90)
        ids = [c["id"] for c in data["configs"]]
        self.assertEqual(len(ids), len(set(ids)))
        for config in data["configs"]:
            self.assertEqual(config["twist_angle_deg"], 0)
            self.assertEqual(config["provenance"]["cluster"], "df_dcu")
            self.assertEqual(len(config["provenance"]["energy_qp_sha256"]), 64)
            self.assertEqual({f["role"] for f in config["files"]},
                             {"structure", "bands_json", "dft_input", "kpoints", "gw_input",
                              "pseudopotential", "nao_basis"})
            setup = config["ab_initio_setup"]
            self.assertEqual(setup["functional"], "PBE")
            self.assertEqual(setup["ecutwfc_ry"], 120)
            self.assertEqual(setup["nbands"], config["norb"])
            self.assertTrue(setup["kmesh"].startswith("×".join(str(x) for x in config["k_mesh"])))

    def test_reproducibility_manifest(self) -> None:
        data = json.loads((ROOT / "database" / "ml-gw" / "dataset.json").read_text(encoding="utf-8"))
        repro = data["reproducibility"]
        self.assertEqual(len(repro["shared_inputs"]), 5)
        names = {Path(item["path"]).name for item in repro["shared_inputs"]}
        self.assertEqual(names, {"Mo.upf", "S.upf", "Mo_14e-4s2p2d1f-27-abf256.orb",
                                 "S_6e-2s2p2d1f-25-abf298.orb", "librpa.in"})
        for item in [*repro["shared_inputs"], repro["input_manifest"]]:
            path = ROOT / item["path"]
            self.assertTrue(path.is_file(), item["path"])
            self.assertEqual(len(item["sha256"]), 64)
        self.assertEqual(len(repro["recipe"]), 4)
        manifest = json.loads((ROOT / "data" / "ml-gw" / "dataset" / "inputs_manifest.json").read_text())
        self.assertEqual(len(manifest["configs"]), 122)
        for cfg in manifest["configs"]:
            self.assertEqual(cfg["input_parameters"]["ecutwfc"], "120")
            self.assertEqual(int(cfg["input_parameters"]["nbands"]), 77 if cfg["kpt_mesh"][0] == 12 else 154)


class MlGwDatasetMcpToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_url = os.environ.get("LIBRPA_DB_ML_GW_DATASET_URL")
        os.environ["LIBRPA_DB_ML_GW_DATASET_URL"] = str(ROOT / "database" / "ml-gw" / "dataset.json")
        server._ml_gw_dataset_cache["data"] = None
        server._ml_gw_dataset_cache["fetched"] = 0.0
        server._ml_gw_dataset_cache["url"] = None

    def tearDown(self) -> None:
        if self._old_url is None:
            os.environ.pop("LIBRPA_DB_ML_GW_DATASET_URL", None)
        else:
            os.environ["LIBRPA_DB_ML_GW_DATASET_URL"] = self._old_url
        server._ml_gw_dataset_cache["data"] = None
        server._ml_gw_dataset_cache["url"] = None

    def test_list_and_filters(self) -> None:
        all_configs = server.tool_list_ml_gw_dataset_configs({})
        self.assertEqual(all_configs["section"], "ML-GW dataset")
        self.assertEqual(all_configs["count"], 122)
        self.assertGreaterEqual(all_configs["g0w0_transitions"]["G-K"], 90)
        self.assertEqual(len(all_configs["reproducibility"]["shared_inputs"]), 5)
        self.assertTrue(all("INPUT" in c["input_files"] and "KPT" in c["input_files"]
                            for c in all_configs["configs"]))
        only_1l = server.tool_list_ml_gw_dataset_configs({"layers": 1})
        self.assertEqual(only_1l["count"], 10)
        only_test = server.tool_list_ml_gw_dataset_configs({"split": "test"})
        self.assertEqual(only_test["count"], 2)
        gk = server.tool_list_ml_gw_dataset_configs({"g0w0_transition": "G-K", "layers": 2})
        self.assertGreater(gk["count"], 90)
        self.assertTrue(all(c["g0w0_transition"] == "G-K" for c in gk["configs"]))

    def test_get_config(self) -> None:
        config = server.tool_get_ml_gw_dataset_config({"config_id": "case_00_1l_eq"})
        self.assertEqual(config["layers"], 1)
        self.assertEqual(config["split"], "train")
        self.assertAlmostEqual(config["metrics"]["pbe"]["gap_ev"], 1.6645, places=4)
        self.assertEqual(config["metrics"]["pbe"]["transition"], "G-K")
        self.assertAlmostEqual(config["metrics"]["g0w0"]["gap_ev"], 2.40809, places=4)
        self.assertEqual(config["metrics"]["g0w0"]["transition"], "K-K")
        self.assertIn("#/ml-gw/dataset/case_00_1l_eq", config["page_url"])
        self.assertEqual(config["ab_initio_setup"]["nbands"], 77)
        self.assertEqual(len(config["reproducibility"]["shared_inputs"]), 5)
        self.assertTrue(all(f["url"] for f in config["reproducibility"]["shared_inputs"]))
        self.assertIn("librpa.in", {f["name"] for f in config["files"]})
        with self.assertRaises(KeyError):
            server.tool_get_ml_gw_dataset_config({"config_id": "does-not-exist"})

    def test_get_bands_and_windowing(self) -> None:
        full = server.tool_get_ml_gw_dataset_bands({"config_id": "case_10_2l_2h_eq"})
        self.assertTrue(full["sha256_verified"])
        self.assertEqual(len(full["s_path"]), full["n_kpoints"])
        self.assertEqual(len(full["bands_pbe"]), full["n_kpoints"])
        self.assertEqual(len(full["bands_g0w0"][0]), full["n_bands_returned"])
        windowed = server.tool_get_ml_gw_dataset_bands(
            {"config_id": "case_10_2l_2h_eq", "method": "g0w0", "emin_ev": -0.5, "emax_ev": 2.4}
        )
        self.assertNotIn("bands_pbe", windowed)
        self.assertGreater(windowed["n_bands_returned"], 0)

    def test_resources(self) -> None:
        res_all = server._read_resource("librpa://ml-gw-dataset")
        parsed_all = json.loads(res_all["contents"][0]["text"])
        self.assertEqual(parsed_all["count"], 122)
        res_one = server._read_resource("librpa://ml-gw-dataset/case_00_1l_eq")
        parsed_one = json.loads(res_one["contents"][0]["text"])
        self.assertEqual(parsed_one["stacking"], "1H")


if __name__ == "__main__":
    unittest.main()
