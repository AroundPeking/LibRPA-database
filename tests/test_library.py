"""Integrity regressions for contributed scientific records."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = ROOT / "scripts/library.py"
        assert script.exists(), "missing library integrity validator"
        sys.path.insert(0, str(script.parent))
        spec = importlib.util.spec_from_file_location("library", script)
        cls.lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lib)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        path = self.root / "elements/Si/pseudopotentials/test.upf"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"scientific payload\n")
        self.file = {"path": path.relative_to(self.root).as_posix(),
                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "role": "pp"}
        self.set = {"id": "Si-test", "element": "Si", "files": [self.file]}
        self.case = {"id": "si-control", "dimension": "3d", "material": "Si",
                     "species": [{"element": "Si", "set_id": "Si-test"}],
                     "software": {"abacus": {"commit": None}, "librpa": {"commit": None}},
                     "files": {}, "recommendation": None}

    def tearDown(self):
        self.tmp.cleanup()

    def test_paper_extract_is_independent_and_hash_bound_without_certifying_upload(self):
        evidence = "data/calculations/3d/Si/si-control/results/paper_reported_values.json"
        paper = {"schema_version": 1, "evidence": evidence,
                 "source": {"title": "Paper", "document_sha256": "a" * 64, "pdf_page": 16, "table": "IV"},
                 "values": {method: {"value": value, "unit": "eV", "precision": 3,
                                    "column": "ABACUS" if method == "DFT" else "ABACUS+LibRPA",
                                    "scope": "Paper-reported, original path evidence separate"}
                            for method, value in (("DFT", 0.561), ("GW", 1.060))},
                 "notes": "EXX not reported in the main table"}
        self.case["paper_values"] = paper
        data = json.dumps({"case_id": self.case["id"], "paper_values": paper}).encode()
        item = self._add_file(evidence, data, "results")
        self.case["files"] = {"results": [item]}
        self.lib.validate(self.root, [self.set], [self.case])
        self.assertNotIn("status", self.case)
        issues = self.lib.completeness_issues(self.root, [self.set], self.case)
        self.assertTrue(any("software" in issue for issue in issues))
        self.assertTrue(any("band result" in issue for issue in issues))
        paper["values"]["GW"]["value"] = 2.0
        with self.assertRaisesRegex(ValueError, "extract and displayed"):
            self.lib.validate(self.root, [self.set], [self.case])
        paper["values"]["GW"]["value"] = 1.060
        paper["evidence"] = "another/case/results/paper_reported_values.json"
        with self.assertRaisesRegex(ValueError, "same-record"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_unknown_commits_are_explicitly_allowed(self):
        self.lib.validate(self.root, [self.set], [self.case])

    def test_contextual_basis_candidate_must_exist_and_have_scope(self):
        self.case["basis_candidates"] = [{"element": "Si", "set_id": "Si-test", "scope": "contextual"}]
        self.lib.validate(self.root, [self.set], [self.case])
        self.case["basis_candidates"][0]["set_id"] = "C-missing"
        with self.assertRaisesRegex(ValueError, "unknown candidate"):
            self.lib.validate(self.root, [self.set], [self.case])

    def _add_property_evidence(self):
        item = self._add_file("calculations/si/GW_bands.dat", b"gap\n", "results")
        self.case["files"] = {"results": [item]}
        return item["path"]

    def _property(self, evidence):
        return {
            "key": "band_gap", "category": "electronic", "label": "Band gap",
            "method": "G0W0", "value": 1.2, "unit": "eV", "status": "reported",
            "evidence": [evidence],
        }

    def test_evidence_linked_property_is_accepted(self):
        evidence = self._add_property_evidence()
        self.case["properties"] = [self._property(evidence)]
        self.lib.validate(self.root, [self.set], [self.case])

    def test_property_requires_evidence(self):
        self._add_property_evidence()
        self.case["properties"] = [self._property("data/calculations/si/missing.dat")]
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_property_category_must_be_a_slug(self):
        evidence = self._add_property_evidence()
        entry = self._property(evidence)
        entry["category"] = "Topological properties"
        self.case["properties"] = [entry]
        with self.assertRaisesRegex(ValueError, "category"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_property_evidence_must_belong_to_same_calculation(self):
        self._add_property_evidence()
        self.case["properties"] = [self._property("elements/Si/pseudopotentials/test.upf")]
        with self.assertRaisesRegex(ValueError, "declared"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_property_key_category_and_method_must_be_unique(self):
        evidence = self._add_property_evidence()
        self.case["properties"] = [self._property(evidence), self._property(evidence)]
        with self.assertRaisesRegex(ValueError, "duplicate property"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_property_values_accept_json_objects(self):
        evidence = self._add_property_evidence()
        entry = self._property(evidence)
        entry["key"] = "invariant"
        entry["category"] = "topological"
        entry["label"] = "Z2 invariant"
        entry["method"] = "Wilson loop"
        entry["value"] = {"spin_up": 1, "spin_down": 1}
        entry["unit"] = "dimensionless"
        self.case["properties"] = [entry]
        self.lib.validate(self.root, [self.set], [self.case])

    def test_unlinked_historical_case_requires_missing_evidence(self):
        self.case["species"] = []
        self.case["missing"] = ["exact production basis binding pending"]
        self.lib.validate(self.root, [self.set], [self.case])
        self.case["missing"] = []
        with self.assertRaisesRegex(ValueError, "empty species"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_changed_scientific_payload_is_rejected(self):
        (self.root / self.file["path"]).write_bytes(b"wrong pseudopotential")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_cross_element_pairing_is_rejected(self):
        self.case["species"][0]["element"] = "C"
        with self.assertRaisesRegex(ValueError, "element"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_path_escape_is_rejected(self):
        self.file["path"] = "../outside.upf"
        with self.assertRaisesRegex(ValueError, "portable"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_unproven_recommendation_is_rejected(self):
        self.case["recommendation"] = {"scope": "all GW", "evidence": []}
        with self.assertRaisesRegex(ValueError, "recommendation"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_short_commit_is_rejected(self):
        self.case["software"]["abacus"]["commit"] = "123abcd"
        with self.assertRaisesRegex(ValueError, "commit"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_local_absolute_paths_are_rejected_from_public_records(self):
        self.case["notes"] = "source was /" + "Users/private/run"
        with self.assertRaisesRegex(ValueError, "private path"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_build_catalog_publishes_only_abacus_basis_records(self):
        sets_dir = self.root / "data/elements/Si/sets"
        sets_dir.mkdir(parents=True)
        abacus = dict(self.set, publication={"status": "database_only"})
        (sets_dir / "Si-test").mkdir()
        (sets_dir / "Si-test" / "set.json").write_text(json.dumps(abacus), encoding="utf-8")
        aims = {"id": "Si-aims", "element": "Si",
                "files": [dict(self.file, role="species_defaults")],
                "publication": {"status": "database_only"}}
        (sets_dir / "Si-aims").mkdir()
        (sets_dir / "Si-aims" / "set.json").write_text(json.dumps(aims), encoding="utf-8")
        catalog = self.lib.build_catalog(self.root)
        self.assertEqual([item["id"] for item in catalog["basis_sets"]], ["Si-test"])
        self.assertTrue(all("publication" not in item for item in catalog["basis_sets"]))
        self.assertTrue(all("publication" not in item for item in catalog["calculations"]))

    def test_spin_orbit_flag_requires_explicit_archived_input_switch(self):
        def case_with_input(name, text):
            relative = f"calculations/{name}/inputs/INPUT"
            item = self._add_file(relative, text.encode(), "inputs")
            case = json.loads(json.dumps(self.case))
            case["files"] = {"inputs": [item]}
            return case

        self.assertTrue(self.lib._spin_orbit_enabled(
            self.root, case_with_input("soc-on", "INPUT_PARAMETERS\nlspinorb\t\t1\n")))
        self.assertFalse(self.lib._spin_orbit_enabled(
            self.root, case_with_input("soc-off", "INPUT_PARAMETERS\nnoncolin 0\nlspinorb 0\nnspin 1\n")))
        self.assertFalse(self.lib._spin_orbit_enabled(
            self.root, case_with_input("soc-absent", "INPUT_PARAMETERS\nnbands 67\n")))
        self.assertFalse(self.lib._spin_orbit_enabled(
            self.root, case_with_input("soc-commented", "INPUT_PARAMETERS\n# lspinorb 1\n")))

        aims_item = self._add_file("calculations/aims-soc/inputs/control.in",
                                   b"spin noncollinear\ninclude_spin_orbit\n", "inputs")
        aims_case = json.loads(json.dumps(self.case))
        aims_case["files"] = {"inputs": [aims_item]}
        self.assertTrue(self.lib._spin_orbit_enabled(self.root, aims_case))

        self.assertFalse(self.lib._spin_orbit_enabled(
            self.root, {"files": {"inputs": [{"path": "calculations/missing/inputs/INPUT"}]}}))
        self.assertFalse(self.lib._spin_orbit_enabled(self.root, {}))

    def test_spin_polarized_flag_marks_only_collinear_two_channel_switches(self):
        def case_with_input(name, text):
            relative = f"calculations/{name}/inputs/INPUT"
            item = self._add_file(relative, text.encode(), "inputs")
            case = json.loads(json.dumps(self.case))
            case["files"] = {"inputs": [item]}
            return case

        self.assertTrue(self.lib._spin_polarized_enabled(
            self.root, case_with_input("pol-on", "INPUT_PARAMETERS\nnspin\t\t2\n")))
        self.assertFalse(self.lib._spin_polarized_enabled(
            self.root, case_with_input("pol-off", "INPUT_PARAMETERS\nnspin 1\n")))
        self.assertFalse(self.lib._spin_polarized_enabled(
            self.root, case_with_input("pol-spinor", "INPUT_PARAMETERS\nnoncolin 1\nlspinorb 1\n")))
        self.assertFalse(self.lib._spin_polarized_enabled(
            self.root, case_with_input("pol-absent", "INPUT_PARAMETERS\nnbands 67\n")))
        self.assertFalse(self.lib._spin_polarized_enabled(
            self.root, case_with_input("pol-commented", "INPUT_PARAMETERS\n# nspin 2\n")))

        collinear_item = self._add_file("calculations/aims-afm/inputs/control.in",
                                        b"spin             collinear\n", "inputs")
        collinear_case = json.loads(json.dumps(self.case))
        collinear_case["files"] = {"inputs": [collinear_item]}
        self.assertTrue(self.lib._spin_polarized_enabled(self.root, collinear_case))
        self.assertFalse(self.lib._spin_orbit_enabled(self.root, collinear_case))

        spinor_item = self._add_file("calculations/aims-noncollinear/inputs/control.in",
                                     b"spin noncollinear\n", "inputs")
        spinor_case = json.loads(json.dumps(self.case))
        spinor_case["files"] = {"inputs": [spinor_item]}
        self.assertFalse(self.lib._spin_polarized_enabled(self.root, spinor_case))

        self.assertFalse(self.lib._spin_polarized_enabled(
            self.root, {"files": {"inputs": [{"path": "calculations/missing/inputs/INPUT"}]}}))
        self.assertFalse(self.lib._spin_polarized_enabled(self.root, {}))

    def test_functional_flag_requires_consistent_declared_control_lines(self):
        def case_with_input(name, text):
            relative = f"calculations/{name}/inputs/INPUT"
            item = self._add_file(relative, text.encode(), "inputs")
            case = json.loads(json.dumps(self.case))
            case["files"] = {"inputs": [item]}
            return case

        self.assertEqual(self.lib._mean_field_functional(
            self.root, case_with_input("fn-pbe", "INPUT_PARAMETERS\nxc\t\tpbe\n")), "PBE")
        self.assertEqual(self.lib._mean_field_functional(
            self.root, case_with_input("fn-dft_functional", "INPUT_PARAMETERS\ndft_functional  pbe\n")), "PBE")
        self.assertEqual(self.lib._mean_field_functional(
            self.root, case_with_input("fn-lda", "INPUT_PARAMETERS\nxc lda\n")), "LDA")
        self.assertIsNone(self.lib._mean_field_functional(
            self.root, case_with_input("fn-unknown", "INPUT_PARAMETERS\nxc bp86\n")))
        self.assertIsNone(self.lib._mean_field_functional(
            self.root, case_with_input("fn-absent", "INPUT_PARAMETERS\nnbands 67\n")))
        self.assertIsNone(self.lib._mean_field_functional(
            self.root, case_with_input("fn-commented", "INPUT_PARAMETERS\n# xc pbe\n")))

        conflicting = case_with_input("fn-conflict", "INPUT_PARAMETERS\nxc pbe\n")
        second = self._add_file("calculations/fn-conflict/inputs/INPUT_nscf",
                                 b"INPUT_PARAMETERS\nxc hse\n", "inputs")
        conflicting["files"]["inputs"].append(second)
        self.assertIsNone(self.lib._mean_field_functional(self.root, conflicting))

        stray = self._add_file("calculations/fn-stray/inputs/KPT", b"xc pbe\n", "inputs")
        stray_case = json.loads(json.dumps(self.case))
        stray_case["files"] = {"inputs": [stray]}
        self.assertIsNone(self.lib._mean_field_functional(self.root, stray_case))

        aims_item = self._add_file("calculations/aims-fn/inputs/control.in",
                                   b"xc               pbe\n", "inputs")
        aims_case = json.loads(json.dumps(self.case))
        aims_case["files"] = {"inputs": [aims_item]}
        self.assertEqual(self.lib._mean_field_functional(self.root, aims_case), "PBE")

        self.assertIsNone(self.lib._mean_field_functional(
            self.root, {"files": {"inputs": [{"path": "calculations/missing/inputs/INPUT"}]}}))
        self.assertIsNone(self.lib._mean_field_functional(self.root, {}))

    def _add_file(self, relative_path, contents, role):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        return {
            "path": path.relative_to(self.root).as_posix(),
            "sha256": hashlib.sha256(contents).hexdigest(),
            "role": role,
        }

    def test_record_level_status_labels_are_rejected(self):
        self.case["status"] = "gw_diagnostic"
        with self.assertRaisesRegex(ValueError, "status labels are removed"):
            self.lib.validate(self.root, [self.set], [self.case])
        self.case["status"] = "gw_validated"
        with self.assertRaisesRegex(ValueError, "status labels are removed"):
            self.lib.validate(self.root, [self.set], [self.case])
        del self.case["status"]
        self.lib.validate(self.root, [self.set], [self.case])

    def test_generated_catalog_check_detects_stale_output(self):
        catalog = {"schema_version": 1, "basis_sets": [], "calculations": []}
        with self.assertRaisesRegex(ValueError, "missing or stale"):
            self.lib.sync_catalog(self.root, catalog, write=False)
        self.lib.sync_catalog(self.root, catalog, write=True)
        self.lib.sync_catalog(self.root, catalog, write=False)
        (self.root / "database/data.json").write_text("{}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing or stale"):
            self.lib.sync_catalog(self.root, catalog, write=False)


class CompletenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        LibraryTests.setUpClass()
        cls.lib = LibraryTests.lib

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.prefix = "data/calculations/3d/Si/si-control/"
        self.basis = {
            "id": "Si-test", "element": "Si", "files": [
                self._add_file("data/elements/Si/test.upf", b'<UPF version="2.0.1"><PP_HEADER element="Si"/><PP_R>0 1</PP_R><PP_LOCAL>1 2</PP_LOCAL></UPF>', "pp"),
                self._add_file("data/elements/Si/test.orb", b"Element Si\nSUMMARY END\nMesh 2\ndr 0.1\nType L N\n0 0 0\n1.0 2.0\n", "nao"),
                self._add_file("data/elements/Si/test.abfs", b"Element Si\nSUMMARY END\nMesh 2\ndr 0.1\nType L N\n0 0 0\n2.0 3.0\n", "abf"),
            ],
        }
        self.case = {
            "id": "si-control", "dimension": "3d", "material": "Si", "formula": "Si",
            "species": [{"element": "Si", "set_id": "Si-test", "asset_aliases": {
                "pp": "test.upf", "nao": "test.orb", "abf": "test.abfs"}}],
            "software": {"abacus": {"commit": "a" * 40}, "librpa": {"commit": "b" * 40}},
            "files": {"inputs": [
                self._input("scf__INPUT", b"INPUT_PARAMETERS\ncalculation scf\nntype 1\n"),
                self._input("KPT_nscf", b"K_POINTS\n2\nLine\n0 0 0 1\n1 0 0 1\n"),
                self._input("STRU", b"ATOMIC_SPECIES\nSi 28 test.upf\nNUMERICAL_ORBITAL\ntest.orb\nABFS_ORBITAL\ntest.abfs\nLATTICE_CONSTANT\n1\nATOMIC_POSITIONS\nDirect\nSi\n0\n1\n0 0 0\n"),
                self._input("gw__librpa.in", b"task = g0w0\nnfreq = 16\n"),
            ], "results": [], "figures": []},
            "properties": [],
        }
        self._add_method("KS", "PBE")
        self._add_method("EXX", "EXX")
        self._add_method("GW", "G0W0")
        source_paths = [item["path"] for item in self.case["files"]["results"]]
        figure = self._add_file(self.prefix + "figures/band_comparison.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><text x="1" y="10">Energy (eV); k-path; PBE EXX GW bands</text><path d="M 0 80 L 100 50 L 200 20" fill="none" stroke="black"/></svg>', "figures")
        figure["source_paths"] = source_paths
        self.case["files"]["figures"].append(figure)

    def tearDown(self):
        self.tmp.cleanup()

    _add_file = LibraryTests._add_file

    def _input(self, name, data):
        return self._add_file(self.prefix + "inputs/" + name, data, "inputs")

    def _add_method(self, stem, method):
        item = self._add_file(self.prefix + f"results/{stem}_bands.dat", b"0 -1.0 1.0\n1 -0.5 1.2\n", "results")
        self.case["files"]["results"].append(item)
        self.case["properties"].append({
            "key": "band_gap", "category": "electronic", "label": "Band gap",
            "method": method, "value": 1.5, "unit": "eV", "status": "reported",
            "evidence": [item["path"]], "definition": "sampled path gap, not a global fundamental gap",
        })

    def issues(self):
        return self.lib.completeness_issues(self.root, [self.basis], self.case)

    def _write_software_exceptions(self, records, frozen_issue_count=None):
        path = self.root / "data/historical-software-identity-exceptions.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        count = frozen_issue_count
        if count is None:
            count = sum(len(record["software"]) for record in records)
        path.write_text(json.dumps({
            "schema_version": 1,
            "policy": "grandfathered_missing_software_identity",
            "frozen_issue_count": count,
            "records": records,
        }))

    def test_complete_archive_is_accepted_without_record_level_status(self):
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])
        self.lib.check_completeness(self.root, [self.basis], [self.case])
        self.assertNotIn("status", self.case)

    def test_missing_history_and_candidates_cannot_waive_exact_species(self):
        self.case["species"] = []
        self.case["missing"] = ["historical exact binding unknown"]
        self.case["basis_candidates"] = [{"element": "Si", "set_id": "Si-test", "scope": "candidate"}]
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertTrue(any("species" in issue for issue in self.issues()))

    def test_null_set_id_is_rejected(self):
        self.case["species"][0]["set_id"] = None
        self.assertTrue(any("set_id" in issue for issue in self.issues()))

    def test_formula_elements_must_all_be_bound(self):
        self.case["formula"] = "SiC"
        self.assertTrue(any("C" in issue and "species" in issue for issue in self.issues()))

    def test_explicit_unreadable_formula_cannot_fall_back_to_material(self):
        self.case["formula"] = "unknown-formula"
        self.assertTrue(any("formula/material" in issue for issue in self.issues()))

    def test_missing_roles_and_for_aux_cannot_replace_physical_nao(self):
        self.case["species"][0]["missing_roles"] = ["abf"]
        self.basis["files"][1]["role"] = "for_aux"
        issues = self.issues()
        self.assertTrue(any("missing_roles" in issue for issue in issues))
        self.assertTrue(any("nao" in issue for issue in issues))

    def test_empty_and_wrong_format_assets_are_rejected(self):
        item = self.basis["files"][0]
        (self.root / item["path"]).write_bytes(b"not a pseudopotential")
        item["sha256"] = hashlib.sha256(b"not a pseudopotential").hexdigest()
        self.assertTrue(any("pp" in issue and "payload" in issue for issue in self.issues()))

    def test_stru_names_must_match_exact_payload_not_description(self):
        self.case["species"][0]["asset_aliases"]["nao"] = "different.orb"
        self.basis["files"][1]["display_name"] = "test.orb"
        self.assertTrue(any("STRU" in issue and "nao" in issue for issue in self.issues()))

    def test_original_name_is_accepted_but_cross_set_filename_is_not_proof(self):
        self.case["species"][0]["asset_aliases"] = {}
        for item in self.basis["files"]:
            item["original_name"] = Path(item["path"]).name
        self.assertEqual(self.issues(), [])
        self.basis["files"][1].pop("original_name")
        self.assertTrue(any("STRU" in issue and "nao" in issue for issue in self.issues()))

    def test_same_hash_original_alias_is_proof_but_different_hash_is_not(self):
        import copy
        other = copy.deepcopy(self.basis)
        other["id"] = "Si-same-hash"
        self.case["species"][0]["asset_aliases"] = {}
        for item in other["files"]:
            item["original_name"] = Path(item["path"]).name
        self.assertEqual(self.lib.completeness_issues(self.root, [self.basis, other], self.case), [])
        other["files"][1]["sha256"] = "f" * 64
        self.assertTrue(any("STRU" in issue and "nao" in issue for issue in
                            self.lib.completeness_issues(self.root, [self.basis, other], self.case)))

    def test_short_commits_block_strict_legacy_archive(self):
        self.case["software"]["abacus"]["commit"] = "abc1234"
        self.assertTrue(any("abacus" in issue and "commit" in issue for issue in self.issues()))

    def test_partial_inputs_and_manifest_only_are_rejected(self):
        self.case["files"]["inputs"] = [self._input("INPUT_MANIFEST.sha256", b"manifest\n")]
        issues = self.issues()
        for name in ("INPUT", "KPT", "STRU", "librpa.in"):
            self.assertTrue(any(f"input {name}" in issue for issue in issues), name)

    def test_empty_input_and_another_record_input_are_rejected(self):
        self.case["files"]["inputs"][0] = self._input("INPUT", b"")
        self.case["files"]["inputs"][1] = self._add_file("data/calculations/3d/Si/other/inputs/KPT", b"K_POINTS\n1\nGamma\n1 1 1 0 0 0\n", "inputs")
        issues = self.issues()
        self.assertTrue(any("input INPUT" in issue for issue in issues))
        self.assertTrue(any("same calculation" in issue for issue in issues))

    def test_immutable_software_identity_is_required_without_a_historical_exception(self):
        self.case["software"]["abacus"]["commit"] = None
        self.case["software"]["librpa"]["commit"] = None
        issues = self.issues()
        self.assertTrue(any("abacus" in issue and "identity" in issue for issue in issues))
        self.assertTrue(any("librpa" in issue and "identity" in issue for issue in issues))

    def test_executable_sha256_satisfies_future_software_identity_gate(self):
        for name, digest in (("abacus", "c" * 64), ("librpa", "d" * 64)):
            self.case["software"][name]["commit"] = None
            self.case["software"][name]["executable_sha256"] = digest
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_exact_historical_software_exceptions_pass_ci_but_remain_in_raw_report(self):
        self.case["software"]["abacus"]["commit"] = None
        self.case["software"]["librpa"]["commit"] = None
        self._write_software_exceptions([
            {"id": "si-control", "software": ["abacus", "librpa"]},
        ])
        report = self.lib.completeness_report(self.root, [self.basis], [self.case])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["gate_status"], "complete")
        self.assertEqual(report["stats"]["issue_count"], 2)
        self.assertEqual(report["stats"]["accepted_exception_count"], 2)
        self.assertEqual(report["cases"][0]["blocking_issues"], [])
        self.lib.check_completeness(self.root, [self.basis], [self.case], report)

    def test_unlisted_future_identity_and_nonsoftware_issues_still_block(self):
        self.case["software"]["abacus"]["commit"] = None
        self.case["software"]["librpa"]["commit"] = None
        self.case["files"]["inputs"] = self.case["files"]["inputs"][1:]
        self._write_software_exceptions([
            {"id": "si-control", "software": ["abacus"]},
        ])
        report = self.lib.completeness_report(self.root, [self.basis], [self.case])
        self.assertEqual(report["gate_status"], "blocked")
        blocking = report["cases"][0]["blocking_issues"]
        self.assertTrue(any("librpa" in issue and "identity" in issue for issue in blocking))
        self.assertTrue(any("input INPUT" in issue for issue in blocking))

    def test_unknown_stale_duplicate_or_count_mismatched_exception_baseline_blocks(self):
        variants = [
            ([{"id": "not-a-case", "software": ["abacus"]}], None, "unknown calculation"),
            ([{"id": "si-control", "software": ["abacus"]}], None, "stale entry"),
            ([{"id": "si-control", "software": ["abacus", "abacus"]}], None, "duplicates"),
            ([{"id": "si-control", "software": ["abacus"]}], 2, "frozen_issue_count"),
        ]
        for records, count, message in variants:
            with self.subTest(message=message):
                self._write_software_exceptions(records, count)
                report = self.lib.completeness_report(self.root, [self.basis], [self.case])
                self.assertEqual(report["gate_status"], "blocked")
                self.assertTrue(any(message in issue for issue in report["integrity_issues"]))

    def test_existing_dft_and_exx_methods_cannot_omit_gaps(self):
        self.case["properties"] = self.case["properties"][2:]
        issues = self.issues()
        self.assertTrue(any("PBE" in issue and "band_gap" in issue for issue in issues))
        self.assertTrue(any("EXX" in issue and "band_gap" in issue for issue in issues))

    def test_only_actual_methods_require_gaps(self):
        self.case["files"]["results"] = self.case["files"]["results"][:1]
        self.case["properties"] = self.case["properties"][:1]
        self.case["files"]["figures"][0]["source_paths"] = [self.case["files"]["results"][0]["path"]]
        self.assertEqual(self.issues(), [])

    def test_nonfinite_failed_wrong_unit_and_wrong_method_evidence_are_rejected(self):
        for field, value in (("value", float("nan")), ("value", float("inf")), ("value", True), ("status", "failed"), ("unit", "Ha"), ("evidence", [self.case["files"]["results"][1]["path"]])):
            with self.subTest(field=field, value=value):
                entry = self.case["properties"][0]
                old = entry[field]
                entry[field] = value
                self.assertTrue(any("PBE" in issue and "band_gap" in issue for issue in self.issues()))
                entry[field] = old

    def test_missing_empty_corrupt_and_nonband_figures_are_rejected(self):
        figure = self.case["files"]["figures"][0]
        for data in (b"", b"not an svg", b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'):
            with self.subTest(data=data):
                (self.root / figure["path"]).write_bytes(data)
                figure["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("band figure" in issue for issue in self.issues()))
        self.case["files"]["figures"] = []
        self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_bands_must_contain_readable_equal_width_numeric_data(self):
        item = self.case["files"]["results"][0]
        for data in (b"bands\n", b"0 -1 1\n1 0\n", b"0 -1 1\n"):
            with self.subTest(data=data):
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("PBE" in issue and "band data" in issue for issue in self.issues()))

    def test_nonfinite_raw_spectrum_is_archived_not_scientifically_promoted(self):
        item = self.case["files"]["results"][2]
        data = b"0 -1 1 nan\n1 -0.5 1.2 inf\n"
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        entry = self.case["properties"][2]
        entry["key"] = "restricted_frontier_path_gap"
        entry["definition"] = "raw-band-2 restricted frontier path gap; not a global or complete-spectrum gap"
        self.assertEqual(self.issues(), [])
        self.lib.check_completeness(self.root, [self.basis], [self.case])
        self.assertNotIn("status", self.case)
        self.assertEqual(entry["key"], "restricted_frontier_path_gap")

    def test_figure_sources_may_include_owned_kpt_log_and_sidecar(self):
        figure = self.case["files"]["figures"][0]
        log = self._add_file(self.prefix + "logs/librpa.out", b"Bands of occupation: 1\n", "logs")
        sidecar = self._add_file(self.prefix + "figures/band_metadata.json", b'{"scope": "path"}\n', "figures")
        self.case["files"]["logs"] = [log]
        self.case["files"]["figures"].append(sidecar)
        figure["source_paths"] += [self.case["files"]["inputs"][1]["path"], log["path"], sidecar["path"]]
        self.assertEqual(self.issues(), [])

    def test_figure_sources_require_one_band_and_all_valid_same_record_evidence(self):
        figure = self.case["files"]["figures"][0]
        for sources in ([], [self.case["files"]["inputs"][1]["path"]],
                        [self.case["files"]["results"][0]["path"], "data/calculations/3d/Si/foreign/results/GW_bands.dat"],
                        [self.case["files"]["results"][0]["path"], "undeclared.json"]):
            with self.subTest(sources=sources):
                figure["source_paths"] = sources
                self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_figure_source_hash_mismatch_is_rejected(self):
        item = self.case["files"]["inputs"][1]
        self.case["files"]["figures"][0]["source_paths"].append(item["path"])
        (self.root / item["path"]).write_bytes(b"changed KPT\n")
        issues = self.issues()
        self.assertTrue(any("SHA-256" in issue for issue in issues))
        self.assertTrue(any("band figure" in issue for issue in issues))

    def test_svg_band_semantics_cannot_replace_actual_curve(self):
        item = self.case["files"]["figures"][0]
        for data in (b'<svg><text>Energy eV k-path bands</text><path d="unreadable"/></svg>',
                     b'<svg><text>Energy eV k-path bands</text></svg>'):
            with self.subTest(data=data):
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_svg_numeric_tokens_without_drawing_commands_are_rejected(self):
        item = self.case["files"]["figures"][0]
        for path_data in ("123 456 789 101", "M 0 0 M 10 10", "M 0 0 L 1e999 10"):
            with self.subTest(path_data=path_data):
                data = f'<svg><text>Energy eV k-path bands</text><path d="{path_data}" stroke="black"/></svg>'.encode()
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_unused_svg_definitions_cannot_count_as_visible_curve(self):
        item = self.case["files"]["figures"][0]
        for tag in ("defs", "clipPath", "mask", "symbol", "marker", "pattern"):
            with self.subTest(tag=tag):
                data = f'<svg><text>Energy eV k-path bands</text><{tag}><path d="M 0 0 L 10 10" stroke="black"/></{tag}></svg>'.encode()
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_invisible_svg_curves_cannot_pass_upload_gate(self):
        item = self.case["files"]["figures"][0]
        for attributes in ('stroke="none"', 'stroke="transparent"',
                           'stroke="black" stroke-width="0"', 'stroke="black" stroke-opacity="0"',
                           'stroke="black" opacity="0"', 'stroke="black" visibility="hidden"',
                           'stroke="black" display="none"', 'style="stroke:black;display:none"'):
            with self.subTest(attributes=attributes):
                data = ('<svg><text>Energy eV k-path bands</text><path d="M 0 0 L 10 10" '
                        + attributes + '/></svg>').encode()
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_svg_curves_inherit_visible_group_styling(self):
        item = self.case["files"]["figures"][0]
        for style in ('stroke="black" stroke-width="1.5"', 'style="stroke:#00A6B4;stroke-width:2"'):
            with self.subTest(style=style):
                data = ('<svg><text>Energy eV k-path bands</text><g ' + style
                        + '><path d="M 0 0 L 10 10"/></g></svg>').encode()
                (self.root / item["path"]).write_bytes(data)
                item["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertEqual(self.issues(), [])
        data = b'<svg><text>Energy eV k-path bands</text><g opacity="0"><path d="M 0 0 L 10 10" stroke="black"/></g></svg>'
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_cross_record_symlink_cannot_supply_same_run_input(self):
        item = self.case["files"]["inputs"][0]
        foreign = self._add_file("data/calculations/3d/Si/foreign/inputs/INPUT", b"INPUT_PARAMETERS\ncalculation scf\n", "inputs")
        path = self.root / item["path"]
        path.unlink()
        path.symlink_to(self.root / foreign["path"])
        item["sha256"] = foreign["sha256"]
        self.lib.validate(self.root, [self.basis], [self.case])
        issues = self.issues()
        self.assertTrue(any("same calculation" in issue for issue in issues))
        self.assertTrue(any("input INPUT" in issue for issue in issues))

    def test_relative_stru_asset_path_requires_exact_bound_payload(self):
        import os
        item = self.case["files"]["inputs"][2]
        data = (self.root / item["path"]).read_bytes()
        reference = os.path.relpath(self.root / self.basis["files"][1]["path"], (self.root / item["path"]).parent)
        data = data.replace(b"test.orb", reference.encode())
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertEqual(self.issues(), [])
        data = data.replace(reference.encode(), b"../assets/test.orb")
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("STRU" in issue and "nao" in issue for issue in self.issues()))

    def test_relative_stru_alias_is_accepted_without_basename_guess(self):
        item = self.case["files"]["inputs"][2]
        data = (self.root / item["path"]).read_bytes().replace(b"test.orb", b"../assets/test.orb")
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        self.case["species"][0]["asset_aliases"]["nao"] = "../assets/test.orb"
        self.assertEqual(self.issues(), [])

    def test_generic_auxiliary_element_label_needs_explicit_same_run_binding(self):
        auxiliary = self.basis["files"][2]
        data = (self.root / auxiliary["path"]).read_bytes().replace(b"Element Si", b"Element Ne")
        (self.root / auxiliary["path"]).write_bytes(data)
        auxiliary["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("abf" in issue and "payload" in issue for issue in self.issues()))
        auxiliary["generic_auxiliary_binding_verified"] = True
        self.assertTrue(any("abf" in issue and "payload" in issue for issue in self.issues()))
        stru = self.case["files"]["inputs"][2]
        text = (self.root / stru["path"]).read_bytes().replace(b"test.abfs", b"ORBITAL_10U.abfs")
        (self.root / stru["path"]).write_bytes(text)
        stru["sha256"] = hashlib.sha256(text).hexdigest()
        self.case["species"][0]["asset_aliases"]["abf"] = "ORBITAL_10U.abfs"
        self.assertEqual(self.issues(), [])
        orbital = self.basis["files"][1]
        data = (self.root / orbital["path"]).read_bytes().replace(b"Element Si", b"Element Ne")
        (self.root / orbital["path"]).write_bytes(data)
        orbital["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("nao" in issue and "payload" in issue for issue in self.issues()))

    def test_stru_requires_nao_and_abf_declarations_in_production_evidence(self):
        item = self.case["files"]["inputs"][2]
        data = (self.root / item["path"]).read_bytes().replace(b"ABFS_ORBITAL\ntest.abfs\n", b"")
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("STRU" in issue and "abf" in issue for issue in self.issues()))

    def test_property_evidence_all_belongs_to_same_valid_record(self):
        self.case["properties"][0]["evidence"].append("data/calculations/3d/Si/foreign/logs/librpa.out")
        self.assertTrue(any("PBE" in issue and "band_gap" in issue for issue in self.issues()))

    def _make_large_system_gw(self):
        input_item = self.case["files"]["inputs"][0]
        input_data = b"INPUT_PARAMETERS\ncalculation scf\nntype 1\nexx_pca_threshold 1e-4\n"
        (self.root / input_item["path"]).write_bytes(input_data)
        input_item["sha256"] = hashlib.sha256(input_data).hexdigest()
        stru_item = self.case["files"]["inputs"][2]
        stru_data = (self.root / stru_item["path"]).read_bytes().replace(b"ABFS_ORBITAL\ntest.abfs\n", b"")
        (self.root / stru_item["path"]).write_bytes(stru_data)
        stru_item["sha256"] = hashlib.sha256(stru_data).hexdigest()
        qp_data = b"""Printing quasi-particle energy [unit: eV]
spin  1, k-point    1: (0.00000, 0.00000, 0.00000)
State occ e_mf v_xc v_exx ReSigc ImSigc e_qp
1 2.00000 1.00000 -1.0 -2.0 0.5 -0.1 2.00000
2 0.00000 5.00000 -1.0 -2.0 0.5 -0.1 8.00000
libRPA finished successfully
"""
        qp = self._add_file(self.prefix + "results/LibRPA.1.out", qp_data, "results")
        slurm = self._add_file(self.prefix + "logs/slurm-1.out", b"COMPLETED ExitCode 0:0\n", "logs")
        self.case.update({
            "record_type": "large_system_gw",
            "workflow": {"task": "g0w0_band", "sampling": "regular_grid", "sampling_label": "Gamma point on the regular grid", "band_path_available": False, "k_point_count": 1},
            "computational_scale": {"atom_count": 512, "ao_count": 2, "state_count": 2, "occupied_states": 1, "unoccupied_states": 1},
            "performance": {"wall_time_seconds": 60, "nodes": 1, "mpi_ranks": 1, "omp_threads_per_rank": 48, "evidence": [slurm["path"]]},
            "auxiliary_basis": {"mode": "pca_generated", "threshold": 1e-4, "evidence": [input_item["path"]]},
            "files": {"inputs": self.case["files"]["inputs"], "results": [qp], "logs": [slurm], "figures": []},
            "properties": [
                {"key": "sampled_grid_gap_ev", "category": "electronic", "label": "Sampled Gamma PBE gap", "method": "PBE", "value": 4.0, "unit": "eV", "status": "validated", "evidence": [qp["path"]], "definition": "Gamma regular-grid sampled gap; not a global fundamental gap"},
                {"key": "sampled_grid_gap_ev", "category": "electronic", "label": "Sampled Gamma G0W0 gap", "method": "G0W0", "value": 6.0, "unit": "eV", "status": "validated", "evidence": [qp["path"]], "definition": "Gamma regular-grid sampled gap; not a global fundamental gap"},
            ],
        })

    def test_large_system_gw_accepts_complete_qp_table_without_band_figure(self):
        self._make_large_system_gw()
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_large_system_gw_checks_declared_offset_qp_window(self):
        self._make_large_system_gw()
        qp = self.case["files"]["results"][0]
        path = self.root / qp["path"]
        data = path.read_bytes().replace(b"\n1 2.", b"\n244 2.").replace(b"\n2 0.", b"\n245 0.")
        path.write_bytes(data)
        qp["sha256"] = hashlib.sha256(data).hexdigest()
        self.assertTrue(any("complete finite QP table" in issue for issue in self.issues()))

        self.case["workflow"]["qp_state_window"] = {"first": 244, "last": 245}
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

        truncated = data.replace(next(line for line in data.splitlines(keepends=True) if line.startswith(b"245 ")), b"")
        path.write_bytes(truncated)
        qp["sha256"] = hashlib.sha256(truncated).hexdigest()
        self.assertTrue(any("complete finite QP table" in issue for issue in self.issues()))

    def test_band_record_accepts_pca_generated_auxiliary_without_abfs_payload(self):
        input_item = self.case["files"]["inputs"][0]
        input_data = b"INPUT_PARAMETERS\ncalculation scf\nntype 1\nexx_pca_threshold 1e-6\n"
        (self.root / input_item["path"]).write_bytes(input_data)
        input_item["sha256"] = hashlib.sha256(input_data).hexdigest()
        stru_item = self.case["files"]["inputs"][2]
        stru_data = (self.root / stru_item["path"]).read_bytes().replace(b"ABFS_ORBITAL\ntest.abfs\n", b"")
        (self.root / stru_item["path"]).write_bytes(stru_data)
        stru_item["sha256"] = hashlib.sha256(stru_data).hexdigest()
        self.basis["files"] = [item for item in self.basis["files"] if item["role"] != "abf"]
        self.case["species"][0]["asset_aliases"].pop("abf")
        self.case["auxiliary_basis"] = {"mode": "pca_generated", "threshold": 1e-6, "evidence": [input_item["path"]]}
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_band_record_accepts_otf_2c_lri_generated_auxiliary_without_abfs_payload(self):
        input_item = self.case["files"]["inputs"][0]
        input_data = b"INPUT_PARAMETERS\ncalculation scf\nntype 1\nexx_abfs_mode otf_2c_lri\nexx_otf_eps_cut 1e-6\n"
        (self.root / input_item["path"]).write_bytes(input_data)
        input_item["sha256"] = hashlib.sha256(input_data).hexdigest()
        stru_item = self.case["files"]["inputs"][2]
        stru_data = (self.root / stru_item["path"]).read_bytes().replace(b"ABFS_ORBITAL\ntest.abfs\n", b"")
        (self.root / stru_item["path"]).write_bytes(stru_data)
        stru_item["sha256"] = hashlib.sha256(stru_data).hexdigest()
        self.basis["files"] = [item for item in self.basis["files"] if item["role"] != "abf"]
        self.case["species"][0]["asset_aliases"].pop("abf")
        self.case["auxiliary_basis"] = {"mode": "otf_2c_lri_generated", "threshold": 1e-6, "evidence": [input_item["path"]]}
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_reader_conversion_is_complete_only_for_its_conversion_scope(self):
        receipt = {
            "record_id": "si-control", "scope": "Reader-v1 conversion only",
            "conversion": {"verified_header": [-12345679, 28, 1, 1, 32, 32]},
            "scientific_result": {"rpa_completed": False, "gw_completed": False, "qp_table_present": False, "observable": None},
        }
        data = (json.dumps(receipt) + "\n").encode()
        item = self._add_file(self.prefix + "results/reader_v1_conversion_receipt.json", data, "results")
        item["scientific_role"] = "reader_conversion_receipt"
        self.case.update({
            "record_type": "reader_conversion", "properties": [],
            "workflow": {"task": "reader_v1_conversion", "scientific_result_available": False},
            "computational_scale": {"atom_count": 2048, "matrix_rows": 32, "matrix_columns": 32},
            "conversion": {"elapsed_seconds": 60, "converter_sha256": "a" * 64,
                           "reader_header": [-12345679, 28, 1, 1, 32, 32], "evidence": [item["path"]]},
            "scientific_scope": {"statement": "Reader-v1 conversion only"},
            "files": {"inputs": [], "results": [item], "logs": [], "figures": []},
        })
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])
        self.case["workflow"]["scientific_result_available"] = True
        self.assertTrue(any("disclaim" in issue for issue in self.issues()))

    def _make_rpa_energy(self):
        librpa_in = self._input("rpa__librpa.in", b"task = rpa\nnfreq = 16\n")
        output_data = b"RPA correlation energy\nEcRPA = -418.489041942 Ha\nlibRPA finished successfully\n"
        result = self._add_file(self.prefix + "results/LibRPA.out", output_data, "results")
        log = self._add_file(self.prefix + "logs/slurm.out", b"COMPLETED ExitCode 0:0\n", "logs")
        self.case.update({
            "record_type": "rpa_energy",
            "workflow": {"task": "rpa", "frontend": "abacus"},
            "performance": {"wall_time_seconds": 9298, "nodes": 100, "mpi_ranks": 100,
                             "omp_threads_per_rank": 30, "evidence": [log["path"]],
                             "cluster_label": "df_dcu", "accelerators": 100, "accelerator_label": "DCU"},
            "files": {"inputs": self.case["files"]["inputs"] + [librpa_in],
                      "results": [result], "logs": [log], "figures": []},
            "properties": [
                {"key": "rpa_correlation_energy", "category": "energetic", "label": "RPA correlation energy",
                 "method": "RPA", "value": -418.489041942, "unit": "Ha", "status": "validated",
                 "evidence": [result["path"]], "definition": "Total RPA correlation energy"},
            ],
        })

    def test_rpa_energy_record_is_accepted_with_workflow_and_performance(self):
        self._make_rpa_energy()
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_rpa_energy_requires_workflow_task_and_performance(self):
        self._make_rpa_energy()
        self.case["workflow"]["task"] = "gw"
        with self.assertRaisesRegex(ValueError, "rpa_energy requires task"):
            self.lib.validate(self.root, [self.basis], [self.case])
        self.case["workflow"]["task"] = "rpa"
        self.case["performance"] = None
        with self.assertRaisesRegex(ValueError, "performance"):
            self.lib.validate(self.root, [self.basis], [self.case])

    def test_rpa_energy_requires_result_log_and_energy_property(self):
        self._make_rpa_energy()
        self.case["files"]["results"] = []
        self.assertTrue(any("results" in issue for issue in self.issues()))
        self._make_rpa_energy()
        self.case["files"]["logs"] = []
        self.assertTrue(any("logs" in issue for issue in self.issues()))
        self._make_rpa_energy()
        self.case["properties"] = []
        self.assertTrue(any("rpa_correlation_energy" in issue for issue in self.issues()))

    def _make_delta_st(self, *, campaign_script=False):
        """在已接受的 rpa_energy 案例上声明 delta-Sternheimer 响应链。"""
        self._make_rpa_energy()
        self.case["workflow"]["response"] = "delta_sternheimer"
        if campaign_script:
            self.case["workflow"]["rpa_evaluation"] = "archived_campaign_script"
            script = self._add_file(self.prefix + "logs/campaign_evaluation.py",
                                    b"# evaluate D_RPA from archived trace\n", "logs")
            script["scientific_role"] = "rpa_trace_log_evaluation"
            self.case["files"]["logs"].append(script)
        return self.case["workflow"]

    def _add_program_output(self, name, scientific_role):
        item = self._add_file(self.prefix + f"logs/{name}", b"JOB DONE\n", "logs")
        item["scientific_role"] = scientific_role
        self.case["files"]["logs"].append(item)
        return item

    def test_delta_st_chain_requires_abacus_and_librpa_program_outputs(self):
        self._make_delta_st()
        issues = self.issues()
        self.assertTrue(any(issue.startswith("files.logs.delta_st.abacus_program_stdout:") for issue in issues))
        self.assertTrue(any(issue.startswith("files.logs.delta_st.librpa_program_output:") for issue in issues))

    def test_delta_st_archived_outputs_satisfy_the_program_output_gate(self):
        self._make_delta_st()
        self._add_program_output("solid_abacus_stdout.log", "abacus_program_stdout")
        self._add_program_output("solid_librpa_stdout.log", "librpa_program_stdout")
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_delta_st_librpa_program_output_role_is_also_accepted(self):
        self._make_delta_st()
        self._add_program_output("solid_abacus_stdout.log", "abacus_program_stdout")
        self._add_program_output("solid_librpa_summary.txt", "librpa_program_output")
        self.assertEqual(self.issues(), [])

    def test_delta_st_campaign_script_records_waive_librpa_output_only(self):
        self._make_delta_st(campaign_script=True)
        issues = self.issues()
        self.assertTrue(any(issue.startswith("files.logs.delta_st.abacus_program_stdout:") for issue in issues))
        self.assertFalse(any("librpa_program_output" in issue for issue in issues))
        self._add_program_output("molecule_abacus_stdout.log", "abacus_program_stdout")
        self.assertEqual(self.issues(), [])

    def _write_program_output_exceptions(self, records, frozen_issue_count=None):
        path = self.root / "data/historical-program-output-exceptions.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        count = frozen_issue_count
        if count is None:
            count = sum(len(record["missing_roles"]) for record in records)
        path.write_text(json.dumps({
            "schema_version": 1,
            "policy": "grandfathered_missing_delta_st_program_output",
            "frozen_issue_count": count,
            "records": records,
        }))

    def test_exact_program_output_exceptions_pass_ci_but_remain_in_raw_report(self):
        self._make_delta_st()
        self._write_program_output_exceptions([
            {"id": "si-control", "missing_roles": ["abacus_program_stdout", "librpa_program_output"]},
        ])
        report = self.lib.completeness_report(self.root, [self.basis], [self.case])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["gate_status"], "complete")
        self.assertEqual(report["stats"]["issue_count"], 2)
        self.assertEqual(report["stats"]["accepted_exception_count"], 2)
        self.assertEqual(report["cases"][0]["blocking_issues"], [])
        self.lib.check_completeness(self.root, [self.basis], [self.case], report)

    def test_program_output_baseline_cannot_waive_other_or_unlisted_issues(self):
        self._make_delta_st()
        self._write_program_output_exceptions([
            {"id": "si-control", "missing_roles": ["abacus_program_stdout"]},
        ])
        report = self.lib.completeness_report(self.root, [self.basis], [self.case])
        self.assertEqual(report["gate_status"], "blocked")
        self.assertTrue(any(issue.startswith("files.logs.delta_st.librpa_program_output:")
                            for issue in report["cases"][0]["blocking_issues"]))

    def test_unknown_stale_or_malformed_program_output_baseline_blocks(self):
        self._make_delta_st()
        self._add_program_output("solid_abacus_stdout.log", "abacus_program_stdout")
        self._add_program_output("solid_librpa_stdout.log", "librpa_program_stdout")
        variants = [
            ([{"id": "not-a-case", "missing_roles": ["abacus_program_stdout"]}], None, "unknown calculation"),
            ([{"id": "si-control", "missing_roles": ["abacus_program_stdout", "librpa_program_output"]}], None, "stale entry"),
            ([{"id": "si-control", "missing_roles": ["abacus_program_stdout", "abacus_program_stdout"]}], None, "duplicates"),
            ([{"id": "si-control", "missing_roles": ["abacus_program_stdout"]}], 2, "frozen_issue_count"),
            ([{"id": "si-control", "missing_roles": ["not_a_role"]}], None, "unknown role"),
        ]
        for records, count, message in variants:
            with self.subTest(message=message):
                self._write_program_output_exceptions(records, count)
                report = self.lib.completeness_report(self.root, [self.basis], [self.case])
                self.assertEqual(report["gate_status"], "blocked")
                self.assertTrue(any(message in issue for issue in report["integrity_issues"]))

    def _make_fhi_aims(self, task="g0w0_band"):
        """把 ABACUS band fixture 换成等价完整的 FHI-aims 前端案例。"""
        block = (
            "  species        Si\n"
            "    nucleus             14\n"
            "    mass                28.0855\n"
            "    valence      3  s   2.\n"
            "    ion_occ      3  s   1.\n"
            "     hydro 3 d 4.2\n"
            "     ionic 3 s auto\n"
            "for_aux     hydro 5 g 9.4\n")
        payload = self._add_file(
            "data/elements/Si/species_defaults/" + hashlib.sha256(block.encode()).hexdigest()[:12] + ".in",
            block.encode(), "species_defaults")
        payload["original_name"] = "Si species defaults pasted in control.in"
        self.basis = {"id": "Si-aims-test", "element": "Si", "files": [payload]}
        self.case["species"] = [{"element": "Si", "set_id": "Si-aims-test"}]
        self.case["software"] = {"fhi_aims": {"commit": "c" * 40}, "librpa": {"commit": "b" * 40}}
        self.case["workflow"] = {"frontend": "fhi_aims", "task": task}
        control = "xc               pbe\nk_grid  8  8  8\n" + block
        inputs = [
            self._input("control.in", control.encode()),
            self._input("geometry.in",
                        b"atom_frac 0.125 0.125 0.125 Si\natom_frac 0.875 0.875 0.875 Si\n"
                        b"lattice_vector 0.0 2.7 2.7\nlattice_vector 2.7 0.0 2.7\nlattice_vector 2.7 2.7 0.0\n"),
        ]
        if task != "gw":
            inputs.append(self._input("librpa.in",
                                      b"task = rpa\nnfreq = 16\n" if task == "rpa" else b"task = g0w0_band\nnfreq = 32\n"))
        self.case["files"]["inputs"] = inputs

    def test_fhi_aims_frontend_is_accepted_with_fhi_aims_software(self):
        self._make_fhi_aims()
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_fhi_aims_frontend_rejects_abacus_software_claim(self):
        self._make_rpa_energy()
        self.case["workflow"]["frontend"] = "fhi_aims"
        with self.assertRaisesRegex(ValueError, "FHI-aims.*ABACUS"):
            self.lib.validate(self.root, [self.basis], [self.case])

    def test_fhi_aims_rpa_energy_record_is_accepted(self):
        self._make_rpa_energy()
        self._make_fhi_aims(task="rpa")
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_fhi_aims_pure_gw_record_requires_no_librpa_input(self):
        self._make_fhi_aims(task="gw")
        self.case["software"].pop("librpa")
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])
        self._make_fhi_aims()
        self.case["files"]["inputs"] = [item for item in self.case["files"]["inputs"]
                                        if not item["path"].endswith("librpa.in")]
        self.assertTrue(any("input librpa.in" in issue for issue in self.issues()))

    def test_fhi_aims_librpa_workflow_still_requires_librpa_identity(self):
        self._make_fhi_aims()
        self.case["software"]["librpa"] = {"commit": None, "missing_reason": "not retained"}
        self.assertTrue(any("software.librpa.identity" in issue for issue in self.issues()))

    def test_fhi_aims_species_defaults_block_must_hash_match(self):
        self._make_fhi_aims()
        control = next(item for item in self.case["files"]["inputs"] if item["path"].endswith("control.in"))
        path = self.root / control["path"]
        path.write_bytes(path.read_bytes().replace(b"hydro 3 d 4.2", b"hydro 3 d 4.3"))
        control["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertTrue(any("hash-match" in issue for issue in self.issues()))

    def test_fhi_aims_geometry_labels_must_match_species(self):
        self._make_fhi_aims()
        geometry = next(item for item in self.case["files"]["inputs"] if item["path"].endswith("geometry.in"))
        path = self.root / geometry["path"]
        path.write_bytes(path.read_bytes().replace(b" Si\n", b" Ge\n", 1))
        geometry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertTrue(any("atom species labels" in issue for issue in self.issues()))

    def test_large_system_gw_uses_only_auxiliary_evidence_production_input(self):
        self._make_large_system_gw()
        nscf_data = b"INPUT_PARAMETERS\ncalculation nscf\nntype 1\nexx_pca_threshold 10\n"
        self._add_file(self.prefix + "inputs/INPUT_nscf", nscf_data, "inputs")
        self.lib.validate(self.root, [self.basis], [self.case])
        self.assertEqual(self.issues(), [])

    def test_large_system_gw_requires_scale_runtime_resources_and_logs(self):
        self._make_large_system_gw()
        for container, field in (("computational_scale", "atom_count"), ("performance", "wall_time_seconds"),
                                 ("performance", "nodes"), ("performance", "mpi_ranks"),
                                 ("performance", "omp_threads_per_rank")):
            with self.subTest(container=container, field=field):
                value = self.case[container].pop(field)
                self.assertTrue(any(container in issue or "performance" in issue for issue in self.issues()))
                self.case[container][field] = value
        self.case["files"]["logs"] = []
        self.assertTrue(any("logs" in issue for issue in self.issues()))

    def test_large_system_gw_rejects_incomplete_nonfinite_or_mismatched_qp_evidence(self):
        self._make_large_system_gw()
        qp = self.case["files"]["results"][0]
        original = (self.root / qp["path"]).read_bytes()
        for data in (original.replace(b"libRPA finished successfully", b"stopped"),
                     original.replace(b"8.00000", b"nan")):
            with self.subTest(data=data[-24:]):
                (self.root / qp["path"]).write_bytes(data)
                qp["sha256"] = hashlib.sha256(data).hexdigest()
                self.assertTrue(any("complete finite QP table" in issue for issue in self.issues()))
        (self.root / qp["path"]).write_bytes(original)
        qp["sha256"] = hashlib.sha256(original).hexdigest()
        self.case["computational_scale"]["state_count"] = 3
        self.assertTrue(any("state_count" in issue for issue in self.issues()))

    def test_ordinary_band_record_still_requires_a_band_figure(self):
        self.case["files"]["figures"] = []
        self.assertTrue(any("band figure" in issue for issue in self.issues()))

    def test_completeness_report_keeps_complete_and_incomplete_cases(self):
        import copy
        other = copy.deepcopy(self.case)
        other["id"] = "si-missing"
        other["species"] = []
        other["missing"] = ["exact assets unavailable"]
        other["files"] = {}
        other["properties"] = []
        report = self.lib.completeness_report(self.root, [self.basis], [self.case, other])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["stats"]["total"], 2)
        self.assertEqual(report["stats"]["complete"], 1)
        self.assertEqual(report["stats"]["incomplete"], 1)
        self.assertEqual(report["cases"][0]["issues"], [])
        self.assertIn("inputs", report["cases"][1]["missing_categories"])
        self.assertIn("basis_binding", report["stats"]["missing_categories"])
        json.dumps(report, allow_nan=False)

    def test_report_schema_failure_blocks_and_keeps_case_evidence(self):
        self.case["software"]["abacus"]["commit"] = "abc1234"
        report = self.lib.completeness_report(self.root, [self.basis], [self.case])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["stats"]["incomplete"], 1)
        self.assertTrue(report["integrity_issues"])
        self.assertIn("integrity", report["cases"][0]["missing_categories"])

    def test_cli_writes_complete_json_report_and_still_blocks(self):
        element_dir = self.root / "data/elements/Si/sets/Si-test"
        element_dir.mkdir(parents=True)
        (element_dir / "set.json").write_text(json.dumps(self.basis))
        self.case["software"]["librpa"]["commit"] = None
        (self.root / self.prefix / "record.json").write_text(json.dumps(self.case))
        output = self.root / "reports/completeness.json"
        result = subprocess.run([sys.executable, str(ROOT / "scripts/library.py"), "--root", str(self.root),
                                 "--check-completeness", "--completeness-report", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("si-control", result.stdout)
        report = json.loads(output.read_text())
        self.assertEqual(report["stats"]["total"], 1)
        self.assertEqual(report["status"], "blocked")
        self.assertIn("software", report["cases"][0]["missing_categories"])

    def test_explicit_sampled_path_gaps_are_not_misclassified_as_missing(self):
        for key in ("sampled_path_gap_ev", "path_gap"):
            with self.subTest(key=key):
                entry = self.case["properties"][0]
                entry["key"] = key
                entry["label"] = "Sampled path gap"
                self.assertEqual(self.issues(), [])
        entry = self.case["properties"][2]
        entry["key"] = "summary_value"
        entry["label"] = "Archived GW path gap"
        self.assertEqual(self.issues(), [])
        entry["label"] = "Unrelated observable"
        entry["definition"] = "GW reported quantity"
        self.assertTrue(any("GW" in issue and "band_gap" in issue for issue in self.issues()))

    def test_restricted_gw_observable_does_not_claim_global_gap(self):
        entry = self.case["properties"][2]
        entry["key"] = "restricted_frontier_path_gap"
        entry["definition"] = "raw-band-5 restricted frontier path gap; not a complete-spectrum fundamental gap"
        self.assertEqual(self.issues(), [])
        self.assertEqual(entry["key"], "restricted_frontier_path_gap")
        entry["key"] = "unscoped_observable"
        entry["definition"] = "GW observable"
        self.assertTrue(any("GW" in issue and "band_gap" in issue for issue in self.issues()))

    def test_metal_records_report_metal_band_width_instead_of_gap(self):
        self.case["material_class"] = "metal"
        for entry in self.case["properties"]:
            entry["key"] = "metal_band_width"
            entry["label"] = "Metallic band width"
            entry["definition"] = "Energy span along the sampled k path of the bands crossing the Fermi level; metal, no gap"
        self.assertEqual(self.issues(), [])
        self.case["properties"][2]["definition"] = "GW observable with no E_F statement"
        self.assertTrue(any("GW" in issue and "band_gap" in issue for issue in self.issues()))
        self.case["properties"][2]["definition"] = "Energy span of the bands crossing the Fermi level"
        self.assertEqual(self.issues(), [])
        self.case["material_class"] = "altermagnet"
        self.assertTrue(any("GW" in issue and "band_gap" in issue for issue in self.issues()))

    def test_material_class_must_be_registered(self):
        for value in ("altermagnet", "metal", None):
            self.case["material_class"] = value
            self.lib.validate(self.root, [self.basis], [self.case])
        self.case["material_class"] = "semimetal"
        with self.assertRaises(ValueError):
            self.lib.validate(self.root, [self.basis], [self.case])

    def test_hash_integrity_is_not_weakened_by_completeness(self):
        item = self.case["files"]["results"][0]
        (self.root / item["path"]).write_bytes(b"0 -2 2\n1 -1 3\n")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.lib.check_completeness(self.root, [self.basis], [self.case])

    def test_all_incomplete_case_ids_and_issues_are_reported(self):
        self.case["species"] = []
        self.case["missing"] = ["missing exact assets"]
        self.case["files"]["inputs"] = []
        with self.assertRaises(ValueError) as caught:
            self.lib.check_completeness(self.root, [self.basis], [self.case])
        self.assertIn("si-control", str(caught.exception))
        self.assertIn("species", str(caught.exception))
        self.assertIn("librpa.in", str(caught.exception))

    def test_strict_validation_and_public_preview_are_separate(self):
        validation = (ROOT / ".github/workflows/validate.yml").read_text()
        pages = (ROOT / ".github/workflows/pages.yml").read_text()
        self.assertIn("--check-completeness", validation)
        self.assertNotIn("--check-completeness", pages)
        self.assertIn("export_missing_evidence.py --check --report-output", pages)
        self.assertIn("--check-catalog", pages)
        self.assertIn("build_indexes.py --check", pages)
        self.assertIn("public_scan.py", pages)
        self.assertIn("unittest discover", pages)
        self.assertIn("node --test", pages)
        for text in (validation, pages):
            self.assertNotIn("continue-on-error", text)
            self.assertNotIn("|| true", text)

    def test_external_sync_binds_publish_and_verifies_before_push(self):
        workflow = (ROOT / ".github/workflows/external-archive-sync.yml").read_text()
        pages = (ROOT / ".github/workflows/pages.yml").read_text()
        self.assertIn('EXPECTED_SHA: ${{ github.event.workflow_run.head_sha || github.sha }}', workflow)
        self.assertIn('echo "publish_sha=$EXPECTED_SHA" >> "$GITHUB_OUTPUT"', workflow)
        self.assertIn("git --literal-pathspecs rm --quiet --pathspec-from-file=converted-paths.txt", workflow)
        self.assertNotIn("git rm --quiet $(cat converted-paths.txt)", workflow)
        self.assertLess(workflow.index("Pre-push gate"), workflow.index("Push the verified externalization commit"))
        self.assertNotIn("--diff-filter=AD", workflow)
        self.assertNotIn("scripts/verify_post_sync.py --skip-hash --live", workflow)
        self.assertIn('PUBLISH_SHA: ${{ github.sha }}', pages)
        self.assertIn('PUBLISH_BASE: ${{ github.event.before }}', pages)
        self.assertIn('--live-base "$PUBLISH_BASE"', pages)
        self.assertIn("queue: max", pages)
        self.assertIn("--skip-hash --skip-tree", pages)
        self.assertIn('--live-commit "$PUBLISH_SHA"', pages)
        self.assertLess(pages.index("uses: actions/deploy-pages@v4"),
                        pages.index("Verify deployed revision and changed payload paths"))


class ReferencedTierTests(unittest.TestCase):
    """外部对象存储档：字节离开仓库后，记录保持身份与完整性锚点。"""

    REVISION = "a" * 40
    EXTERNAL = f"https://huggingface.co/datasets/AroundPeking/LibRPA-database/resolve/{REVISION}/data/calculations/3d/Si/si-control/logs/librpa.out"
    BACKUP = f"https://hf-mirror.com/datasets/AroundPeking/LibRPA-database/resolve/{REVISION}/data/calculations/3d/Si/si-control/logs/librpa.out"

    @classmethod
    def setUpClass(cls):
        script = ROOT / "scripts/library.py"
        sys.path.insert(0, str(script.parent))
        spec = importlib.util.spec_from_file_location("library", script)
        cls.lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lib)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        payload = self.root / "elements/Si/pseudopotentials/test.upf"
        payload.parent.mkdir(parents=True)
        payload.write_bytes(b"scientific payload\n")
        basis_file = {"path": payload.relative_to(self.root).as_posix(),
                      "sha256": hashlib.sha256(payload.read_bytes()).hexdigest(), "role": "pp"}
        self.set = {"id": "Si-test", "element": "Si", "files": [basis_file]}
        self.case = {"id": "si-control", "dimension": "3d", "material": "Si",
                     "species": [{"element": "Si", "set_id": "Si-test"}],
                     "software": {"abacus": {"commit": None}, "librpa": {"commit": None}},
                     "files": {}, "recommendation": None}

    def tearDown(self):
        self.tmp.cleanup()

    def _referenced_entry(self, **overrides):
        entry = {"path": "data/calculations/3d/Si/si-control/logs/librpa.out",
                 "sha256": "a" * 64, "size_bytes": 9000000, "role": "log",
                 "tier": "referenced", "external_url": self.EXTERNAL,
                 "external_url_backup": self.BACKUP}
        entry.update(overrides)
        return entry

    def test_referenced_log_passes_validation_without_local_bytes(self):
        self.case["files"] = {"logs": [self._referenced_entry()]}
        self.lib.validate(self.root, [self.set], [self.case])

    def test_referenced_tier_requires_positive_size(self):
        self.case["files"] = {"logs": [self._referenced_entry(size_bytes=0)]}
        with self.assertRaisesRegex(ValueError, "positive integer size_bytes"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_referenced_tier_requires_https_dotted_host(self):
        for url in ("http://huggingface.co/datasets/x/resolve/main/a",
                    "https://localhost/datasets/x/resolve/main/a",
                    "ftp://example.com/a", "https://exa mple.com/a", None, 5):
            self.case["files"] = {"logs": [self._referenced_entry(external_url=url)]}
            with self.assertRaisesRegex(ValueError, "https external_url"):
                self.lib.validate(self.root, [self.set], [self.case])

    def test_referenced_backup_url_must_be_https(self):
        self.case["files"] = {"logs": [self._referenced_entry(external_url_backup="http://mirror.example/a")]}
        with self.assertRaisesRegex(ValueError, "external_url_backup"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_huggingface_urls_require_an_immutable_commit_oid(self):
        for field in ("external_url", "external_url_backup"):
            for revision in ("main", "latest", "a" * 39, "A" * 40):
                with self.subTest(field=field, revision=revision):
                    entry = self._referenced_entry(**{
                        field: f"https://huggingface.co/datasets/x/y/resolve/{revision}/data/a.log"
                    })
                    self.case["files"] = {"logs": [entry]}
                    with self.assertRaisesRegex(ValueError, "full commit OID"):
                        self.lib.validate(self.root, [self.set], [self.case])

    def test_unknown_tier_values_are_rejected(self):
        self.case["files"] = {"logs": [self._referenced_entry(tier="remote")]}
        with self.assertRaisesRegex(ValueError, "unsupported tier"):
            self.lib.validate(self.root, [self.set], [self.case])

    def test_referenced_inputs_pass_validation(self):
        # Calculation inputs may move to the external archive; structure
        # identity and evidence gates read them through the hash-verifying
        # resolver instead of repository bytes.
        entry = self._referenced_entry(
            path="data/calculations/3d/Si/si-control/inputs/librpa.in", role="input")
        self.case["files"] = {"inputs": [entry]}
        self.lib.validate(self.root, [self.set], [self.case])

    def test_basis_payloads_must_keep_local_bytes(self):
        remote = self.root / "remote.abfs"
        remote.write_bytes(b"external bytes\n")
        entry = {"path": remote.relative_to(self.root).as_posix(),
                 "sha256": hashlib.sha256(remote.read_bytes()).hexdigest(), "role": "abf",
                 "size_bytes": 17, "tier": "referenced", "external_url": self.EXTERNAL}
        remote.unlink()
        broken = {"id": "Si-remote", "element": "Si", "files": [entry]}
        with self.assertRaisesRegex(ValueError, "must keep repository-local bytes"):
            self.lib.validate(self.root, [broken], [self.case])

    def _seed_external_cache(self, entry: dict, data: bytes) -> None:
        digest = hashlib.sha256(data).hexdigest()
        entry["sha256"] = digest
        cache = self.root / ".external-cache" / digest[:2] / digest
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)

    def test_referenced_evidence_reads_through_hash_verified_cache(self):
        # completeness 通过回源解析器读取 referenced 证据：缓存字节与声明
        # 哈希一致时，performance 证据要求被满足，不再产生阻断项。
        entry = self._referenced_entry()
        self._seed_external_cache(entry, b"timing evidence bytes\n" * 64)
        self.case["files"] = {"logs": [entry]}
        self.case["performance"] = {
            "cluster_label": "cluster", "wall_time_seconds": 100, "nodes": 1,
            "mpi_ranks": 1, "omp_threads_per_rank": 1, "evidence": [entry["path"]],
        }
        self.lib.validate(self.root, [self.set], [self.case])
        issues = self.lib.completeness_issues(self.root, [self.set], self.case)
        self.assertFalse(any("performance.evidence" in issue for issue in issues), issues)

    def test_unreachable_external_evidence_fails_loudly(self):
        # 外部档案不可达时门禁必须响亮失败，而不是把证据当作缺失静默放行。
        entry = self._referenced_entry(external_url="https://127.0.0.1:9/a")
        self.case["files"] = {"logs": [entry]}
        self.case["performance"] = {
            "cluster_label": "cluster", "wall_time_seconds": 100, "nodes": 1,
            "mpi_ranks": 1, "omp_threads_per_rank": 1, "evidence": [entry["path"]],
        }
        self.lib.validate(self.root, [self.set], [self.case])
        with mock.patch.object(self.lib.urllib.request, "urlopen", side_effect=OSError("offline")) as fetch, \
                mock.patch.object(self.lib.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "external payload unreachable"):
                self.lib.completeness_issues(self.root, [self.set], self.case)
        self.assertEqual(fetch.call_count, 6)  # three attempts at primary and mirror

    def test_referenced_local_remnant_must_match_the_complete_declared_hash(self):
        payload = b"verified local bytes\n"
        entry = self._referenced_entry(sha256=hashlib.sha256(payload).hexdigest(),
                                       size_bytes=len(payload))
        local = self.root / entry["path"]
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(payload)
        with mock.patch.object(self.lib, "_external_bytes") as external:
            self.assertEqual(self.lib._payload_bytes(self.root, entry, limit=8), payload[:8])
        external.assert_not_called()
        local.write_bytes(b"stale local remnant\n")
        with mock.patch.object(self.lib, "_external_bytes", return_value=payload) as external:
            self.assertEqual(self.lib._payload_bytes(self.root, entry, limit=8), payload[:8])
        external.assert_called_once()

    def test_primary_failure_or_hash_mismatch_falls_back_to_verified_mirror(self):
        for mode in ("transport", "hash"):
            with self.subTest(mode=mode):
                payload = f"correct {mode} payload\n".encode()
                entry = self._referenced_entry(sha256=hashlib.sha256(payload).hexdigest(),
                                               size_bytes=len(payload))
                local = self.root / entry["path"]
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(b"stale local remnant\n")
                calls = []

                def fetch(request, timeout):
                    calls.append(request.full_url)
                    if request.full_url == self.EXTERNAL:
                        if mode == "transport":
                            raise OSError("primary offline")
                        return io.BytesIO(b"wrong primary bytes")
                    return io.BytesIO(payload)

                with mock.patch.object(self.lib.urllib.request, "urlopen", side_effect=fetch), \
                        mock.patch.object(self.lib.time, "sleep"):
                    self.assertEqual(self.lib._payload_bytes(self.root, entry, limit=7), payload[:7])
                self.assertIn(self.BACKUP, calls)
                cache = self.root / ".external-cache" / entry["sha256"][:2] / entry["sha256"]
                self.assertEqual(cache.read_bytes(), payload)

    def test_log_index_accepts_referenced_entries_without_local_bytes(self):
        from build_indexes import _portable_file
        entry = self._referenced_entry()
        self.assertIsNone(_portable_file(self.root, entry, "si-control.files.logs"))
        local = self.root / "data/calculations/3d/Si/si-control/logs/librpa.out"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"local copy still present\n")
        plain = {"path": entry["path"],
                 "sha256": hashlib.sha256(local.read_bytes()).hexdigest()}
        self.assertIsNotNone(_portable_file(self.root, plain, "si-control.files.logs"))


class ExternalizeScriptTests(unittest.TestCase):
    """externalize_files.py 的转换回路：plan → stage → apply → unapply。"""

    REVISION = "b" * 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.record_dir = self.root / "data/calculations/3d/Si/si-control"
        log = self.record_dir / "logs/librpa.out"
        log.parent.mkdir(parents=True)
        log.write_bytes(b" LibRPA workflow log " * 50000)
        digest = hashlib.sha256(log.read_bytes()).hexdigest()
        self.repo_relative = log.relative_to(self.root).as_posix()
        self.record_path = self.record_dir / "record.json"
        self.record = {"id": "si-control", "dimension": "3d", "material": "Si",
                       "files": {"logs": [{"path": self.repo_relative, "sha256": digest,
                                            "size_bytes": log.stat().st_size}]}}
        self.original_bytes = (json.dumps(self.record, ensure_ascii=False, indent=2) + "\n").encode()
        self.record_path.write_bytes(self.original_bytes)
        self.script = ROOT / "scripts/externalize_files.py"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *arguments):
        result = subprocess.run([sys.executable, str(self.script), "--root", str(self.root), *arguments],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_plan_stage_apply_unapply_round_trip(self):
        plan_path = self.root / "plan.json"
        self._run("plan", "--paths", self.repo_relative, "-o", str(plan_path))
        plan = json.loads(plan_path.read_text())
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["group"], "logs")
        staging = self.root / "staging"
        self._run("stage", "--plan", str(plan_path), "--dest", str(staging))
        staged = staging / self.repo_relative
        self.assertTrue(staged.is_file())
        self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), plan[0]["sha256"])
        plan[0]["revision"] = self.REVISION
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        self._run("apply", "--plan", str(plan_path),
                  "--url-base", "https://huggingface.co/datasets/AroundPeking/LibRPA-database",
                  "--backup-base", "https://hf-mirror.com/datasets/AroundPeking/LibRPA-database")
        converted = json.loads(self.record_path.read_text())
        entry = converted["files"]["logs"][0]
        self.assertEqual(entry["tier"], "referenced")
        self.assertEqual(entry["external_url"],
                         f"https://huggingface.co/datasets/AroundPeking/LibRPA-database/resolve/{self.REVISION}/" + self.repo_relative)
        self.assertEqual(entry["external_url_backup"],
                         f"https://hf-mirror.com/datasets/AroundPeking/LibRPA-database/resolve/{self.REVISION}/" + self.repo_relative)
        self.assertEqual(entry["sha256"], plan[0]["sha256"])
        self._run("unapply", "--paths", self.repo_relative)
        self.assertEqual(self.record_path.read_bytes(), self.original_bytes)

    def test_apply_rejects_non_https_url_base(self):
        plan_path = self.root / "plan.json"
        self._run("plan", "--paths", self.repo_relative, "-o", str(plan_path))
        result = subprocess.run([sys.executable, str(self.script), "--root", str(self.root), "apply",
                                 "--plan", str(plan_path), "--url-base", "http://127.0.0.1:8766"],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("https", result.stderr)

    def test_apply_rejects_a_plan_without_an_uploaded_revision(self):
        plan_path = self.root / "plan.json"
        self._run("plan", "--paths", self.repo_relative, "-o", str(plan_path))
        result = subprocess.run([sys.executable, str(self.script), "--root", str(self.root), "apply",
                                 "--plan", str(plan_path),
                                 "--url-base", "https://huggingface.co/datasets/AroundPeking/LibRPA-database"],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("full immutable commit OID", result.stderr)

    def test_apply_converts_every_item_that_shares_a_record(self):
        # A plan can hold several payloads from the same record; every entry
        # must be rewritten, not only the first one.
        second = self.record_dir / "logs/librpa_second.out"
        second.write_bytes(b" second workflow log " * 40000)
        second_digest = hashlib.sha256(second.read_bytes()).hexdigest()
        second_relative = second.relative_to(self.root).as_posix()
        record = json.loads(self.record_path.read_text())
        record["files"]["logs"].append({"path": second_relative, "sha256": second_digest,
                                        "size_bytes": second.stat().st_size})
        self.record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        plan_path = self.root / "plan.json"
        self._run("plan", "--paths", self.repo_relative, second_relative, "-o", str(plan_path))
        plan = json.loads(plan_path.read_text())
        self.assertEqual(len(plan), 2)
        self.assertEqual({item["path"] for item in plan}, {self.repo_relative, second_relative})
        for item in plan:
            item["revision"] = self.REVISION
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        self._run("apply", "--plan", str(plan_path),
                  "--url-base", "https://huggingface.co/datasets/AroundPeking/LibRPA-database",
                  "--backup-base", "https://hf-mirror.com/datasets/AroundPeking/LibRPA-database")
        converted = json.loads(self.record_path.read_text())
        for entry in converted["files"]["logs"]:
            self.assertEqual(entry["tier"], "referenced", entry["path"])
            self.assertTrue(entry["external_url"].startswith("https://huggingface.co/datasets/"))
            self.assertTrue(entry["external_url_backup"].startswith("https://hf-mirror.com/datasets/"))

    def test_pin_rewrites_existing_primary_and_mirror_urls(self):
        record = json.loads(self.record_path.read_text())
        entry = record["files"]["logs"][0]
        entry.update(tier="referenced",
                     external_url="https://huggingface.co/datasets/AroundPeking/LibRPA-database/resolve/main/" + self.repo_relative,
                     external_url_backup="https://hf-mirror.com/datasets/AroundPeking/LibRPA-database/resolve/main/" + self.repo_relative)
        self.record_path.write_text(json.dumps(record), encoding="utf-8")
        self._run("pin", "--revision", self.REVISION)
        pinned = json.loads(self.record_path.read_text())["files"]["logs"][0]
        self.assertIn(f"/resolve/{self.REVISION}/", pinned["external_url"])
        self.assertIn(f"/resolve/{self.REVISION}/", pinned["external_url_backup"])
        self.assertNotIn("/resolve/main/", self.record_path.read_text())

    def test_bulk_upload_records_one_commit_oid_for_the_whole_plan(self):
        spec = importlib.util.spec_from_file_location("externalize_upload_test", self.script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ROOT = self.root
        plan = module.build_plan([self.repo_relative], 0)
        calls = []

        class FakeApi:
            def whoami(self):
                return {"name": "AroundPeking"}

            def create_repo(self, *args, **kwargs):
                return None

            def upload_folder(self, **kwargs):
                calls.append(kwargs)
                self.uploaded_bytes = (Path(kwargs["folder_path"]) / self_relative).read_bytes()
                return SimpleNamespace(oid=ExternalizeScriptTests.REVISION)

        self_relative = self.repo_relative
        with mock.patch.dict(sys.modules, {"huggingface_hub": SimpleNamespace(HfApi=FakeApi)}):
            self.assertEqual(module.cmd_upload(plan, "AroundPeking/LibRPA-database", bulk=True), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual({item.get("revision") for item in plan}, {self.REVISION})


class QSGWConvergenceTests(unittest.TestCase):
    """QSGW intakes must archive the standard iteration-convergence figure."""

    # Reuse the completeness fixture without inheriting its QSGW-unaware tests.
    @classmethod
    def setUpClass(cls):
        LibraryTests.setUpClass()
        cls.lib = LibraryTests.lib

    _add_file = LibraryTests._add_file
    _input = CompletenessTests._input
    _add_method = CompletenessTests._add_method
    issues = CompletenessTests.issues
    tearDown = CompletenessTests.tearDown

    SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
           b'<text>QSGW convergence (Iter 0-7): band gap eV and residuals</text>'
           b'<path d="M 0 80 L 100 50 L 200 20" fill="none" stroke="black"/></svg>')

    def setUp(self):
        CompletenessTests.setUp(self)
        self.case["workflow"] = {"frontend": "abacus", "task": "qsgw",
                                 "qsgw_iterations_completed": 7}
        self.iterations = self._add_file(self.prefix + "results/qsgw_iterations.dat",
                                         b"iter max_delta_eV gap_eV\n0 0.0 1.0\n1 0.1 1.4\n", "results")
        self.case["files"]["results"].append(self.iterations)
        self.svg = self._add_file(self.prefix + "figures/qsgw_gap_convergence.svg", self.SVG, "figures")
        self.svg["source_paths"] = [self.iterations["path"]]
        self.svg["display_priority"] = "primary"
        self.audit = {"schema_version": 1, "calculation_id": "si-control",
                      "iterations_sha256": self.iterations["sha256"],
                      "iterations": [{"iter": 0, "gap_ev": 1.0}, {"iter": 1, "gap_ev": 1.4}]}
        self.sidecar = self._add_file(self.prefix + "figures/qsgw_gap_convergence.json",
                                      json.dumps(self.audit).encode(), "figures")
        self.sidecar["source_paths"] = [self.iterations["path"]]
        self.case["files"]["figures"].extend([self.svg, self.sidecar])

    def _rewrite(self, item, data):
        (self.root / item["path"]).write_bytes(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()

    def _convergence_issues(self):
        return [issue for issue in self.issues() if issue.startswith("qsgw_convergence:")]

    def test_complete_qsgw_convergence_archive_is_accepted(self):
        self.assertEqual(self.issues(), [])

    def test_qsgw_without_convergence_figure_or_sidecar_is_blocked(self):
        self.case["files"]["figures"] = self.case["files"]["figures"][:1]
        issues = self._convergence_issues()
        self.assertTrue(any("qsgw_gap_convergence.svg is required" in issue for issue in issues))
        self.assertTrue(any("audit sidecar is required" in issue for issue in issues))

    def test_qsgw_without_iteration_data_is_blocked(self):
        self.case["files"]["results"] = [item for item in self.case["files"]["results"]
                                         if item is not self.iterations]
        self.assertTrue(any("qsgw_iterations.dat" in issue for issue in self._convergence_issues()))

    def test_convergence_figure_needs_same_record_iteration_provenance(self):
        for sources, priority in (([], "primary"), (["another/results/qsgw_iterations.dat"], "primary"),
                                  ([self.iterations["path"]], None), ([self.iterations["path"]], "secondary")):
            with self.subTest(sources=sources, priority=priority):
                self.svg["source_paths"] = sources
                self.svg["display_priority"] = priority
                self.assertTrue(any("same-record source_paths" in issue for issue in self._convergence_issues()))
        self.svg["source_paths"] = [self.iterations["path"]]
        self.svg["display_priority"] = "primary"
        self.sidecar["source_paths"] = []
        self.assertTrue(any("qsgw_gap_convergence.json" in issue for issue in self._convergence_issues()))

    def test_empty_corrupt_and_nonconvergence_figures_are_rejected(self):
        for data in (b"", b"not an svg",
                     b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'):
            with self.subTest(data=data[:20]):
                self._rewrite(self.svg, data)
                self.assertTrue(any("empty, unreadable" in issue for issue in self._convergence_issues()))

    def test_audit_sidecar_must_bind_the_real_iteration_bytes(self):
        for field, value in (("iterations_sha256", "0" * 64), ("calculation_id", "other-record"),
                             ("iterations", []), ("iterations", [{"gap_ev": 1.0}])):
            with self.subTest(field=field, value=value):
                audit = dict(self.audit)
                audit[field] = value
                self._rewrite(self.sidecar, json.dumps(audit).encode())
                self.assertTrue(any("iteration rows and the" in issue for issue in self._convergence_issues()))
        self._rewrite(self.sidecar, b"not json")
        self.assertTrue(any("iteration rows and the" in issue for issue in self._convergence_issues()))

    def test_non_qsgw_records_need_no_convergence_figure(self):
        self.case.pop("workflow")
        self.case["files"]["results"] = [item for item in self.case["files"]["results"]
                                         if item is not self.iterations]
        self.case["files"]["figures"] = self.case["files"]["figures"][:1]
        self.assertEqual(self.issues(), [])


if __name__ == "__main__":
    unittest.main()
