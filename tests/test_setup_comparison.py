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


if __name__ == "__main__":
    raise SystemExit(unittest.main())
