import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  CAMERA_PRESETS,
  brillouinZone,
  parseStructure,
  sceneSvg,
  structureScene,
  zoneScene,
} from "../database/structure.mjs";
import { renderMlGw, renderMlGwBandPlot } from "../database/ml-gw.mjs";

const ROOT = path.resolve(import.meta.dirname, "..");
const DATA_PATH = path.join(ROOT, "database", "ml-gw", "data.json");

function sha256(filePath) {
  return crypto.createHash("sha256").update(fs.readFileSync(filePath)).digest("hex");
}

test("database/ml-gw/data.json schema and SHA-256 integrity", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  assert.equal(data.schema_version, "1.0");
  assert.equal(data.models.length, 1);
  assert.equal(data.cases.length, 8);

  for (const model of data.models) {
    assert.ok(model.id && model.name);
    for (const file of [model.record_file, ...(model.files || [])].filter(Boolean)) {
      const abs = path.join(ROOT, file.path);
      assert.ok(fs.existsSync(abs), `missing model file ${file.path}`);
      assert.equal(fs.statSync(abs).size, file.size_bytes, `size mismatch ${file.path}`);
      assert.equal(sha256(abs), file.sha256, `sha256 mismatch ${file.path}`);
    }
  }

  for (const entry of data.cases) {
    assert.ok(entry.id && entry.model_id);
    assert.ok(Number.isFinite(entry.metrics?.pbe?.ind_gap_ev));
    assert.ok(Number.isFinite(entry.metrics?.ml_gw?.ind_gap_ev));
    for (const file of [entry.record_file, ...(entry.files || [])].filter(Boolean)) {
      const abs = path.join(ROOT, file.path);
      assert.ok(fs.existsSync(abs), `missing case file ${file.path}`);
      assert.equal(fs.statSync(abs).size, file.size_bytes, `size mismatch ${file.path}`);
      assert.equal(sha256(abs), file.sha256, `sha256 mismatch ${file.path}`);
    }
  }
});

test("twisted ABACUS STRU renders with 2x2 tiling and layer-colored shading", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  for (const entry of data.cases) {
    const struFile = entry.files.find(f => f.role === "structure");
    assert.ok(struFile, `missing STRU in ${entry.id}`);
    const text = fs.readFileSync(path.join(ROOT, struFile.path), "utf8");
    const structure = parseStructure(text, "stru");
    assert.equal(structure.sites.length, entry.natoms);

    const scene1 = structureScene(structure, { repeat: [1, 1, 1], layerColors: true });
    const scene2 = structureScene(structure, { repeat: [2, 2, 1], layerColors: true });
    assert.ok(scene1.atoms.length >= entry.natoms);
    assert.equal(scene2.atoms.length, entry.natoms * 4);
    assert.ok(scene1.legend.some(item => item.label.includes("Top")), "missing Top layer legend");
    assert.ok(scene1.legend.some(item => item.label.includes("Bottom")), "missing Bottom layer legend");

    const svgTop = sceneSvg(scene2, CAMERA_PRESETS.top(), "Top view", { atomScale: 0.72 });
    const svgSide = sceneSvg(scene1, CAMERA_PRESETS.side(), "Side view");
    assert.match(svgTop, /<svg /);
    assert.match(svgSide, /<circle /);

    const bz = zoneScene(brillouinZone(structure.cell));
    assert.ok(bz.faces.length > 0);
  }
});

test("renderMlGw and renderMlGwBandPlot produce valid interactive markup", () => {
  const data = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
  const entry = data.cases[0];
  const bandsFile = entry.files.find(f => f.role === "bands_json");
  const bandsData = JSON.parse(fs.readFileSync(path.join(ROOT, bandsFile.path), "utf8"));

  const html = renderMlGw(data, {
    caseId: entry.id,
    bandMode: "both",
    bandWindow: "full",
    bandsCache: new Map([[entry.id, bandsData]]),
  });
  assert.match(html, /id="ml-gw-title"/);
  assert.match(html, /ML-Predicted GW/);
  assert.match(html, /class="material-row mlgw-case-row is-selected"/);
  assert.match(html, /aria-selected="true"/);
  assert.match(html, /mlgw-selected-pill/);
  assert.match(html, /id="mlgw-abinitio-title"/);
  assert.match(html, /Mo_14e-4s2p2d1f-27-abf256\.orb/);
  assert.match(html, /S_6e-2s2p2d1f-25-abf298\.orb/);
  assert.match(html, /Mo\.upf/);
  assert.match(html, /S\.upf/);
  assert.match(html, /data-mlgw-preset="top"/);
  assert.match(html, /data-mlgw-tile/);
  assert.match(html, /<polyline /);

  const gwOnly = renderMlGwBandPlot(entry, bandsData, { bandMode: "ml_gw", bandWindow: "cbm" });
  assert.match(gwOnly, /stroke="#dc2626"/);
  assert.doesNotMatch(gwOnly, /stroke="#0f766e"/);
});

test("SPA wiring in index.html, app.js, and style.css", () => {
  const indexHtml = fs.readFileSync(path.join(ROOT, "database", "index.html"), "utf8");
  const appJs = fs.readFileSync(path.join(ROOT, "database", "app.js"), "utf8");
  const styleCss = fs.readFileSync(path.join(ROOT, "database", "style.css"), "utf8");

  assert.match(indexHtml, /href="#\/ml-gw"\s+data-nav="ml-gw"/);
  assert.match(indexHtml, /id="ml-gw-view"/);
  assert.match(indexHtml, /<code>list_ml_gw_cases<\/code>/);
  assert.match(indexHtml, /<code>get_ml_gw_case<\/code>/);
  assert.match(indexHtml, /<code>get_ml_gw_bands<\/code>/);

  assert.match(appJs, /from "\.\/ml-gw\.mjs(?:\?[^"]+)?"/);
  assert.match(appJs, /renderMlGwView/);
  assert.match(appJs, /installMlGw/);

  assert.match(styleCss, /\.ml-gw-view/);
  assert.match(styleCss, /\.mlgw-case-row\{cursor:pointer\}/);
  assert.match(styleCss, /\.mlgw-case-row\.is-selected/);
  assert.doesNotMatch(styleCss, /font(?:-size)?:\s*(?:[6-9]|10|11)px/);
});
