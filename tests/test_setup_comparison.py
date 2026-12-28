"""Regressions for the declared-input setup used by the "what differs" panel.

Same-material uploads must be distinguishable by the settings their archived
control files actually declare. These are the facts the frontend diffs: no
inference about which setting caused a numerical difference is made here.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MNF2_SETUPS = {
    "mnf2-qsgw-k669-20261215": ("pbe", "10"),
    "mnf2-qsgw-hse06-k669-20261227": ("hse", "8"),
    "mnf2-qsgw-pbe0-k669-20261227": ("pbe0", "8"),
}


class SetupComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = ROOT / "scripts/library.py"
        sys.path.insert(0, str(script.parent))
        spec = importlib.util.spec_from_file_location("library", script)
        cls.lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lib)

    def test_published_catalog_declares_the_mnf2_starting_points_and_hartree_setting(self):
        catalog = json.loads((ROOT / "database/data.json").read_text())
        calcs = {r["id"]: r for r in catalog["calculations"]}
        for rid, (functional, iterations) in MNF2_SETUPS.items():
            with self.subTest(record=rid):
                setup = calcs[rid]["calculation_setup"]
                self.assertEqual(setup["dft_functional"], functional)
                self.assertEqual(setup["qsgw_max_iter"], iterations)
                # All three QSGW runs keep the Hartree potential fixed; the
                # differences between them are not Hartree self-consistency.
                self.assertEqual(setup["qsgw_update_hartree"], "f")
                self.assertNotIn("pseudo_dir", setup)
                self.assertNotIn("orbital_dir", setup)
        fingerprints = {calcs[rid]["structure_identity"]["sha256"] for rid in MNF2_SETUPS}
        self.assertEqual(len(fingerprints), 1, "the three runs are same-structure calculations")

    def test_lightweight_catalog_keeps_the_setup_for_the_detail_page_peers(self):
        full = json.loads((ROOT / "database/data.json").read_text())
        light = json.loads((ROOT / "database/catalog/calculations.json").read_text())
        by_id = {r["id"]: r for r in full["calculations"]}
        light_by_id = {r["id"]: r for r in light["records"]}
        for rid in MNF2_SETUPS:
            self.assertIn(rid, light_by_id)
            self.assertEqual(light_by_id[rid]["calculation_setup"], by_id[rid]["calculation_setup"])
            self.assertEqual(light_by_id[rid]["calculation_setup_derived"], by_id[rid]["calculation_setup_derived"])
            self.assertNotIn("files", light_by_id[rid])

    def test_declarations_are_parsed_from_abacus_input_and_librpa_in_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inputs").mkdir()
            (root / "inputs/INPUT").write_text(
                "INPUT_PARAMETERS\ndft_functional hse\necutwfc 120\npseudo_dir ../pp\n", encoding="utf-8")
            (root / "inputs/librpa.in").write_text(
                "task = qsgw\nqsgw_update_hartree = f\nqsgw_max_iter = 8\n", encoding="utf-8")
            (root / "inputs/STRU").write_text("irrelevant structure\n", encoding="utf-8")
            case = {"files": {"inputs": [
                {"path": "inputs/INPUT"}, {"path": "inputs/librpa.in"}, {"path": "inputs/STRU"},
            ]}}
            setup = self.lib._declared_setup(root, case)
        self.assertEqual(setup, {
            "dft_functional": "hse", "ecutwfc": "120", "task": "qsgw",
            "qsgw_max_iter": "8", "qsgw_update_hartree": "f",
        })

    def test_conflicting_declarations_keep_every_value_instead_of_guessing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inputs").mkdir()
            (root / "inputs/INPUT_scf").write_text("dft_functional pbe\n", encoding="utf-8")
            (root / "inputs/INPUT_band").write_text("dft_functional hse\n", encoding="utf-8")
            case = {"files": {"inputs": [
                {"path": "inputs/INPUT_scf"}, {"path": "inputs/INPUT_band"},
            ]}}
            setup = self.lib._declared_setup(root, case)
        self.assertEqual(setup["dft_functional"], ["pbe", "hse"])

    def test_published_catalog_separates_recovered_metadata_from_declarations(self):
        catalog = json.loads((ROOT / "database/data.json").read_text())
        calcs = {r["id"]: r for r in catalog["calculations"]}
        recovered = 0
        for rid, record in calcs.items():
            declared = record["calculation_setup"]
            derived = record["calculation_setup_derived"]
            self.assertFalse(set(declared) & set(derived), f"{rid}: a declaration must not be restated as derived")
            self.assertTrue(set(derived) <= self.lib.SETUP_DERIVED_KEYS)
            recovered += bool(derived)
        self.assertGreater(recovered, 100, "historical imports recover settings from published metadata")
        # The MnF2 QSGW mesh is not guessed: it matches the published scale.
        mnf2 = calcs["mnf2-qsgw-hse06-k669-20261227"]
        self.assertEqual(mnf2["calculation_setup_derived"]["k_mesh"], "6×6×9")
        self.assertEqual(mnf2["computational_scale"]["k_grid"], [6, 6, 9])
        # Historical table imports did not retain full inputs; the SCF mesh is
        # recovered from their archived band provenance instead.
        table = calcs["cuinp2se6-table-gw"]
        self.assertNotIn("k_mesh", table["calculation_setup"])
        self.assertEqual(table["calculation_setup_derived"]["k_mesh"], "8×8×1")

    def test_recovered_settings_come_from_provenance_and_small_logs_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "results").mkdir()
            (root / "logs").mkdir()
            (root / "results/band_window_and_provenance.json").write_text(
                json.dumps({"scf_mesh": [8, 8, 1]}), encoding="utf-8")
            (root / "results/producer_assets_receipt.json").write_text(
                json.dumps({"references": [{"role": "pp", "declared_name": "../assets/Cu/pp.upf"}]}), encoding="utf-8")
            (root / "logs/gw_stdout.log").write_text(
                "Source code Git hash     : 368191bebf055986648b12e6983da865af14edaa\n"
                "Commit: a61d907 (Wed Nov 18 17:00:10 2026 +0800)\n", encoding="utf-8")
            case = {
                "computational_scale": {"k_grid": [6, 6, 9], "nfreq": 16},
                "spin_polarized": True, "spin_orbit": False,
                "auxiliary_basis": {"mode": "otf_2c_lri_generated",
                                    "note": "ABACUS (exx_abfs_mode=otf_2c_lri, exx_otf_eps_cut=1e-5, n_aux=1184)."},
                "workflow": {"qsgw_iterations_completed": 8, "qsgw_max_iter_requested": 8},
                "files": {
                    "results": [{"path": "results/band_window_and_provenance.json"},
                                {"path": "results/producer_assets_receipt.json"}],
                    "logs": [{"path": "logs/gw_stdout.log", "size_bytes": 400},
                             {"path": "logs/enormous_missing.log", "size_bytes": 900000}],
                },
            }
            derived = self.lib._derived_setup(root, case, {"nfreq": "16", "nspin": "2"})
        self.assertEqual(derived["k_mesh"], "6×6×9", "structured scale wins over the receipt mesh")
        self.assertEqual(derived["use_soc"], "f")
        self.assertEqual(derived["aux_basis_mode"], "otf_2c_lri_generated")
        self.assertEqual(derived["exx_abfs_mode"], "otf_2c_lri")
        self.assertEqual(derived["exx_otf_eps_cut"], "1e-5")
        self.assertEqual(derived["pseudopotentials"], "pp.upf")
        self.assertEqual(derived["librpa_git_hash"], "368191be")
        self.assertEqual(derived["abacus_commit"], "a61d907")
        self.assertEqual(derived["qsgw_iterations_completed"], "8")
        self.assertNotIn("nspin", derived, "an explicit declaration always wins")
        self.assertNotIn("nfreq", derived)


if __name__ == "__main__":
    raise SystemExit(unittest.main())
