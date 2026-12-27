import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import { renderMlGwDataset, renderMlGwDatasetBandPlot, installMlGwDataset } from "../database/ml-gw-dataset.mjs";
import { parseStructure } from "../database/structure.mjs";
import { renderMlGw } from "../database/ml-gw.mjs";

const ROOT = path.resolve(import.meta.dirname, "..");
const DATA_PATH = path.join(ROOT, "database", "ml-gw", "dataset.json");

function sha256(filePath) {
  return crypto.createHash("sha256").update(fs.readFileSync(filePath)).digest("hex");
}

function uiState(overrides = {}) {
  return {
    tab: "dataset", datasetId: null, datasetSplit: "all", datasetLayers: "all", datasetQuery: "",
    datasetBandMode: "both", datasetBandWindow: "full", datasetBandsCache: new Map(), ...overrides,
  };
}

test("database/ml-gw/dataset.json schema and SHA-256 integrity", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  assert.equal(data.section, "ml-gw-dataset");
  assert.equal(data.counts.total, 122);
  assert.equal(data.configs.length, 122);
  assert.equal(data.source.cluster, "df_dcu");
  assert.ok(data.g0w0_transitions["G-K"] >= 90);

  for (const entry of data.configs) {
    assert.equal(entry.twist_angle_deg, 0);
    assert.equal(entry.metrics.g0w0.transition, `${entry.metrics.g0w0.vbm_label}-${entry.metrics.g0w0.cbm_label}`);
    for (const file of [entry.record_file, ...(entry.files || [])].filter(Boolean)) {
      const abs = path.join(ROOT, file.path);
      assert.ok(fs.existsSync(abs), `missing ${file.path}`);
      assert.equal(fs.statSync(abs).size, file.size_bytes, `size mismatch ${file.path}`);
      assert.equal(sha256(abs), file.sha256, `sha256 mismatch ${file.path}`);
    }
    for (const role of ["dft_input", "kpoints", "gw_input", "pseudopotential", "nao_basis"]) {
      assert.ok(entry.files.some(f => f.role === role), `${entry.id} missing ${role}`);
    }
    assert.ok(entry.ab_initio_setup, `${entry.id} missing ab_initio_setup`);
    assert.equal(entry.ab_initio_setup.functional, "PBE");
    assert.equal(entry.ab_initio_setup.ecutwfc_ry, 120);
    assert.equal(entry.ab_initio_setup.nbands, entry.norb);
    const stru = entry.files.find(f => f.role === "structure");
    const structure = parseStructure(fs.readFileSync(path.join(ROOT, stru.path), "utf8"), "stru");
    assert.equal(structure.sites.length, entry.natoms);
    const bands = JSON.parse(fs.readFileSync(path.join(ROOT, entry.files.find(f => f.role === "bands_json").path), "utf8"));
    assert.equal(bands.bands_pbe.length, bands.s_path.length);
    assert.equal(bands.bands_gw.length, bands.s_path.length);
    assert.equal(bands.bands_gw[0].length, 8);
  }
});

test("renderMlGwDataset keeps a dataset tab, filters and a Materials-style detail panel", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  const html = renderMlGwDataset(data, uiState({ datasetId: "case_00_1l_eq" }));
  assert.match(html, /data-nav="ml-gw-dataset"/);
  assert.match(html, /data-mlgw-dataset-filter="datasetSplit"/);
  assert.equal((html.match(/data-mlgw-dataset-config=/g) || []).length, 122);
  assert.match(html, /id="mlgw-dataset-config-heading"/);
  assert.match(html, /Gap definition &amp; k-resolved values/);
  assert.match(html, /data-mlgw-dataset-bands-host="case_00_1l_eq"/);
  assert.match(html, /data-mlgw-dataset-structure-host="case_00_1l_eq"/);
  assert.match(html, /get_ml_gw_dataset_config\(/);

  const filtered = renderMlGwDataset(data, uiState({ datasetSplit: "test" }));
  assert.equal((filtered.match(/data-mlgw-dataset-config=/g) || []).length, 2);
  const bilayer = renderMlGwDataset(data, uiState({ datasetLayers: "2" }));
  assert.equal((bilayer.match(/data-mlgw-dataset-config=/g) || []).length, 112);
  const combined = renderMlGwDataset(data, uiState({ datasetSplit: "test", datasetLayers: "2" }));
  assert.equal((combined.match(/data-mlgw-dataset-config=/g) || []).length, 1);
  assert.match(combined, /case_20_2l_3r_biax_p2/);
  const found = renderMlGwDataset(data, uiState({ datasetQuery: "case_10_2l" }));
  assert.ok((found.match(/data-mlgw-dataset-config=/g) || []).length < 122);
  assert.match(found, /value="case_10_2l"/);
  assert.match(found, /data-mlgw-dataset-count/);
  assert.match(html, /Reproducibility: ABACUS \+ LibRPA inputs/);
  assert.match(html, /id="mlgw-dataset-setup-title"/);
  assert.match(html, /Mo_14e-4s2p2d1f-27-abf256\.orb/);
  assert.match(html, /librpa\.in/);
});

test("dataset filter and find controls dispatch state changes", () => {
  const handlers = {};
  const rows = ["case_00_1l_eq", "case_10_2l_2h_eq", "v3_00_2l_aa_eq"].map(id => ({
    dataset: { mlgwDatasetConfig: id }, textContent: id, hidden: false,
  }));
  const counter = { textContent: "" };
  const container = {
    addEventListener: (type, fn) => { (handlers[type] ||= []).push(fn); },
    querySelectorAll: sel => sel.includes("data-mlgw-dataset-config") ? rows : [],
    querySelector: sel => sel.includes("data-mlgw-dataset-count") ? counter : null,
  };
  const state = uiState();
  const changes = [];
  installMlGwDataset(container, {
    getData: () => ({ configs: [] }), getState: () => state,
    onChange: patch => changes.push(patch),
  });
  const fire = (type, target) => (handlers[type] || []).forEach(fn => fn({ target, preventDefault() {} }));

  const split = { dataset: { mlgwDatasetFilter: "datasetSplit" }, value: "test",
                  closest: sel => sel.includes("data-mlgw-dataset-filter") ? split : null };
  fire("change", split);
  assert.deepEqual(changes.at(-1), { datasetSplit: "test", datasetId: null });
  const layers = { dataset: { mlgwDatasetFilter: "datasetLayers" }, value: "2",
                   closest: sel => sel.includes("data-mlgw-dataset-filter") ? layers : null };
  fire("change", layers);
  assert.deepEqual(changes.at(-1), { datasetLayers: "2", datasetId: null });

  const search = { value: "case_10", matches: sel => sel.includes("data-mlgw-dataset-search") };
  fire("input", search);
  assert.equal(state.datasetQuery, "case_10");
  assert.deepEqual(rows.map(r => r.hidden), [true, false, true]);
  assert.equal(counter.textContent, "1 / 3 shown");
});

test("app.js dataset route is null-safe and cannot crash on filter re-render", () => {
  const app = fs.readFileSync(path.join(ROOT, "database", "app.js"), "utf8");
  assert.doesNotMatch(app, /target\.slice\("dataset\/"\.length\)/);
  assert.match(app, /location\.hash\.match\(\/\^#\\\/ml-gw\\\/\(dataset/);
});

test("renderMlGwDatasetBandPlot renders both methods with verified data", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  const entry = data.configs.find(c => c.id === "case_00_1l_eq");
  const bands = JSON.parse(fs.readFileSync(path.join(ROOT, entry.files.find(f => f.role === "bands_json").path), "utf8"));
  const html = renderMlGwDatasetBandPlot(entry, bands, uiState());
  assert.match(html, /name="mlgwDatasetBandMode"/);
  assert.match(html, /<polyline /);
  assert.match(html, /LibRPA G₀W₀ \(QP\)/);
  assert.match(html, /SCF-mesh k-points|SCF Monkhorst-Pack mesh/);
  const onlyGw = renderMlGwDatasetBandPlot(entry, bands, uiState({ datasetBandMode: "g0w0" }));
  assert.ok((onlyGw.match(/<polyline /g) || []).length <= (html.match(/<polyline /g) || []).length);
});

test("Twisted-predictions tab links to the dataset tab", () => {
  const cases = JSON.parse(fs.readFileSync(path.join(ROOT, "database", "ml-gw", "data.json"), "utf8"));
  const html = renderMlGw(cases, { caseId: cases.cases[0].id, bandsCache: new Map() });
  assert.match(html, /href="#\/ml-gw\/dataset"/);
  assert.match(html, /Dataset \(122\)/);
});
