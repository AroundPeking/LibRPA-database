import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compareCalculationSetups, renderSetupComparison, startingPoint } from "../database/setup-compare.mjs";
import { renderMaterial } from "../database/details.mjs";
import { structureFingerprint } from "../database/records.mjs";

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
  assert.equal(diffs.result[0], "4.83057 eV", "the catalog's primary result stays distinct from the reported QSGW result");
  assert.ok(cmp.mainDiffs.every(row => row.differs), "the matrix only lists differing settings");
  assert.equal(cmp.held.find(row => row.key === "hartree").values[0], "Not iterated (Hartree fixed)");
  assert.equal(cmp.held.find(row => row.key === "k_mesh").values[0], "6×6×9");
  assert.ok(cmp.otherDiffs.some(row => row.key === "exx_hybrid_step"));
  assert.deepEqual(cmp.otherDiffs.find(row => row.key === "exx_hybrid_step").values, ["100", null, "100"]);
});

test("the panel states the shared structure, the differing settings and the fixed ones", () => {
  const html = renderSetupComparison(mnf2);
  assert.match(html, /class="setup-badge setup-badge-same">Same structure/);
  assert.match(html, /f107980125a2/);
  assert.match(html, /What differs:<\/strong> starting point \(xc\), qsgw iterations, plus 1 other input parameter/);
  assert.match(html, /Identical in all runs/);
  assert.match(html, /hartree iteration Not iterated \(Hartree fixed\)/);
  assert.match(html, /Other differing input parameters \(1\)/);
  assert.match(html, /EXX hybrid step/);
  assert.match(html, /not declared/);
  assert.doesNotMatch(html, /Different structures/);
  for (const label of ["HSE06", "PBE", "PBE0"]) assert.ok(html.includes(`>${label}<`), `missing column ${label}`);
  for (const value of ["7.15718 eV", "7.07072 eV", "7.12099 eV"]) assert.ok(html.includes(value));
});

test("the MnF2 detail page keeps the existing gap comparison alongside the new panel", () => {
  const html = renderMaterial(mnf2[0], catalog.basis_sets, catalog.calculations);
  assert.match(html, /Same-structure calculations/);
  assert.match(html, /class="setup-compare"/);
  assert.match(html, /compare gap values directly/);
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

test("every published same-structure group renders a readable setup matrix", () => {
  const groups = new Map();
  for (const record of catalog.calculations) {
    const fp = structureFingerprint(record);
    if (fp) groups.set(fp, [...(groups.get(fp) || []), record]);
  }
  const multi = [...groups.values()].filter(group => group.length > 1);
  assert.ok(multi.length >= 50);
  for (const group of multi) {
    const cmp = compareCalculationSetups(group);
    assert.equal(cmp.sameStructure, true);
    assert.equal(cmp.columns.length, group.length);
    assert.equal(new Set(cmp.columns.map(c => c.label)).size, group.length, "column labels must stay distinct");
    const html = renderSetupComparison(group);
    assert.match(html, /class="setup-diff-table"/);
    assert.match(html, /Same structure/);
  }
});
