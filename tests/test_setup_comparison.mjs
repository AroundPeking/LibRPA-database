import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compareCalculationSetups, renderSetupComparison, startingPoint } from "../database/setup-compare.mjs";
import { renderMaterial } from "../database/details.mjs";
import { structureFingerprint, primaryResult, bandGap } from "../database/records.mjs";

const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
const ids = [
  "mnf2-qsgw-hse06-k669-20261227",
  "mnf2-qsgw-k669-20261215",
  "mnf2-qsgw-pbe0-k669-20261227",
];
const mnf2 = ids.map(id => catalog.calculations.find(r => r.id === id));

test("MnF2 runs differ in starting point and QSGW cycles, not in structure or Hartree", () => {
  const cmp = compareCalculationSetups(mnf2);
  assert.equal(cmp.sameStructure, true);
  assert.equal(cmp.structureDifferent, false);
  assert.match(cmp.fingerprint, /^[0-9a-f]{64}$/);
  assert.deepEqual(cmp.columns.map(c => c.label), ["HSE06", "PBE", "PBE0"]);
  assert.deepEqual(cmp.columns.map(c => c.current), [true, false, false]);

  const diffs = Object.fromEntries(cmp.mainDiffs.map(row => [row.key, row.values]));
  assert.deepEqual(diffs.starting_point, ["HSE06", "PBE", "PBE0"]);
  assert.deepEqual(diffs.iterations, ["8 cycles", "10 cycles", "8 cycles"]);
  assert.deepEqual(diffs.headline, ["7.15718 eV", "7.07072 eV", "7.12099 eV"]);
  // The DFT numbers are the Kohn–Sham gaps of the starting points, not GW.
  assert.deepEqual(diffs.starting_gap, ["4.83057 eV", "2.32813 eV", "5.65962 eV"]);
  assert.equal(diffs.result, undefined, "no ambiguous 'primary result (catalog)' row remains");
  assert.ok(cmp.mainDiffs.every(row => row.differs), "the matrix only lists differing settings");
  assert.equal(cmp.held.find(row => row.key === "hartree").values[0], "Fixed (not iterated)");
  assert.equal(cmp.held.find(row => row.key === "k_mesh").values[0], "6×6×9");
  assert.ok(cmp.otherDiffs.some(row => row.key === "exx_hybrid_step"));
  assert.deepEqual(cmp.otherDiffs.find(row => row.key === "exx_hybrid_step").values, ["100", null, "100"]);
  assert.equal(cmp.evidenceGaps.length, 0);
  assert.ok(cmp.resultSpread.ks > 3.3 && cmp.resultSpread.ks < 3.34);
  assert.ok(cmp.resultSpread.gw > 0.08 && cmp.resultSpread.gw < 0.1);
});

test("the panel states the shared structure, the changed physics and the fixed ones", () => {
  const html = renderSetupComparison(mnf2);
  assert.match(html, /class="setup-badge setup-badge-same">Same structure/);
  assert.match(html, /f107980125a2/);
  assert.match(html, /What changed:<\/strong> mean-field starting point \(HSE06 \/ PBE \/ PBE0\); self-consistency cycles \(8 cycles \/ 10 cycles\)/);
  assert.match(html, /Kohn–Sham gaps spread 3\.33 eV across these runs, while final GW gaps spread 0\.09 eV/);
  assert.match(html, /Final GW gap \(reported\)/);
  assert.match(html, /Starting-point KS gap \(DFT\)/);
  assert.match(html, /not a GW result/);
  assert.match(html, /Identical in all runs/);
  assert.match(html, /Hartree potential in QSGW: Fixed \(not iterated\)/);
  assert.match(html, /Other differing physics parameters \(1\)/);
  assert.match(html, /Hybrid EXX update interval/);
  assert.match(html, /not archived/);
  assert.match(html, /setup-derived-mark/);
  assert.doesNotMatch(html, /Primary result \(catalog\)|Value shown in the explorer|not declared/);
  assert.doesNotMatch(html, /Different structures/);
  for (const label of ["HSE06", "PBE", "PBE0"]) assert.ok(html.includes(`>${label}<`), `missing column ${label}`);
  for (const value of ["7.15718 eV", "7.07072 eV", "7.12099 eV"]) assert.ok(html.includes(value));
});

test("the catalog primary result is the GW gap, not the starting-point KS gap", () => {
  for (const record of mnf2) {
    const primary = primaryResult(record);
    assert.equal(primary.label, "GW gap");
    assert.equal(primary.value, record.summary.value, `${record.id} reports its converged QSGW gap`);
    assert.notEqual(primary.value, bandGap(record, "DFT"));
  }
  const html = renderMaterial(mnf2[0], catalog.basis_sets, catalog.calculations);
  assert.match(html, /<span class="table-description">GW gap<\/span>/);
  assert.match(html, /7\.15718 <small>eV<\/small>/);
});

test("the MnF2 detail page keeps the existing gap comparison alongside the new panel", () => {
  const html = renderMaterial(mnf2[0], catalog.basis_sets, catalog.calculations);
  assert.match(html, /Same-structure calculations/);
  assert.match(html, /class="setup-compare"/);
  assert.match(html, /The matrix names the physical settings that changed/);
  assert.match(html, /class="compare-table"/);
  assert.match(html, /mnf2-qsgw-pbe0-k669-20261227/);
});

test("different structures are called out instead of being reported as identical", () => {
  const a = { id: "aims-si", structure_identity: { algorithm: "cell-sites-v1", sha256: "a".repeat(64) }, summary: { value: 1.24, unit: "eV" }, properties: [], files: {} };
  const b = { id: "abacus-si", structure_identity: { algorithm: "cell-sites-v1", sha256: "b".repeat(64) }, summary: { value: 1.2, unit: "eV" }, properties: [], files: {} };
  const cmp = compareCalculationSetups([a, b]);
  assert.equal(cmp.sameStructure, false);
  assert.equal(cmp.structureDifferent, true);
  const html = renderSetupComparison([a, b]);
  assert.match(html, /class="setup-badge setup-badge-different">Different structures/);
  assert.doesNotMatch(html, /setup-badge-same/);
});

test("a lone record renders no diff panel, and too many runs are capped", () => {
  assert.equal(renderSetupComparison([mnf2[0]]), "");
  const many = Array.from({ length: 10 }, (_, i) => ({
    ...mnf2[0], id: `run-${i}`, summary: { ...mnf2[0].summary, value: 7 + i / 100 },
  }));
  const cmp = compareCalculationSetups(many);
  assert.equal(cmp.columns.length, 8);
  assert.equal(cmp.hiddenColumns, 2);
  assert.match(renderSetupComparison(many), /Matrix shows 8 of 10 runs/);
});

test("record ids and declared values are escaped in the panel", () => {
  const bad = {
    ...mnf2[0], id: "run<script>alert(1)</script>",
    calculation_setup: { ...mnf2[0].calculation_setup, exx_hybrid_step: "<img src=x>" },
  };
  const html = renderSetupComparison([bad, mnf2[1]]);
  assert.doesNotMatch(html, /<script>alert/);
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;img src=x&gt;/);
});

test("starting points come from declared tokens, then the catalog functional, then KS properties", () => {
  assert.equal(startingPoint({ calculation_setup: { dft_functional: "pbe0" } }), "PBE0");
  assert.equal(startingPoint({ functional: "HSE" }), "HSE06");
  assert.equal(startingPoint({ properties: [{ key: "band_gap", method: "PBE" }, { key: "band_gap", method: "QSGW" }] }), "PBE");
  assert.equal(startingPoint({}), null);
});

test("settings recoverable from published metadata fill in missing declarations", () => {
  const record = catalog.calculations.find(r => r.id === "cuinp2se6-table-gw");
  assert.equal(record.calculation_setup_derived.k_mesh, "8×8×1", "SCF mesh comes from the archived provenance receipt");
  assert.equal(record.calculation_setup.k_mesh, undefined, "derived values stay separate from declarations");
  const peer = { ...record, id: "peer", calculation_setup: { ...record.calculation_setup, k_mesh: "6×6×1" }, calculation_setup_derived: {} };
  const cmp = compareCalculationSetups([record, peer]);
  assert.deepEqual(cmp.mainDiffs.find(row => row.key === "k_mesh").values, ["8×8×1", "6×6×1"]);
  assert.equal(cmp.mainDiffs.find(row => row.key === "k_mesh").derived, true);
  assert.match(renderSetupComparison([record, peer]), /setup-derived-mark/);
});

test("settings archived for only one run are evidence gaps, not physical differences", () => {
  const a = { ...mnf2[0], id: "a", calculation_setup: { ...mnf2[0].calculation_setup, exx_hybrid_step: undefined }, calculation_setup_derived: {} };
  const b = { ...mnf2[0], id: "b", calculation_setup: { dft_functional: "pbe" }, calculation_setup_derived: {} };
  const cmp = compareCalculationSetups([a, b]);
  assert.equal(cmp.evidenceGaps.some(row => row.keys.includes("exx_hybrid_step")), false, "key absent in both runs is not a gap");
  const html = renderSetupComparison([a, b]);
  assert.match(html, /Settings archived for only one run/);
  assert.match(html, /These are gaps in the archived evidence, not physical differences/);
  assert.doesNotMatch(html, /What changed:<\/strong>.*exx_hybrid_step/);
  for (const row of cmp.evidenceGaps) assert.equal(row.values.filter(v => v !== null).length, 1);
});

test("every published same-structure group renders a readable setup matrix", () => {
  const groups = new Map();
  for (const record of catalog.calculations) {
    const fp = structureFingerprint(record);
    if (fp) groups.set(fp, [...(groups.get(fp) || []), record]);
  }
  const multi = [...groups.values()].filter(group => group.length > 1);
  assert.ok(multi.length >= 50);
  let cells = 0, missing = 0;
  for (const group of multi) {
    const cmp = compareCalculationSetups(group);
    assert.equal(cmp.sameStructure, true);
    assert.equal(cmp.columns.length, group.length);
    assert.equal(new Set(cmp.columns.map(c => c.label)).size, group.length, "column labels must stay distinct");
    for (const row of cmp.mainDiffs) {
      assert.ok(row.values.filter(v => v !== null).length >= 2 || row.kind === "result", `${row.label} must be a comparable difference`);
      row.values.forEach(value => { cells++; if (value === null) missing++; });
    }
    const html = renderSetupComparison(group);
    assert.match(html, /class="setup-diff-table"/);
    assert.match(html, /Same structure/);
    assert.doesNotMatch(html, /not declared/);
  }
  assert.ok(missing / cells < 0.06, `archival blanks in the main matrix dropped below 6% (got ${(100 * missing / cells).toFixed(1)}%)`);
});
