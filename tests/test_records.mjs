import test from "node:test";
import assert from "node:assert/strict";
import { bandGap, archivedBandGap, paperGap, boundFiles, publicPath, fileUrl, fileMirrorUrl, filesByPath, fileName, downloadName, setRelation, methodNames, methodTag, socTag, spinPolTag, inputStage, recordType, recordTypeLabel, atomCount, primaryResult, performanceSummary, workflowFrontend, frontendLabel, structureFingerprint, sameStructureRecords, crossFrontendRecords } from "../database/records.mjs";
import { renderFiles } from "../database/files.mjs";
import { renderPropertyPanel } from "../database/properties.mjs";
import { renderMaterial, renderBasis } from "../database/details.mjs";
import { gapOverview, renderGapOverview, renderGapChart } from "../database/gaps.mjs";
import { recordFacts, filterFacts, sortFacts, readExplorerParams, writeExplorerParams, renderMaterialRow, visibleColumns, COLUMNS, RECORD_TYPES } from "../database/explorer.mjs";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("stage-resolved controls retain redaction provenance while publishing the archive-completeness gap", () => {
  const path = "data/calculations/2d/MoTe2/mote2-table-gw/results/stage_input_receipt.json";
  const record = { id: "mote2-table-gw", material: "MoTe2", dimension: "2d", summary: {}, source: { stage_input_receipt: path }, files: { inputs: [{ path: "data/calculations/2d/MoTe2/mote2-table-gw/inputs/recovered/stage/librpa.in", sha256: "a".repeat(64), original_sha256: "b".repeat(64), transformation: "private server path redacted; not a rerun bundle" }] }, archive_completeness: { status: "incomplete", issues: ["software missing"] } };
  const html = renderMaterial(record, []);
  assert.match(html, /Stage-resolved calculation inputs/);
  assert.match(html, /View stage-input receipt/);
  assert.match(html, /File transformations are recorded/);
  assert.match(html, /Archive completeness: incomplete/);
  assert.match(html, /software missing/);
  assert.match(html, /missing-evidence\.html/);
  assert.doesNotMatch(html, /Original SHA-256/);
  assert.doesNotMatch(html, new RegExp("b".repeat(64)));
  assert.doesNotMatch(html, /Upload incomplete|CI blocked/);
});

test("all real material and basis pages render English without rewriting archived paper evidence", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const before = JSON.stringify(catalog);
  for (const record of catalog.calculations) {
    assert.doesNotMatch(renderMaterial(record, catalog.basis_sets), /[\u3400-\u9fff]/, record.id);
  }
  assert.equal(JSON.stringify(catalog), before);
});

test("all database headlines retain their values while references omit repeated numeric tables", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const before = JSON.stringify(catalog);
  for (const record of catalog.calculations) {
    const html = renderMaterial(record, catalog.basis_sets);
    const headline = html.slice(html.indexOf('class="result-strip"'), html.indexOf('class="detail-layout"'));
    assert.doesNotMatch(headline, /paper-reported/, record.id);
    if (recordType(record) === "large_system_gw") {
      const result = primaryResult(record);
      assert.ok(result && headline.includes(result.value.toFixed(5)), `${record.id} primary result`);
    } else {
      for (const method of ["DFT", "EXX", "GW"]) {
        const value = bandGap(record, method);
        if (value !== null) assert.ok(headline.includes(value.toFixed(paperGap(record, method)?.precision ?? 3)), `${record.id} ${method}`);
      }
    }
    if (paperGap(record, "DFT") || paperGap(record, "GW")) {
      const reference = html.slice(html.indexOf('<details class="reference-source">'), html.indexOf('</details>', html.indexOf('<details class="reference-source">')));
      assert.match(reference, /^<details class="reference-source"><summary>/, record.id);
      assert.doesNotMatch(reference, /<table|Archived \/ path value|Paper-reported values/, record.id);
      assert.match(reference, /Download source extract/, record.id);
    }
  }
  assert.equal(JSON.stringify(catalog), before);
});

test("properties drive gaps; arbitrary summary values never become GW gaps", () => {
  assert.equal(bandGap({ summary: { value: -4, unit: "Ha", observable: "RPA energy" } }), null);
  assert.equal(bandGap({ summary: { value: 1.3, unit: "eV", observable: "G0W0 gap" } }), 1.3);
  const record = { summary: { gw_gap_ev: 2 }, properties: [{ category: "electronic", key: "band_gap", method: "G0W0", value: 1.1, unit: "eV", status: "reported" }] };
  assert.equal(bandGap(record), 1.1);
  record.properties[0].status = "failed";
  assert.equal(bandGap(record), null);
  record.properties[0].status = "reported";
  record.properties.push({ ...record.properties[0], method: "GW" });
  assert.equal(bandGap(record), null);
});

test("evidence-backed sampled path properties populate gaps without hiding failures or ambiguity", () => {
  const property = { category: "electronic", key: "sampled_path_gap_ev", method: "PBE", value: 1.8, unit: "eV", status: "reported" };
  assert.equal(bandGap({ properties: [property] }, "DFT"), 1.8);
  assert.equal(bandGap({ properties: [{ ...property, method: "EXX", value: 7.1 }] }, "EXX"), 7.1);
  assert.equal(bandGap({ properties: [{ ...property, status: "failed" }] }, "DFT"), null);
  assert.equal(bandGap({ properties: [property, { ...property, key: "band_gap" }] }, "DFT"), null);
  assert.equal(bandGap({ properties: [{ ...property, key: "unrelated_value" }] }, "DFT"), null);
});

test("paper-reported values take priority without rewriting archived gaps or diagnostic scope", () => {
  const evidence = "data/calculations/2d/WS2/ws2/results/paper_reported_values.json";
  const record = { id: "ws2", material: "WS2", dimension: "2d", summary: {},
    files: { results: [{ path: evidence, sha256: "b".repeat(64) }] },
    properties: [{ category: "electronic", key: "sampled_path_gap_ev", method: "PBE", value: 0.60168, unit: "eV", status: "reported" },
                 { category: "electronic", key: "sampled_path_gap_ev", method: "GW", value: 2.674, unit: "eV", status: "reported" }],
    paper_values: { schema_version: 1, evidence, source: { title: "Paper <test>", document_sha256: "a".repeat(64), pdf_page: 12, table: "I" },
      values: { DFT: { value: 1.80171, unit: "eV", precision: 5, column: "Eg(PBE)", scope: "Restricted <scope>; not a certification" }, GW: { value: 2.674, unit: "eV", precision: 3, column: "Eg(G0W0)" } }, notes: "EXX is archive-derived." },
  };
  assert.equal(bandGap(record, "DFT"), 1.80171);
  assert.equal(archivedBandGap(record, "DFT"), 0.60168);
  assert.equal(bandGap(record, "EXX"), null);
  const html = renderMaterial(record, []);
  assert.match(html, /Reference &amp; source evidence/);
  assert.match(html, /1\.80171/);
  const overview = html.slice(html.indexOf('id="record-overview"'), html.indexOf('id="record-structure"'));
  assert.doesNotMatch(overview, /0\.60168|Paper-reported values|Archived \/ path value|<table/);
  assert.doesNotMatch(html, /· paper-reported/);
  assert.equal((html.match(/1\.80171/g) || []).length, 1);
  assert.match(html, /<details class="reference-source"><summary>/);
  assert.match(html, /Paper &lt;test&gt;/);
  assert.match(html, /PDF p\. 12 · Table I/);
  assert.match(html, /Download source extract/);
  assert.match(html, /Source scope/);
  assert.match(html, /Restricted &lt;scope&gt;; not a certification/);
  assert.doesNotMatch(html, /Restricted <scope>/);
  record.summary.observable = "GW raw-band frontier path gap";
  // An uploaded value is displayed, not withheld: the archived spectrum is the
  // record's own number, and the paper value takes precedence only for precision.
  assert.equal(bandGap(record), 2.674);
  assert.equal(archivedBandGap(record), 2.674);
  assert.equal(paperGap(record).value, 2.674);
  // The uploaded record is displayed as the value it records; the page no longer
  // stamps a caution label next to the number.
  assert.doesNotMatch(renderMaterial(record, []), /Path-resolved/);
  assert.match(renderMaterial(record, []), /6\.94183|2\.674/);
  record.paper_values.values.DFT.value = Infinity;
  assert.equal(bandGap(record, "DFT"), 0.60168);
  record.paper_values.values.DFT.value = 1.80171;
  record.files.results = [];
  assert.equal(paperGap(record, "DFT"), null);
  assert.equal(bandGap(record, "DFT"), 0.60168);
});

test("new hBN shows the cited 6.94183 headline without caution labels", () => {
  const record = JSON.parse(readFileSync(new URL("../data/calculations/2d/hBN/hbn-tzdp10-fgext-20261008/record.json", import.meta.url)));
  assert.equal(record.status, undefined);
  assert.match(record.summary?.observable || "", /raw-band/i);
  assert.equal(bandGap(record), 6.94183);
  assert.equal(bandGap(record, "DFT"), 4.68813);
  assert.equal(archivedBandGap(record), 6.94183);
  const html = renderMaterial(record, []);
  const headline = html.slice(html.indexOf('class="result-strip"'), html.indexOf('class="detail-layout"'));
  assert.match(headline, /GW band gap/);
  assert.doesNotMatch(headline, /paper-reported/);
  assert.match(headline, /6\.94183/);
  assert.doesNotMatch(headline, /Path-resolved/);
  assert.doesNotMatch(headline, /Restricted result|not an accepted|6\.68084/);
  // the scope sentence stays, without the frontier-path caution wording
  assert.match(html, /10-au GTH-PBE 3s3p2d physical orbital/);
  assert.doesNotMatch(html, /Path-resolved/);
  assert.doesNotMatch(html, /FAILED|validation incomplete|CI blocked|evidence issues/);
  delete record.paper_values;
  // Without the paper reference the record still carries its own uploaded GW
  // value, and that is what gets displayed.
  assert.equal(bandGap(record), 6.94183);
});

test("all figure metadata attachments remain available under Results files", () => {
  const record = JSON.parse(readFileSync(new URL("../data/calculations/3d/Si/si-paper-all_kpath/record.json", import.meta.url)));
  const html = renderMaterial(record, []);
  const resultsSection = html.slice(html.indexOf('id="record-results-files"'));
  assert.ok(resultsSection.length > 0, "results files section present");
  assert.match(resultsSection, /band_comparison\.json/);
  const logName = record.files.logs[0]?.path.split("/").at(-1);
  assert.ok(logName && resultsSection.includes(logName), "run logs are listed in the same results section");
});

test("formal record pages keep internal QA fields private while listing archive-completeness gaps", () => {
  const record = {
    id: "ui-check", material: "Si", dimension: "3d", summary: { gates: ["SCF evidence pending"] },
    missing: ["Original input unavailable"],
    archive_completeness: { status: "incomplete", issues: ["Missing <INPUT>"] },
    method_diagnostics: [{ method: "EXX", message: "Pathology <raw spectrum>", full_raw_path_gap_ev: -1002817.14856 }],
    software: { abacus: { commit: "a".repeat(40), source_url: "https://github.com/example/abacus" }, librpa: { commit: "b".repeat(40), source_url: "https://github.com/example/librpa" } },
  };
  const html = renderMaterial(record, []);
  const software = html.slice(html.indexOf('id="record-evidence"'));
  assert.match(software, /<h2>Software<\/h2>/);
  assert.match(software, /Source code ↗/);
  assert.doesNotMatch(software, /Executable SHA-256/);
  assert.match(html, /Archive completeness: incomplete/);
  assert.match(html, /Missing &lt;INPUT&gt;/);
  assert.match(html, /missing-evidence\.html/);
  assert.doesNotMatch(html, /Upload incomplete|CI blocked|Original input unavailable|SCF evidence pending|Pathology|evidence issues/);
});

test("archive completeness notice appears only for records with retained issues", () => {
  const record = { id: "unknown", material: "Si", dimension: "3d" };
  const base = renderMaterial(record, []);
  assert.doesNotMatch(base, /Archive completeness/);
  record.archive_completeness = { status: "complete", issues: [] };
  assert.doesNotMatch(renderMaterial(record, []), /Archive completeness/);
  record.archive_completeness = { status: "incomplete", issues: ["software.abacus.identity: full immutable commit or executable SHA-256 is required", "files.logs.delta_st.abacus_program_stdout: the delta-Sternheimer production chain must archive the ABACUS program output (scientific_role abacus_program_stdout); summary tables are not a substitute"] };
  const withAudit = renderMaterial(record, []);
  assert.match(withAudit, /Archive completeness: incomplete/);
  assert.match(withAudit, /full immutable commit or executable SHA-256 is required/);
  assert.match(withAudit, /the delta-Sternheimer production chain must archive the ABACUS program output/);
  assert.doesNotMatch(withAudit, /files\.logs\.delta_st\.abacus_program_stdout:|software\.abacus\.identity:/);
  assert.match(withAudit, /missing-evidence\.html/);
});

test("primary figures occupy the main grid while every figure file stays downloadable under Results files", () => {
  const record = {
    id: "figures", material: "Si", dimension: "3d", files: {
      figures: [
        { path: "data/case/primary.svg", display_priority: "primary" },
        { path: "data/case/original.png", display_priority: "secondary" },
        { path: "data/case/figure.json" },
      ],
    },
  };
  const html = renderMaterial(record, []);
  const mainGrid = html.slice(html.indexOf('<div class="figure-grid">'), html.indexOf('id="record-results-files"'));
  assert.match(mainGrid, /primary\.svg/);
  assert.doesNotMatch(mainGrid, /original\.png/);
  assert.doesNotMatch(html, /original-figures|Additional source figures/);
  const resultsSection = html.slice(html.indexOf('id="record-results-files"'));
  assert.match(resultsSection, /download="primary\.svg"/);
  assert.match(resultsSection, /download="original\.png"/);
  assert.match(resultsSection, /figure\.json/);
  assert.match(html, /href="\.\.\/references\/plotting\.md"/);
  assert.match(html, /reusable band-figure script/);
  assert.match(html, /Each method uses its own occupied path VBM/);
  assert.match(html, /full extent of the selected curves without adding bands/);
  record.files.figures[0].display_priority = "secondary";
  const fallback = renderMaterial(record, []);
  assert.match(fallback, /primary\.svg/);
  assert.match(fallback, /original\.png/);
  assert.doesNotMatch(fallback, /class="original-figures"/);
});

test("figures render without advisory markers", () => {
  const record = { id: "diagnostic-figure", material: "GeTe", dimension: "2d", files: { figures: [
    { path: "data/case/exx.png", scientific_status: "archived_diagnostic" },
  ] } };
  const html = renderMaterial(record, []);
  assert.doesNotMatch(html, /Diagnostic figure/);
  assert.match(html, /download="exx\.png"/);
  assert.doesNotMatch(html, /not an accepted|Upload complete|CI blocked/);
});

test("home typography and controls stay readable at mobile breakpoints", () => {
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  assert.match(css, /(?:^|\n)body\s*\{[^}]*font-size:\s*16px/);
  assert.match(css, /\.catalog-table tbody td\s*\{[^}]*font-size:\s*14px/);
  assert.match(css, /\.software-entry code\s*\{[^}]*font-size:\s*13px/);
  assert.doesNotMatch(css, /font(?:-size)?:\s*(?:[6-9]|10|11)px/);
  assert.match(css, /\.pagination button\s*\{[^}]*height:\s*44px/);
  assert.match(css, /\.dialog-close\s*\{[^}]*width:\s*44px;\s*height:\s*44px/);
  // Periodic-table cells and every button or select keep 44px touch targets.
  assert.match(css, /button\.pt-cell\s*\{[^}]*min-height:\s*44px/);
  assert.match(css, /button,select\s*\{[^}]*min-height:\s*44px/);
  assert.match(index, /<div class="stats" id="stats" aria-label="Database inventory"><\/div>/);
  assert.match(index, /id="filter-toggle"[^>]*aria-expanded="false"/);
  assert.match(app, /Materials, with evidence\./);
  assert.match(app, /path-resolved and sampled-grid observables are not presented as global fundamental gaps/i);
  assert.match(app, /Primary results retain their recorded unit and scope/);
  assert.doesNotMatch(app, /Paper-reported · Table|Original path values and differences are retained/);
});

test("software filter narrows the calculation catalog by workflow frontend", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  assert.match(index, /fieldset class="software-filter"/);
  assert.match(index, /name="software" value="all" checked/);
  assert.match(index, /name="software" value="abacus"/);
  assert.match(index, /name="software" value="fhi_aims"/);
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const facts = catalog.calculations.map(recordFacts);
  for (const frontend of ["abacus", "fhi_aims"]) {
    const kept = filterFacts(facts, { software: frontend });
    assert.ok(kept.length > 0 && kept.every(row => row.frontend === frontend), frontend);
    assert.equal(kept.length, catalog.calculations.filter(record => workflowFrontend(record) === frontend).length, frontend);
  }
  assert.equal(filterFacts(facts, { software: "all" }).length, facts.length);
  assert.equal(readExplorerParams(new URLSearchParams("sw=fhi_aims")).software, "fhi_aims");
  assert.equal(readExplorerParams(new URLSearchParams("sw=vasp")).software, "all");
  assert.equal(writeExplorerParams({ ...readExplorerParams(new URLSearchParams("")), software: "abacus" }).get("sw"), "abacus");
  assert.equal(writeExplorerParams(readExplorerParams(new URLSearchParams(""))).has("sw"), false);
  assert.match(app, /\$\(\"\.software-filter\"\)\.hidden = basis/);
  assert.match(index, /Download catalog \(JSON\)/);
});

test("basis library catalogues ABACUS assets only, without publication labels", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const details = readFileSync(new URL("../database/details.mjs", import.meta.url), "utf8");
  assert.ok(catalog.basis_sets.length > 0);
  for (const set of catalog.basis_sets) {
    assert.ok(set.files.some(file => ["pp", "nao", "for_aux", "abf"].includes(file.role)), `${set.id} payload`);
    assert.ok(!set.files.some(file => file.role === "species_defaults"), `${set.id} species defaults leaked`);
    assert.equal(set.publication, undefined, `${set.id} publication leaked`);
  }
  for (const record of catalog.calculations) assert.equal(record.publication, undefined, `${record.id} publication leaked`);
  assert.doesNotMatch(app, /publication-tag|statusNames|status-filter/);
  assert.doesNotMatch(details, /publication-tag|Published set|Published basis set/);
  assert.doesNotMatch(index, /status-filter|PUBLICATION/);
  // The basis table now leads with what a set contains and what it produced;
  // the id alone is not something a reader chooses a basis by.
  assert.match(app, /\["Element \/ family", "What it contains", "What it produced", "Assets", "Linked", ""\]/);
});

test("aims records show species-default binding notes without basis-library links", () => {
  const details = readFileSync(new URL("../database/details.mjs", import.meta.url), "utf8");
  assert.match(details, /FHI-aims species defaults/);
  assert.match(details, /intermediate_gw/);
  assert.match(details, /own classification/);
  assert.match(details, /archived control\.in/);
});

test("landing entry is a single-screen showcase cover that routes to #/materials", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  const details = readFileSync(new URL("../database/details.mjs", import.meta.url), "utf8");
  const cover = readFileSync(new URL("../database/cover.mjs", import.meta.url), "utf8");
  const emblem = readFileSync(new URL("../database/logo-emblem.png", import.meta.url));
  assert.match(index, /<section id="landing-view" aria-labelledby="landing-title">/);
  assert.match(index, /<section id="home-view" hidden aria-labelledby="page-title">/);
  assert.match(index, /<div class="cover" id="landing-cover">/);
  assert.match(index, /<canvas class="cover-canvas" aria-hidden="true"><\/canvas>/);
  assert.match(index, /<h1 class="sr-only" id="landing-title">LibRPA materials database<\/h1>/);
  assert.match(index, /class="cover-emblem" href="#\/materials" aria-label="Enter the materials database"/);
  assert.match(index, /class="landing-emblem" src="logo-emblem\.png\?v=[a-z0-9-]+" width="540" height="681"/);
  assert.match(index, /href="#\/materials" data-nav="materials">Materials</);
  assert.doesNotMatch(index, /href="#\/" data-nav/);
  assert.match(index, /class="primary-button" href="#\/materials">Enter the database/);
  assert.doesNotMatch(index, /landing-intro|landing-search|landing-stats|landing-coverage|cover-scroll|cover-lede|cover-links|Every number keeps its evidence/);
  assert.equal(emblem.readUInt32BE(16), 540);
  assert.equal(emblem.readUInt32BE(20), 681);
  assert.match(app, /function renderLanding\(\) \{/);
  assert.match(app, /\(path === "#\/" \|\| path === "#" \|\| path === ""\) && !params\.size\) \{ renderLanding\(\); return; \}/);
  assert.match(app, /state\.mode === "gaps" \? "#\/gaps" : "#\/materials"/);
  assert.match(app, /returnHash: "#\/materials"/);
  assert.match(details, /href="#\/materials">Materials</);
  assert.match(css, /\.cover\{[^}]*height:100vh;height:100svh/);
  assert.match(css, /\.cover-canvas\{position:absolute;inset:0/);
  assert.match(css, /body\.cover-mode \.site-footer\{display:none\}/);
  assert.match(css, /\.cover-emblem\{[^}]*background:rgba\(255,255,255,\.9\);[^}]*backdrop-filter:blur\(9px\)/);
  assert.match(css, /\.cover-stage-wrap::before\{[^}]*radial-gradient/);
  assert.match(css, /body\.cover-mode \.site-header\{position:fixed;[^}]*transform:translateY\(-100%\)/);
  assert.match(css, /@keyframes orbit-spin\{[\s\S]*?rotate\(360deg\)/);
  assert.match(css, /@media \(max-width:820px\)\{[\s\S]*?\.landing-emblem\{width:180px\}/);
  assert.doesNotMatch(css, /landing-intro|landing-search|landing-features|landing-methods|landing-cta|cover-lede|cover-links|cover-scroll-hint/);
  assert.match(app, /import \{ installCoverEffects, replayCoverEntrance, startCoverCanvas \} from "\.\/cover\.mjs(?:\?v=[a-z0-9-]+)?"/);
  assert.match(app, /installCoverEffects\(\$\("#landing-cover"\)\)/);
  assert.match(app, /replayCoverEntrance\(\$\("#landing-cover"\)\)/);
  assert.match(app, /startCoverCanvas\(\$\("#landing-cover"\)\)/);
  assert.doesNotMatch(app, /landing-search|cover-scroll|landing-intro/);
  assert.match(cover, /prefers-reduced-motion: reduce/);
  assert.match(cover, /playbackRate/);
  assert.match(cover, /cover-fly-clone/);
  assert.match(cover, /preventDefault/);
  assert.match(cover, /a\[href="#\/materials"\]/);
  assert.match(cover, /export function startCoverCanvas/);
  assert.match(cover, /getContext\("2d"\)/);
  assert.match(cover, /setLineDash/);
  assert.match(cover, /overlap/);
  assert.match(cover, /b\.flash/);
  assert.match(cover, /makeRing\(event\.clientX - box\.left - parX, event\.clientY - box\.top - parY, 14, nowSec, true\)/);
  assert.match(cover, /dataset\.theme === "light"/);
  assert.match(cover, /visibilitychange/);
  assert.match(css, /\.cover-fly-clone\{position:fixed/);
});

test("gap overview route, navigation, and table are wired end to end", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  assert.match(index, /href="#\/gaps" data-nav="gaps">Gap overview</);
  assert.match(app, /path === "#\/gaps" \? "gaps"/);
  assert.match(app, /state\.mode === "gaps" \? "#\/gaps" : "#\/materials"/);
  assert.match(app, /renderGapOverview\(records, state.sort, comparison\)/);
  assert.match(app, /renderGapChart\(records, \{ \.\.\.comparison, width \}\)/);
  assert.match(app, /\["materials", "gaps"\]\.includes\(state\.mode\)/);
  assert.match(app, /back\.textContent = state\.mode === "gaps" \? "Gap overview"/);
  assert.match(app, /state\.mode === "gaps" \? "gaps" : "materials"/);
  assert.match(index, /id="gap-add-material"/);
  assert.match(css, /\.browser-layout:has\(>\.filter-panel\[hidden\]\)\{grid-template-columns:minmax\(0,1fr\)\}/);
  assert.match(css, /\.gw-line\{display:flex/);
  const table = renderGapOverview([
    { id: "si-band", material: "Si", dimension: "3d", properties: [{ category: "electronic", key: "band_gap", method: "PBE", value: 0.6, unit: "eV", status: "reported" }, { category: "electronic", key: "band_gap", method: "GW", value: 1.1, unit: "eV", status: "reported" }] },
    { id: "c-rpa", material: "C", dimension: "3d", record_type: "rpa_energy", properties: [{ key: "rpa_correlation_energy", value: -1, unit: "Ha", status: "reported" }] },
  ]);
  // The reader-facing label is Kohn-Sham, never a functional name; the
  // data-label and header are what a reader sees.
  assert.match(table, /KS gap<\/th>/i);
  assert.doesNotMatch(table, /<th[^>]*>[^<]*PBE/);
  assert.match(table, /GW<\/th>/);
  assert.match(table, /Si/);
  assert.match(table, /si-band\?cite=1/);
  assert.doesNotMatch(table, /c-rpa/);
  assert.equal(gapOverview({ id: "x", dimension: "3d", record_type: "rpa_energy", properties: [] }), null);
  // The default scatter needs a same-record KS and GW value. Points keep
  // their workflow metadata and identify their series by calculated method.
  const chart = renderGapChart([
    { id: "si-band", material: "Si", dimension: "3d", properties: [{ category: "electronic", key: "band_gap", method: "PBE", value: 0.6, unit: "eV", status: "reported" }, { category: "electronic", key: "band_gap", method: "GW", value: 1.1, unit: "eV", status: "reported" }] },
    { id: "si-aims", material: "Si", dimension: "3d", workflow: { frontend: "fhi_aims", task: "gw" }, properties: [{ category: "electronic", key: "band_gap", method: "PBE", value: 0.5, unit: "eV", status: "reported" }, { category: "electronic", key: "band_gap", method: "GW", value: 1.2, unit: "eV", status: "reported" }] },
    { id: "gw-only", material: "X", dimension: "3d", properties: [{ category: "electronic", key: "band_gap", method: "GW", value: 3, unit: "eV", status: "reported" }] },
  ], { width: 600 });
  assert.equal((chart.match(/class="gap-point"/g) || []).length, 2);
  assert.match(chart, /data-frontend="fhi_aims"/);
  assert.match(chart, /class="chart-parity"/);
  assert.match(chart, /KS gap \(eV\)/);
  assert.match(chart, /data-method="gw"/);
  assert.match(chart, /GW gap \(eV\)/);
  assert.match(chart, /width="600"/);
  assert.match(chart, /r="12"/, "hit targets are 24px across");
  assert.doesNotMatch(chart, /gw-only/);
  assert.match(renderGapChart([]), /No points to plot/);
  const restricted = { id: "r", material: "R", dimension: "2d", summary: { observable: "GW raw-band frontier path gap" }, properties: [{ category: "electronic", key: "sampled_path_gap_ev", method: "PBE", value: 1.2, unit: "eV", status: "reported" }, { category: "electronic", key: "sampled_path_gap_ev", method: "GW", value: 6.5, unit: "eV", status: "reported" }] };
  assert.equal(gapOverview(restricted).scope, "path");
  const sampled = { id: "s", material: "S", dimension: "3d", record_type: "large_system_gw", properties: [{ key: "sampled_grid_gap_ev", category: "electronic", method: "PBE", value: 4.2, unit: "eV", status: "validated", definition: "Γ regular grid" }] };
  assert.deepEqual(gapOverview(sampled), { ks: 4.2, exx: null, gw: null, scope: "sampled" });
});

test("dark mode toggle is wired with persisted preference and token overrides", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  assert.match(index, /id="theme-toggle" class="theme-toggle"/);
  assert.match(css, /\.theme-toggle \.icon-moon\{display:none\}/);
  assert.match(css, /html\[data-theme="dark"\] \.theme-toggle \.icon-sun\{display:none\}/);
  assert.match(index, /localStorage\.getItem\("theme"\)/);
  assert.match(app, /localStorage\.setItem\("theme", next\)/);
  assert.match(app, /document\.documentElement\.dataset\.theme === "dark" \? "light" : "dark"/);
  assert.match(css, /html\[data-theme="dark"\]\{/);
  assert.match(css, /html\[data-theme="dark"\]\{[^}]*--bg:#0d131b/);
  assert.match(css, /\.search-box\[hidden\],\.search-examples\[hidden\],\.filter-panel\[hidden\]\{display:none\}/);
  assert.match(detailsModule(), /decoding="async"/);
  assert.match(index, /Data schema/);
  assert.match(index, /href="\.\.\/references\/database\.md"/);
});

function detailsModule() {
  return readFileSync(new URL("../database/details.mjs", import.meta.url), "utf8");
}

test("database branding is front-end neutral and supports ABACUS and FHI-aims workflows", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  assert.match(index, /class="brand"[^>]*aria-label="LibRPA materials database home"/);
  assert.match(index, /ABACUS and FHI-aims workflows/);
  assert.doesNotMatch(index, /ABACUS <b>\+<\/b> LibRPA|Materials database · ABACUS/);
  assert.doesNotMatch(app, / · ABACUS \+ LibRPA/);
});

test("header shows the Plan A render on a white tile with vector icon links", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  const icon = readFileSync(new URL("../database/favicon.svg", import.meta.url), "utf8");
  const mark = readFileSync(new URL("../database/logo-mark.png", import.meta.url));
  assert.doesNotMatch(index, /data:image\/svg\+xml/);
  assert.doesNotMatch(index, /logo\.svg|logo-navbar|logo-mark\.svg/);
  assert.match(index, /rel="icon"[^>]*type="image\/svg\+xml"[^>]*href="favicon\.svg(?:\?v=[a-z0-9-]+)?"/);
  assert.match(index, /rel="alternate icon"[^>]*href="favicon-32x32\.png(?:\?v=[a-z0-9-]+)?"/);
  assert.match(index, /rel="apple-touch-icon"[^>]*href="apple-touch-icon\.png(?:\?v=[a-z0-9-]+)?"/);
  assert.match(index, /class="brand-mark"[^>]*src="logo-mark\.png(?:\?v=[a-z0-9-]+)?"[^>]*alt=""[^>]*aria-hidden="true"/);
  assert.match(index, /<span>LibRPA<small>MATERIALS DATABASE<\/small><\/span>/);
  assert.equal(mark.readUInt32BE(16), 320, "mark PNG width");
  assert.equal(mark.readUInt32BE(20), 286, "mark PNG height");
  assert.doesNotMatch(icon, /<text\b|<image\b|<script\b|href="https?:/);
  assert.match(icon, /viewBox="0 0 64 64"/);
  for (const retired of ["logo.svg", "logo-navbar-light.svg", "logo-mark.svg"]) {
    assert.throws(() => readFileSync(new URL(`../database/${retired}`, import.meta.url)), `${retired} retired`);
  }
  assert.match(css, /\.brand-mark\s*\{[^}]*background:\s*#fff;[^}]*border-radius:\s*12px/);
  assert.match(css, /\.brand:hover \.brand-mark\s*\{[^}]*drop-shadow/);
});

test("recorded software identifiers are displayed without internal missing-version warnings", () => {
  const record = { id: "partial-commit", material: "Si", dimension: "3d", software: { abacus: { commit: "123abcd", source_url: "https://github.com/example/code" }, librpa: { commit: "unknown" } } };
  const html = renderMaterial(record, []);
  const software = html.slice(html.indexOf('id="record-evidence"'));
  assert.match(software, /Calculation software/);
  assert.doesNotMatch(software, /123abcd/);
  assert.doesNotMatch(software, /Full commit not recorded|full source commit|\/commit\/123abcd/);
});

test("figure downloads honor aliases and invalid figure paths never become links", () => {
  const record = { id: "figure-paths", material: "Si", dimension: "3d", files: { figures: [
    { path: "data/case/figure.svg", download_name: "Si_PBE_GW.svg" },
    { path: "data/case/external.svg", tier: "referenced", external_url: "https://huggingface.co/datasets/x/resolve/0123456789abcdef0123456789abcdef01234567/data/case/external.svg", sha256: "a".repeat(64) },
    { path: "../private.svg" },
  ] } };
  const html = renderMaterial(record, []);
  assert.match(html, /download="Si_PBE_GW\.svg"/);
  assert.match(html, /href="https:\/\/huggingface\.co\/datasets\/x\/resolve\/0123456789abcdef0123456789abcdef01234567\/data\/case\/external\.svg" download="external\.svg" data-blob-download="1"/);
  assert.match(html, /Figure link unavailable/);
  assert.doesNotMatch(html, /(?:href|src)="null"/);
  assert.doesNotMatch(html, /(?:href|src)="[^\"]*private\.svg"/);
});

test("zero gap is retained and invalid/non-eV values are not displayed as eV", () => {
  assert.equal(bandGap({ summary: { gw_gap_ev: 0 } }), 0);
  assert.equal(bandGap({ summary: { gw_gap_ev: "unknown" } }), null);
  assert.equal(bandGap({ properties: [{ category: "electronic", key: "band_gap", method: "GW", unit: "Ha", value: 2 }] }), null);
});

test("Delta-Sternheimer G0W0 gaps report as the GW band gap, not as a DFT gap", () => {
  const record = { properties: [
    { category: "electronic", key: "band_gap", method: "PBE", value: 0.734, unit: "eV", status: "reported" },
    { category: "electronic", key: "reference_band_gap", method: "G0W0", value: 1.753, unit: "eV", status: "reported" },
    { category: "electronic", key: "band_gap", method: "Delta-ST G0W0", value: 2.816, unit: "eV", status: "reported" },
  ] };
  assert.equal(bandGap(record, "DFT"), 0.734);
  assert.equal(bandGap(record, "EXX"), null);
  assert.equal(bandGap(record, "GW"), 2.816);
});

test("archive URLs escape reserved characters and reject traversal", () => {
  assert.equal(publicPath("data/a #b?.orb"), "../data/a%20%23b%3F.orb");
  for (const value of ["../private", "/absolute", "https://host/a", "data/../bad", "data/a\\b"]) assert.equal(publicPath(value), null);
});

test("calculation aliases apply only to unambiguous exact asset roles", () => {
  const set = { files: [{ path: "data/abc.upf", role: "pp", sha256: "abc", label: "payload" }] };
  const [file] = boundFiles(set, { asset_aliases: { pp: "Si.upf" } });
  assert.equal(fileName(file), "Si.upf");
  assert.equal(downloadName(file), "Si.upf");
  assert.equal(file.path, "data/abc.upf");
  assert.equal(set.files[0].display_name, undefined);
  assert.equal(boundFiles(set, { asset_aliases: { pp: "../bad.upf" } })[0].display_name, undefined);
  set.files.push({ ...set.files[0], path: "data/other.upf" });
  assert.equal(boundFiles(set, { asset_aliases: { pp: "Si.upf" } })[0].display_name, undefined);
});

test("candidate links are not labelled as exact production bindings", () => {
  assert.equal(setRelation({ basis_candidates: [{ set_id: "candidate" }] }, "candidate"), "Candidate only");
  assert.equal(setRelation({ species: [{ set_id: "exact" }] }, "exact"), "Exact binding");
});

test("file rows expose view/download and label unknown originals without internal hashes", () => {
  const html = renderFiles([{ path: "data/hash.orb", sha256: "abc123", display_name: "Si_NAO_abc.orb", download_name: "Si_NAO_abc.orb", name_source: "descriptive_alias", role: "nao", size_bytes: 100 }]);
  assert.match(html, /data-preview="data\/hash.orb"/);
  assert.match(html, /download="Si_NAO_abc.orb"/);
  assert.match(html, /Descriptive filename/);
  assert.doesNotMatch(html, /abc123/);
  assert.doesNotMatch(html, />payload</);
  assert.match(renderFiles([{ path: "data/<script>bad</script>.orb" }]), /&lt;script&gt;/);
  assert.doesNotMatch(renderFiles([{ path: "data/hash.orb" }]), /data-preview-fallback/);
});

test("referenced-tier file rows link the external archive with a mirror and keep the path as identity", () => {
  const external = "https://huggingface.co/datasets/AroundPeking/LibRPA-database/resolve/main/data/calculations/3d/CdS/cds-jctc-aims-gw/logs/aims.out";
  const mirror = "https://hf-mirror.com/datasets/AroundPeking/LibRPA-database/resolve/main/data/calculations/3d/CdS/cds-jctc-aims-gw/logs/aims.out";
  const html = renderFiles([{ path: "data/calculations/3d/CdS/cds-jctc-aims-gw/logs/aims.out", sha256: "f".repeat(64), size_bytes: 10300000, tier: "referenced", external_url: external, external_url_backup: mirror, label: "aims.out", scientific_role: "aims_run_log" }]);
  assert.match(html, new RegExp(`href="${external.replace(/\?/g, "\\\\?")}"`));
  assert.match(html, new RegExp(`href="${mirror.replace(/\?/g, "\\\\?")}"`));
  assert.match(html, /Mirror/);
  assert.match(html, /External archive/);
  assert.match(html, /class="download-link mirror-link"[^>]*rel="noreferrer"/);
  assert.match(html, /class="download-link"[^>]*rel="noreferrer"/);
  assert.equal((html.match(/download-link/g) || []).length, 2);
  assert.doesNotMatch(html, /\.\.\/data\/calculations/);
  const view = html.match(/data-preview-url="([^"]+)"/);
  assert.equal(view?.[1], external);
  const fallback = html.match(/data-preview-fallback="([^"]+)"/);
  assert.equal(fallback?.[1], mirror);
  assert.match(html, /data-preview="data\/calculations\/3d\/CdS\/cds-jctc-aims-gw\/logs\/aims\.out"/);
});

test("fileUrl prefers https external URLs and falls back to the repository path", () => {
  assert.equal(fileUrl({ path: "data/a.orb", external_url: "https://huggingface.co/datasets/x/resolve/main/data/a.orb" }), "https://huggingface.co/datasets/x/resolve/main/data/a.orb");
  assert.equal(fileUrl({ path: "data/a.orb" }), "../data/a.orb");
  assert.equal(fileUrl({ path: "data/a.orb", external_url: "http://insecure.example/a.orb" }), "../data/a.orb");
  assert.equal(fileMirrorUrl({ external_url_backup: "https://hf-mirror.com/datasets/x/resolve/main/data/a.orb" }), "https://hf-mirror.com/datasets/x/resolve/main/data/a.orb");
  assert.equal(fileMirrorUrl({}), null);
});

test("property evidence resolves referenced-tier entries through the record files index", () => {
  const path = "data/calculations/3d/CdS/cds-jctc-aims-gw/logs/aims.out";
  const external = "https://huggingface.co/datasets/AroundPeking/LibRPA-database/resolve/main/data/calculations/3d/CdS/cds-jctc-aims-gw/logs/aims.out";
  const record = { properties: [{ category: "electronic", key: "gap", label: "Gap", method: "GW", unit: "eV", status: "reported", value: 1, evidence: [path] }], files: { logs: [{ path, tier: "referenced", external_url: external, sha256: "a".repeat(64), size_bytes: 10 }] } };
  const html = renderPropertyPanel(record.properties, "electronic", filesByPath(record));
  assert.match(html, new RegExp(`href="${external.replace(/\?/g, "\\\\?")}"`));
  assert.doesNotMatch(html, /\.\.\/data\/calculations/);
  assert.match(renderPropertyPanel(record.properties, "electronic", filesByPath(record)), /aims\.out/);
});

test("nested input archive names retain stage labels", () => {
  assert.equal(inputStage({ path: "data/case/inputs/calculation__pbe_path__STRU" }), "calculation / pbe_path");
});

test("methods can come from contributed properties without inventing a figure", () => {
  assert.deepEqual(methodNames({ properties: [{ category: "electronic", method: "G0W0", status: "reported" }] }), ["GW"]);
});

test("method chips show the recorded mean-field functional instead of generic DFT", () => {
  const pbe = { category: "electronic", method: "PBE", status: "reported" };
  assert.deepEqual(methodNames({ properties: [pbe, { category: "electronic", method: "G0W0", status: "reported" }] }), ["PBE", "GW"]);
  assert.deepEqual(methodNames({ properties: [{ ...pbe, status: "failed" }, { category: "electronic", method: "G0W0", status: "reported" }] }), ["GW"]);
  const lda = { category: "electronic", method: "LDA", status: "reported" };
  assert.deepEqual(methodNames({ properties: [lda, { category: "electronic", method: "G0W0", status: "reported" }] }), ["LDA", "GW"]);
  assert.deepEqual(methodNames({ properties: [pbe, lda, { category: "electronic", method: "G0W0", status: "reported" }] }), ["DFT", "GW"], "two functionals keep the generic label");
  assert.deepEqual(methodNames({ functional: "PBE", properties: [] }), ["PBE"], "a declared functional lights the chip without any property");
  assert.deepEqual(methodNames({ functional: "HSE", properties: [{ category: "electronic", method: "G0W0", status: "reported" }] }), ["HSE", "GW"]);
  assert.deepEqual(methodNames({ functional: "PBE", properties: [{ category: "electronic", method: "LDA", status: "reported" }] }), ["PBE"], "the archived declaration wins over a disagreeing property label");
  // Any functional that is not a many-body method is mean-field: the intake
  // gate canonicalises the declaration first, so a new functional must not be
  // dropped just because its name is not on a list we wrote today.
  assert.deepEqual(methodNames({ functional: "PBE0", properties: [{ category: "electronic", method: "G0W0", status: "reported" }] }), ["PBE0", "GW"], "an unseen hybrid functional still gets a chip");
  assert.deepEqual(methodNames({ functional: "HSE06", properties: [] }), ["HSE06"]);
  assert.deepEqual(methodNames({ properties: [{ category: "electronic", method: "EXX", status: "reported" }] }), ["EXX"], "the EXX branch must match the EXX pattern, not a literal");
  assert.equal(methodTag("PBE"), '<span class="method-tag method-dft">PBE</span>');
  assert.equal(methodTag("LDA"), '<span class="method-tag method-dft">LDA</span>');
  assert.equal(methodTag("EXX"), '<span class="method-tag method-exx">EXX</span>');
  assert.equal(methodTag("GW"), '<span class="method-tag method-gw">GW</span>');
});

test("large-system GW renders sampled-grid results and performance without inventing bands", () => {
  const result = "data/calculations/3d/C/c512/results/LibRPA.out";
  const log = "data/calculations/3d/C/c512/logs/slurm.out";
  const record = {
    id: "c512", material: "C", formula: "C512", dimension: "3d", record_type: "large_system_gw",
    workflow: { task: "g0w0_band", sampling: "regular_grid", sampling_label: "Γ point on the regular grid", band_path_available: false, k_point_count: 1 },
    computational_scale: { atom_count: 512, ao_count: 6656, state_count: 6656, occupied_states: 1024, unoccupied_states: 5632 },
    performance: { wall_time_seconds: 67366, nodes: 4, mpi_ranks: 4, omp_threads_per_rank: 96, evidence: [log] },
    auxiliary_basis: { mode: "pca_generated", threshold: 1e-4, evidence: ["data/calculations/3d/C/c512/inputs/INPUT"] },
    properties: [
      { key: "sampled_grid_gap_ev", category: "electronic", label: "Sampled Γ PBE gap", method: "PBE", value: 4.28347, unit: "eV", status: "validated", evidence: [result], definition: "Γ-point gap on the regular grid; not a global fundamental gap" },
      { key: "sampled_grid_gap_ev", category: "electronic", label: "Sampled Γ G0W0 gap", method: "G0W0", value: 6.09949, unit: "eV", status: "validated", evidence: [result], definition: "Γ-point gap on the regular grid; not a global fundamental gap" },
    ],
    files: { inputs: [{ path: "data/calculations/3d/C/c512/inputs/INPUT" }], results: [{ path: result, scientific_role: "qp_energy_table" }], logs: [{ path: log }], figures: [] },
    software: { abacus: { commit: null, identity_note: "Executable SHA-256 recorded" }, librpa: { commit: null, identity_note: "Executable SHA-256 recorded" } },
  };
  assert.equal(recordType(record), "large_system_gw");
  assert.equal(atomCount(record), 512);
  assert.deepEqual(primaryResult(record), { label: "Sampled Γ G0W0 gap", value: 6.09949, unit: "eV", scope: record.properties[1].definition });
  assert.deepEqual(performanceSummary(record).map(item => item.value), ["18:42:46", "4", "4", "96"]);
  const html = renderMaterial(record, []);
  assert.match(html, /Results &amp; evidence/);
  assert.match(html, /Computational scale &amp; performance/);
  assert.match(html, /512 atoms/);
  assert.match(html, /6656 QP states/);
  assert.match(html, /6\.09949/);
  assert.match(html, /18:42:46/);
  assert.match(html, /PCA with threshold 0\.0001/);
  assert.doesNotMatch(html, /Electronic bands|0 figures|plotting reference/);

  record.workflow.qp_state_window = { first: 244, last: 2048 };
  record.files.figures = [{ path: "data/calculations/3d/C/c512/figures/memory.png", scientific_role: "performance_memory_trace" }];
  const benchmark = renderMaterial(record, []);
  assert.match(benchmark, /Archived QP state range<\/strong> 244–2048/);
  assert.match(benchmark, /Memory sampling<\/h3><div class="figure-grid">.*<img[^>]+memory\.png/);
  assert.doesNotMatch(benchmark, /Electronic bands|plotting reference/);

  const receipt = "data/calculations/3d/C/c512/results/dgemm-reference.md";
  record.files.results.push({ path: receipt });
  record.performance.fp64_comparison = {
    unit: "TFLOP/s/DCU", nominal_peak: 6.9632,
    dgemm_reference: { label: "hipBLAS DGEMM", value: 4.897 },
    stages: [{ label: "Wc", rate_key: "wc_estimated_fp64_rate" }], evidence: receipt,
  };
  record.properties.push({ category: "performance", key: "wc_estimated_fp64_rate", value: 0.428597229, unit: "TFLOP/s/DCU", status: "reported" });
  const fp64 = renderMaterial(record, []);
  assert.match(fp64, /FP64 throughput comparison/);
  assert.match(fp64, /Each assigned DCU counts as one GPU\./);
  for (const label of ["LibRPA estimate", "Nominal FP64 peak", "Measured DGEMM"]) {
    assert.ok(fp64.includes(`<th scope="col">${label}<br><span class="table-unit">(TFLOP/s/GPU)</span></th>`));
  }
  const cpuRecord = structuredClone(record);
  cpuRecord.performance.fp64_comparison.unit = "GFLOP/s/core";
  cpuRecord.properties.find(property => property.key === "wc_estimated_fp64_rate").unit = "GFLOP/s/core";
  assert.ok(renderMaterial(cpuRecord, []).includes('<th scope="col">LibRPA estimate<br><span class="table-unit">(GFLOP/s/core)</span></th>'));
  assert.doesNotMatch(fp64, /Modeled work \(TFLOP\)|Total of listed stages/);
  assert.match(fp64, /<th scope="row">Wc<\/th><td>0\.429<\/td><td>6\.963<\/td><td>4\.897<\/td><td>6\.16%<\/td><td>8\.75%<\/td>/);
  assert.match(fp64, /href="\.\.\/data\/calculations\/3d\/C\/c512\/results\/dgemm-reference\.md">Benchmark method and evidence/);
  delete record.performance.fp64_comparison.dgemm_reference;
  assert.match(renderMaterial(record, []), /<td>6\.963<\/td><td>—<\/td><td>6\.16%<\/td><td>—<\/td>/);

  const stages = record.performance.fp64_comparison.stages;
  stages[0].work_key = "wc_modeled_fp64_work";
  stages.push({ label: "EXX", rate_key: "exx_estimated_fp64_rate", work_key: "exx_modeled_fp64_work" });
  record.properties.push(
    { category: "performance", key: "wc_modeled_fp64_work", value: 4183.842712365738, unit: "TFLOP", status: "reported" },
    { category: "performance", key: "exx_modeled_fp64_work", value: 340.086173466624, unit: "TFLOP", status: "reported" },
  );
  const withWork = renderMaterial(record, []);
  assert.match(withWork, /Modeled work \(TFLOP\)/);
  assert.match(withWork, /<th scope="row">Wc<\/th><td>4,183\.84<\/td><td>0\.429<\/td>/);
  assert.match(withWork, /<th scope="row">EXX<\/th><td>340\.09<\/td><td>—<\/td>/);
  assert.match(withWork, /<tfoot><tr><th scope="row">Total of listed stages<\/th><td><strong>4,523\.93<\/strong>/);

  record.properties.at(-1).status = "failed";
  assert.doesNotMatch(renderMaterial(record, []), /Total of listed stages/);
  record.properties.at(-1).status = "reported";
  record.properties.at(-1).unit = "TFLOP/s/DCU";
  assert.doesNotMatch(renderMaterial(record, []), /Total of listed stages/);
});

test("reader conversion is clearly separated from RPA and GW results", () => {
  const receipt = "data/calculations/3d/C/c2048/results/reader_v1_conversion_receipt.json";
  const record = {
    id: "c2048", material: "C", formula: "C2048", dimension: "3d", record_type: "reader_conversion",
    workflow: { task: "reader_v1_conversion", scientific_result_available: false },
    computational_scale: { atom_count: 2048, matrix_rows: 26624, matrix_columns: 26624 },
    conversion: { elapsed_seconds: 1169, converter_sha256: "a".repeat(64), reader_header: [-12345679, 28, 1, 1, 26624, 26624], evidence: [receipt] },
    scientific_scope: { statement: "Reader-v1 eigenvector conversion only; no completed RPA or GW result is claimed." },
    summary: { observable: "Reader-v1 eigenvector conversion", value: 26624, unit: "matrix dimension" },
    properties: [], files: { inputs: [], results: [{ path: receipt, label: "Reader-v1 conversion receipt" }], logs: [], figures: [] },
  };
  assert.equal(recordType(record), "reader_conversion");
  assert.deepEqual(primaryResult(record), { label: "Reader-v1 matrix dimension", value: 26624, unit: "states", scope: "Conversion evidence only; no RPA/GW observable" });
  const html = renderMaterial(record, []);
  assert.match(html, /Reader-v1 conversion only/);
  assert.match(html, /2048/);
  assert.match(html, /26624 × 26624/);
  assert.match(html, /RPA result[\s\S]*Not claimed/);
  assert.match(html, /GW result[\s\S]*Not claimed/);
  assert.doesNotMatch(html, /Electronic bands|Sampled Γ G0W0 gap|fundamental gap/);
});

test("C2048 shows verified sampled Gamma gaps from the complete QP output", () => {
  const record = JSON.parse(readFileSync(new URL("../data/calculations/3d/C/c2048-reader-v1-20260607/record.json", import.meta.url)));
  assert.equal(recordType(record), "reader_conversion");
  assert.deepEqual(methodNames(record), ["PBE", "GW"]);
  const result = primaryResult(record);
  assert.equal(result.label, "Sampled Γ G0W0 gap");
  assert.equal(result.value, 5.74313);
  assert.equal(result.unit, "eV");
  const html = renderMaterial(record, []);
  assert.match(html, /4\.28728/);
  assert.match(html, /5\.74313/);
  assert.match(html, /Γ gaps verified/);
  assert.match(html, /frontier states.*present|frontier states.*verified/i);
  assert.match(html, /nonfinite|NaN|not.*satisfied/i);
  assert.match(html, /0\.585339 Ha[\s\S]*Fermi energy, not a gap/);
  assert.match(html, /20959369/);
  assert.match(html, /13:17:56/);
  assert.doesNotMatch(html, /Unavailable|fundamental gap|315\.02863/);
});

test("reader conversion handles independent KS and GW availability without stale values", () => {
  const original = JSON.parse(readFileSync(new URL("../data/calculations/3d/C/c2048-reader-v1-20260607/record.json", import.meta.url)));
  const ksOnly = structuredClone(original);
  ksOnly.associated_gw_run.gap.g0w0_available = false;
  delete ksOnly.associated_gw_run.gap.g0w0_value;
  const gwMetricValues = html => [...html.matchAll(/Sampled Γ G0W0 gap<\/span><strong[^>]*>([\s\S]*?)<\/strong>/g)].map(match => match[1]);
  const ksHtml = renderMaterial(ksOnly, []);
  assert.match(ksHtml, /4\.28728/);
  assert.match(ksHtml, /Sampled Γ G0W0 gap[\s\S]*?Unavailable/);
  assert.match(ksHtml, /Γ gap partially available/);
  assert.ok(gwMetricValues(ksHtml).length >= 2);
  assert.ok(gwMetricValues(ksHtml).every(value => !value.includes("5.74313")));
  assert.deepEqual(gapOverview(ksOnly), { ks: 4.28728, exx: null, gw: null, scope: "sampled" });

  const staleGw = structuredClone(original);
  staleGw.associated_gw_run.gap.g0w0_available = false;
  const staleHtml = renderMaterial(staleGw, []);
  assert.ok(gwMetricValues(staleHtml).every(value => !value.includes("5.74313")));
  assert.equal(gapOverview(staleGw).gw, null);

  const gwOnly = structuredClone(original);
  gwOnly.associated_gw_run.gap.ks_available = false;
  delete gwOnly.associated_gw_run.gap.ks_value;
  const gwHtml = renderMaterial(gwOnly, []);
  assert.match(gwHtml, /Sampled Γ PBE gap[\s\S]*?Unavailable/);
  assert.match(gwHtml, /5\.74313/);
  assert.deepEqual(gapOverview(gwOnly), { ks: null, exx: null, gw: 5.74313, scope: "sampled" });
});

test("mobile calculation catalog uses semantic cards instead of an 850px table", () => {
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  // Below 820px rows become cards; every cell names itself through data-label.
  assert.match(css, /@media \(max-width:820px\)\{[\s\S]*?\.catalog-table,\.gap-table\{display:block;min-width:0!important/);
  assert.match(css, /td\[data-label\]::before[^{]*\{content:attr\(data-label\)/);
  const facts = recordFacts(catalog.calculations.find(record => record.id === "si-paper-all_kpath"));
  const row = renderMaterialRow(facts, visibleColumns(COLUMNS.map(column => column.key)));
  const cells = row.match(/<td(?! class="open-cell")[^>]*>/g);
  assert.equal(cells.length, COLUMNS.length - 1);
  assert.ok(cells.every(cell => /data-label="[^"]+"/.test(cell)), "every data cell carries its label");
  assert.match(row, /<td data-label="Workflow"><span class="record-type-tag">ABACUS \+ LibRPA<\/span><\/td>/);
  assert.match(row, /class="primary-result" data-label="Primary result"><strong>1\.060 <small>eV<\/small><\/strong>/);
  // "GW gap" sorting reads the Gap-overview value, never a mixed-unit headline.
  assert.match(app, /\["gw:desc", "GW gap ↓"\]/);
  assert.doesNotMatch(app, /primaryResult\(b\)\?\.value|Primary result ↓/);
  const sorted = sortFacts(catalog.calculations.map(recordFacts), "gw", "desc");
  const values = sorted.map(item => item.gw);
  const firstMissing = values.indexOf(null);
  assert.ok(firstMissing > 0 && values.slice(firstMissing).every(value => value === null), "records without a GW gap sort last");
  assert.ok(values.slice(0, firstMissing).every((value, index, list) => index === 0 || list[index - 1] >= value));
  assert.equal(values[0], gapOverview(catalog.calculations.find(record => record.id === sorted[0].id)).gw);
  assert.match(app, /large-system GW results, and reader-format provenance/);
});

test("responsive reading refinements cover every catalog and dark method chips", () => {
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  assert.match(css, /:root\{[^}]*--text-faint:#5f6b7d/);
  const table = renderGapOverview([{ id: "si-band", material: "Si", dimension: "3d", properties: [{ category: "electronic", key: "band_gap", method: "GW", value: 1.1, unit: "eV", status: "reported" }] }]);
  for (const label of ["Software", "Scale", "DFT / KS gap", "GW"]) assert.ok(table.includes(`data-label="${label}"`), label);
  assert.match(app, /data-label="What it contains"/);
  assert.match(app, /data-label="What it produced"/);
  assert.match(css, /@media \(max-width:820px\)\{[\s\S]*?\.section-nav\{position:static;display:flex;[^}]*overflow-x:auto/);
  assert.match(css, /\.header-inner\{display:grid;grid-template-columns:minmax\(0,1fr\) auto/);
  assert.match(css, /html\[data-theme="dark"\] \.method-rpa\{background:#1e331b;color:#b5dfa0\}/);
  assert.match(css, /html\[data-theme="dark"\] \.method-delta-st\{background:#163340;color:#91d5e9\}/);
});

test("performance summary includes cluster and accelerator fields when present", () => {
  const record = { performance: { wall_time_seconds: 9298, nodes: 100, mpi_ranks: 100, omp_threads_per_rank: 30, cluster_label: "df_dcu", accelerators: 100, accelerator_label: "DCU" } };
  const summary = performanceSummary(record);
  const labels = summary.map(item => item.label);
  assert.ok(labels.includes("Cluster"));
  assert.ok(labels.includes("Accelerators"));
  assert.ok(labels.includes("Accelerator type"));
  const cluster = summary.find(item => item.label === "Cluster");
  assert.equal(cluster.value, "df_dcu");
  const accel = summary.find(item => item.label === "Accelerators");
  assert.equal(accel.value, "100");
  const accelType = summary.find(item => item.label === "Accelerator type");
  assert.equal(accelType.value, "DCU");
  const wall = summary.find(item => item.label === "Wall time");
  assert.match(wall.value, /2:34:58/);
});

test("performance summary omits empty cluster and accelerator fields", () => {
  const record = { performance: { wall_time_seconds: 67366, nodes: 4, mpi_ranks: 4, omp_threads_per_rank: 96 } };
  const summary = performanceSummary(record);
  const labels = summary.map(item => item.label);
  assert.ok(!labels.includes("Cluster"));
  assert.ok(!labels.includes("Accelerators"));
  assert.ok(!labels.includes("Accelerator type"));
});

test("workflow frontend defaults to abacus and resolves fhi_aims", () => {
  assert.equal(workflowFrontend({ workflow: { frontend: "fhi_aims" } }), "fhi_aims");
  assert.equal(workflowFrontend({ workflow: { frontend: "abacus" } }), "abacus");
  assert.equal(workflowFrontend({ workflow: {} }), "abacus");
  assert.equal(workflowFrontend({}), "abacus");
  assert.equal(frontendLabel({ workflow: { frontend: "fhi_aims" } }), "FHI-aims");
  assert.equal(frontendLabel({ workflow: { frontend: "abacus" } }), "ABACUS");
  assert.equal(frontendLabel({}), "ABACUS");
});

test("structure fingerprint extracts validated same-record identity hash", () => {
  const sha = "a".repeat(64);
  assert.equal(structureFingerprint({ structure_identity: { algorithm: "cell-sites-v1", sha256: sha } }), sha);
  assert.equal(structureFingerprint({ structure_identity: { algorithm: "other", sha256: sha } }), null);
  assert.equal(structureFingerprint({ structure_identity: { algorithm: "cell-sites-v1", sha256: "short" } }), null);
  assert.equal(structureFingerprint({}), null);
});

test("same-structure records are found by fingerprint and exclude self", () => {
  const sha = "f".repeat(64);
  const record = { id: "r1", structure_identity: { algorithm: "cell-sites-v1", sha256: sha } };
  const peer = { id: "r2", structure_identity: { algorithm: "cell-sites-v1", sha256: sha } };
  const other = { id: "r3", structure_identity: { algorithm: "cell-sites-v1", sha256: "e".repeat(64) } };
  const noIdentity = { id: "r4" };
  const peers = sameStructureRecords(record, [record, peer, other, noIdentity]);
  assert.equal(peers.length, 1);
  assert.equal(peers[0].id, "r2");
  assert.equal(sameStructureRecords(noIdentity, [record, peer]).length, 0);
});

test("cross-frontend records pair same material across frontends, excluding fingerprint-linked peers", () => {
  const sharedSha = "a".repeat(64);
  const record = { id: "si-paper", material: "Si", workflow: { frontend: "abacus" }, structure_identity: { algorithm: "cell-sites-v1", sha256: sharedSha } };
  const linkedPeer = { id: "si-jctc-exact", material: "Si", workflow: { frontend: "fhi_aims" }, structure_identity: { algorithm: "cell-sites-v1", sha256: sharedSha } };
  const relaxedPeer = { id: "si-jctc", material: "Si", workflow: { frontend: "fhi_aims" }, structure_identity: { algorithm: "cell-sites-v1", sha256: "b".repeat(64) } };
  const sameFrontend = { id: "si-paper-2", material: "Si", workflow: { frontend: "abacus" } };
  const otherMaterial = { id: "gaas-jctc", material: "GaAs", workflow: { frontend: "fhi_aims" } };
  const peers = crossFrontendRecords(record, [record, linkedPeer, relaxedPeer, sameFrontend, otherMaterial]);
  assert.equal(peers.length, 1);
  assert.equal(peers[0].id, "si-jctc");
  const reverse = crossFrontendRecords(relaxedPeer, [record, linkedPeer, relaxedPeer, sameFrontend, otherMaterial]);
  assert.deepEqual(reverse.map(peer => peer.id), ["si-paper", "si-paper-2"]);
});

test("detail page shows cross-frontend same-material comparison with a structure caveat", () => {
  const record = {
    id: "si-paper-all-kpath", material: "Si", formula: "Si", dimension: "3d",
    record_type: "band",
    workflow: { frontend: "abacus", task: "gw" },
    structure_identity: { algorithm: "cell-sites-v1", sha256: "a".repeat(64) },
    properties: [{ key: "band_gap", category: "electronic", method: "GW", unit: "eV", status: "reported", value: 1.2 }],
    files: {},
  };
  const peer = {
    id: "si-jctc-aims-gw", material: "Si", formula: "Si", dimension: "3d",
    record_type: "band",
    workflow: { frontend: "fhi_aims", task: "gw" },
    structure_identity: { algorithm: "cell-sites-v1", sha256: "b".repeat(64) },
    properties: [{ key: "band_gap", category: "electronic", method: "GW", unit: "eV", status: "reported", value: 1.24 }],
    files: {},
  };
  const html = renderMaterial(record, [], [record, peer]);
  assert.match(html, /Same material across frontends/);
  assert.match(html, /the FHI-aims frontend/);
  assert.match(html, /cross-frontend reference points/);
  assert.match(html, /si-jctc-aims-gw · Band structure/);
  assert.doesNotMatch(html, /Same-structure calculations/);
  const aimsHtml = renderMaterial(peer, [], [record, peer]);
  assert.match(aimsHtml, /the ABACUS frontend/);
  assert.match(aimsHtml, /si-paper-all-kpath/);
});

test("detail page shows frontend tag and same-structure comparison when peers exist", () => {
  const sha = "d".repeat(64);
  const record = {
    id: "abacus-c2048", material: "C", formula: "C2048", dimension: "3d",
    workflow: { frontend: "abacus" },
    structure_identity: { algorithm: "cell-sites-v1", sha256: sha },
    properties: [], files: {},
  };
  const peer = {
    id: "aims-c2048", material: "C", formula: "C2048", dimension: "3d",
    record_type: "rpa_energy",
    workflow: { frontend: "fhi_aims", task: "rpa" },
    structure_identity: { algorithm: "cell-sites-v1", sha256: sha },
    properties: [{ key: "rpa_correlation_energy", value: -418.49, unit: "Ha", status: "reported" }],
    files: {},
  };
  const html = renderMaterial(record, [], [record, peer]);
  assert.match(html, /ABACUS \+ LibRPA/);
  assert.match(html, /Same-structure calculations/);
  assert.match(html, /aims-c2048/);
  assert.match(html, /FHI-aims \+ LibRPA/);
  assert.match(html, /-418\.49000/);
  assert.doesNotMatch(html, /Same material across frontends/);
});

test("rpa energy detail page renders results, scale, and performance instead of band sections", () => {
  const record = {
    id: "c-rpa", material: "C", formula: "C2048", dimension: "3d",
    record_type: "rpa_energy",
    workflow: { frontend: "abacus", task: "rpa" },
    computational_scale: { atom_count: 2048, ao_count: 26624 },
    performance: { cluster_label: "df_dcu", wall_time_seconds: 9298, nodes: 100, mpi_ranks: 100, omp_threads_per_rank: 30, accelerators: 100, accelerator_label: "DCU x1/node (100 total)" },
    auxiliary_basis: { mode: "pca_generated", threshold: 0.0001 },
    structure_identity: { algorithm: "cell-sites-v1", sha256: "d".repeat(64) },
    properties: [{ key: "rpa_correlation_energy", category: "energetic", label: "RPA correlation energy", method: "RPA", unit: "Ha", status: "reported", value: -418.489041942, evidence: ["data/calculations/3d/C/c-rpa/results/LibRPA.out"] }],
    files: { results: [{ path: "data/calculations/3d/C/c-rpa/results/LibRPA.out" }] },
  };
  const html = renderMaterial(record, [], [record]);
  assert.match(html, /RPA energy calculation/);
  assert.match(html, /Results &amp; evidence/);
  assert.match(html, /Computational scale &amp; performance/);
  assert.match(html, /2048 atoms/);
  assert.match(html, /2:34:58/);
  assert.match(html, /DCU x1\/node \(100 total\)/);
  assert.match(html, /-418\.489041942/);
  assert.match(html, /RPA energy/);
  assert.match(html, /PCA with threshold 0\.0001/);
  assert.doesNotMatch(html, /Electronic bands|plotting reference/);
});

test("delta-sternheimer records headline the assembled binding energy with atom references", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const si = catalog.calculations.find(record => record.id === "si-delta-st-rpa-20260824");
  const siHtml = renderMaterial(si, catalog.basis_sets, catalog.calculations);
  assert.match(siHtml, /ABACUS Delta-Sternheimer \+ LibRPA/);
  assert.match(siHtml, /Observable<\/span><strong>RPA cohesive energy/);
  assert.match(siHtml, /4\.434928194566 <small>eV\/atom<\/small>/);
  assert.match(siHtml, /Delta-ST RPA energy/);
  assert.match(siHtml, /E_coh/);
  assert.match(siHtml, /method-tag method-delta-st">Delta-ST/);
  assert.doesNotMatch(siHtml, /whole supercell/, "the generic supercell notice is replaced by the Delta-ST campaign notice");
  assert.ok(siHtml.includes('aria-labelledby="property-tab-energetic"'), "energetic-only records open the Properties section on the Energetics tab");
  const h2 = catalog.calculations.find(record => record.id === "h2-delta-st-rpa-20260906");
  const h2Html = renderMaterial(h2, catalog.basis_sets, catalog.calculations);
  assert.match(h2Html, /Observable<\/span><strong>RPA dissociation energy/);
  assert.match(h2Html, /107\.89952437928254 <small>kcal\/mol<\/small>/);
  assert.match(h2Html, /evaluated from the archived Delta-Sternheimer response matrices/);
  assert.match(h2Html, /ABACUS Delta-Sternheimer(?![^<]*\+ LibRPA)/, "script-evaluated molecule records do not claim a LibRPA run");
});

test("detail page shows ABACUS tag by default and no comparison when alone", () => {
  const record = { id: "solo", material: "Si", dimension: "3d", workflow: {}, properties: [], files: {} };
  const html = renderMaterial(record, [], [record]);
  assert.match(html, /ABACUS \+ LibRPA/);
  assert.doesNotMatch(html, /Same-structure calculations/);
});

test("detail page software section uses dynamic frontend name", () => {
  const record = {
    id: "aims-test", material: "Si", dimension: "3d",
    workflow: { frontend: "fhi_aims" },
    software: { fhi_aims: { commit: "a".repeat(40) }, librpa: { commit: "b".repeat(40) } },
    properties: [], files: {},
  };
  const html = renderMaterial(record, [], []);
  assert.match(html, /<h3>FHI-aims<\/h3>/);
  assert.match(html, /<h3>LibRPA<\/h3>/);
  assert.doesNotMatch(html, /<h3>ABACUS<\/h3>/);
});

test("SOC label renders only for records whose catalog entry enables spin-orbit coupling", () => {
  assert.equal(socTag({ spin_orbit: true }), '<span class="method-tag method-soc">SOC</span>');
  assert.equal(socTag({ spin_orbit: false }), "");
  assert.equal(socTag({}), "");
  assert.equal(socTag(null), "");
  const socRecord = { id: "soc", material: "GaAs", dimension: "3d", workflow: {}, properties: [], files: {}, spin_orbit: true };
  assert.match(renderMaterial(socRecord, []), /method-soc">SOC/);
  const plainRecord = { id: "plain", material: "GaAs", dimension: "3d", workflow: {}, properties: [], files: {}, spin_orbit: false };
  assert.doesNotMatch(renderMaterial(plainRecord, []), /method-soc/);
});

test("SPIN label renders only for records whose catalog entry enables collinear two-channel spin", () => {
  assert.equal(spinPolTag({ spin_polarized: true }), '<span class="method-tag method-spin">SPIN</span>');
  assert.equal(spinPolTag({ spin_polarized: false }), "");
  assert.equal(spinPolTag({}), "");
  assert.equal(spinPolTag(null), "");
  const spinRecord = { id: "afm", material: "NiO", dimension: "3d", workflow: {}, properties: [], files: {}, spin_polarized: true };
  assert.match(renderMaterial(spinRecord, []), /method-spin">SPIN/);
  assert.doesNotMatch(renderMaterial(spinRecord, []), /method-soc/);
  const plainRecord = { id: "plain", material: "NiO", dimension: "3d", workflow: {}, properties: [], files: {}, spin_polarized: false };
  assert.doesNotMatch(renderMaterial(plainRecord, []), /method-spin/);
});

test("catalog spin-setting flags mark exactly the records with explicit input switches", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const socIds = catalog.calculations.filter(record => record.spin_orbit === true).map(record => record.id);
  assert.deepEqual(socIds, ["cuinp2se6-soc-gw-20261213", "gate-soc-gw-20261204", "gete-soc-gw-20261204", "in2se3-soc-gw-20261204", "in2se3-soc-gw-dipcor-20261212", "inse-soc-gw-20261204", "mos2-soc-gw-20261201", "mose2-soc-gw-20261208", "phosphorene-soc-gw-20261204", "phosphorene-soc-gw-20261212", "snse-soc-gw-20261204", "tis3-soc-gw-20261204", "ws2-soc-gw-20261208", "wse2-soc-gw-20261208", "gaas-abacus-gw-soc-32freq"]);
  const spinIds = catalog.calculations.filter(record => record.spin_polarized === true).map(record => record.id);
  assert.deepEqual(spinIds, [
    "c-delta-st-rpa-20260824", "h2-delta-st-rpa-20260906", "li2-delta-st-rpa-20260913",
    "lih-molecule-delta-st-rpa-20260913", "lih-solid-delta-st-rpa-20260831", "mgo-delta-st-rpa-20260829",
    "mnf2-qsgw-hse06-k669-20261227", "mnf2-qsgw-k669-20261215", "mnf2-qsgw-pbe0-k669-20261227",
    "mnte-qsgw-hse06-k664-20261223", "mnte-qsgw-k664-20261221", "mnte-qsgw-pbe0-k664-20261223",
    "n2-delta-st-rpa-20260913", "nio-aims-gw-int", "si-delta-st-rpa-20260824", "sic-delta-st-rpa-20260829",
  ]);
  for (const record of catalog.calculations) {
    const html = renderMaterial(record, catalog.basis_sets);
    if (record.spin_orbit === true) assert.match(html, /method-soc">SOC/, record.id);
    else assert.doesNotMatch(html, /method-soc/, record.id);
    if (record.spin_polarized === true) assert.match(html, /method-spin">SPIN/, record.id);
    else assert.doesNotMatch(html, /method-spin/, record.id);
  }
});

test("catalog method chips keep the method-dft class for every mean-field functional", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  for (const record of catalog.calculations) {
    const html = renderMaterial(record, catalog.basis_sets);
    assert.doesNotMatch(html, /method-(?:pbe|lda|gga|pbesol|scan|hse)\b/, record.id);
    for (const text of [...html.matchAll(/method-tag method-dft">([^<]+)</g)].map(match => match[1])) {
      assert.ok(["DFT", "PBE", "LDA", "GGA", "PBEsol", "SCAN", "HSE", "PBE0"].includes(text), `${record.id}: unexpected chip text ${text}`);
    }
  }
  assert.equal(catalog.calculations.filter(record => record.functional === "PBE").length, 171);
  assert.equal(catalog.calculations.filter(record => methodNames(record).includes("PBE")).length, 172);
  assert.equal(catalog.calculations.filter(record => methodNames(record).includes("DFT")).length, 0);
  assert.equal(catalog.calculations.filter(record => methodNames(record).includes("EXX")).length, 121);
  const rpaChips = catalog.calculations.filter(record => methodNames(record).includes("RPA"));
  assert.equal(rpaChips.length, 11);
  const c2048 = rpaChips.find(record => record.id === "c2048-rpa-20260614");
  assert.deepEqual(methodNames(c2048), ["PBE", "RPA"]);
  const deltaStChips = catalog.calculations.filter(record => methodNames(record).includes("Delta-ST"));
  assert.equal(deltaStChips.length, 11);
  for (const record of deltaStChips) {
    // Delta-ST energy records carry the RPA chip; a Delta-ST GW band record carries the GW chip instead.
    assert.ok(methodNames(record).includes("RPA") || methodNames(record).includes("GW"), `${record.id}: Delta-ST records carry the RPA or GW chip`);
    assert.ok(methodNames(record).includes("PBE"), `${record.id}: Delta-ST records keep the mean-field chip`);
    assert.match(renderMaterial(record, catalog.basis_sets), /method-tag method-delta-st">Delta-ST/, record.id);
  }
  assert.equal(methodTag("Delta-ST"), '<span class="method-tag method-delta-st">Delta-ST</span>');
});

test("catalog search is field-scoped with whole-word method keywords", async () => {
  const { matchesSearch, materialSearchText, basisSearchText } = await import("../database/search.mjs");
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const bySet = new Map(catalog.basis_sets.map(set => [set.id, set]));
  const linked = new Map();
  const text = record => {
    const ids = new Set([...(record.species || []), ...(record.basis_candidates || [])].map(s => s.set_id).filter(Boolean));
    for (const id of ids) { if (!linked.has(id)) linked.set(id, []); linked.get(id).push(record); }
    return materialSearchText(record, [...ids].map(id => bySet.get(id)).filter(Boolean));
  };
  const texts = new Map(catalog.calculations.map(record => [record.id, text(record)]));
  const hits = query => catalog.calculations.filter(record => matchesSearch(texts.get(record.id), query));
  assert.equal(hits("soc").length, 15);
  assert.ok(hits("soc").some(record => record.material === "GaAs"));
  assert.equal(hits("spin").length, 16);
  assert.ok(hits("spin").some(record => record.material === "NiO"), "the NiO spin record is still found");
  assert.equal(hits("GW SOC").length, 15);
  assert.equal(hits("gw").length, catalog.calculations.filter(record => methodNames(record).includes("GW")).length);
  assert.equal(hits("exx").length, catalog.calculations.filter(record => methodNames(record).includes("EXX")).length);
  assert.equal(hits("rpa").length, catalog.calculations.filter(record => methodNames(record).includes("RPA")).length);
  for (const query of ["delta", "sternheimer", "delta-st", "Delta-Sternheimer"]) {
    const deltaStIds = hits(query).map(record => record.id);
    assert.equal(deltaStIds.length, 11, query);
    assert.ok(deltaStIds.every(id => id.includes("delta-st")), `${query}: only Delta-ST records match`);
  }
  assert.equal(hits("zzzzqq").length, 0, "absent strings match nothing");
  assert.equal(hits("!! \u2026 ??").length, 0, "punctuation-only queries match nothing");
  for (const record of catalog.calculations.slice(0, 12)) assert.ok(matchesSearch(texts.get(record.id), record.id), `${record.id} matches its own id`);
  const gaasBasis = catalog.basis_sets.filter(set => matchesSearch(basisSearchText(set, linked.get(set.id) || []), "GaAs"));
  assert.ok(gaasBasis.length > 0, "basis search reaches linked materials");
});

test("BSE records are a first-class record type in pages and explorer filters", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const bse = catalog.calculations.filter(record => recordType(record) === "bse");
  assert.ok(bse.length >= 2, "the archived LibBSE runs are typed bse");
  for (const record of bse) {
    assert.equal(recordTypeLabel(record), "BSE");
    assert.match(renderMaterial(record, catalog.basis_sets), /BSE calculation/);
  }
  assert.ok(RECORD_TYPES.some(type => type.value === "bse" && type.label === "BSE"));
  assert.ok(!RECORD_TYPES.some(type => type.value === "reader_conversion"), "the reader-conversion filter is retired");
  assert.equal(recordType({ record_type: "unexpected" }), "band", "unknown types still fall back to band");
});

test("on-the-fly auxiliary-basis records bind only pseudopotential and NAO payloads", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const sets = new Map(catalog.basis_sets.map(set => [set.id, set]));
  const otf = catalog.calculations.filter(record => record.auxiliary_basis?.mode === "otf_2c_lri_generated");
  assert.ok(otf.length > 0, "the OTF 2c-LRI records are archived");
  for (const record of otf) {
    for (const species of record.species || []) {
      const set = sets.get(species.set_id);
      assert.ok(set, `${record.id}: ${species.set_id} is archived`);
      assert.ok(!(set.files || []).some(file => file.role === "abf"), `${record.id}: ${species.set_id} carries no .abfs payload`);
    }
  }
});

test("every record carries upload provenance from the commit that added it", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  // The index is derived from the git history at build time and is not committed.
  const dir = mkdtempSync(join(tmpdir(), "upload-index-"));
  execFileSync("python3", ["scripts/build_upload_index.py", "--skip-uncommitted", "--output", join(dir, "upload-index.json")], { cwd: new URL("..", import.meta.url) });
  const index = JSON.parse(readFileSync(join(dir, "upload-index.json"), "utf8"));
  assert.ok(!catalog.calculations.some(record => Object.hasOwn(record, "upload")), "the committed catalog does not carry upload provenance");
  for (const record of catalog.calculations) record.upload = index.records[record.id];
  const instant = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/;
  const login = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/;
  assert.ok(index.records["hbn-h2o-ads-delta-st-3x3-20261213"], "committed records are indexed");
  for (const record of catalog.calculations) {
    const upload = record.upload;
    if (!upload) continue; // a record that is not committed yet has no adding commit; CI checks this strictly
    assert.match(upload.commit, /^[0-9a-f]{40}$/, `${record.id}: full commit hash`);
    assert.match(upload.authored_at, instant, `${record.id}: authored_at is an ISO 8601 instant`);
    assert.match(upload.committed_at, instant, `${record.id}: committed_at is an ISO 8601 instant`);
    assert.equal(typeof upload.author, "string", `${record.id}: author`);
    assert.ok(upload.author.length > 0, `${record.id}: author is not empty`);
    assert.equal(typeof upload.git_author, "string", `${record.id}: the raw git author name is kept`);
    // The contributor is the GitHub account of the commit author; the author's email stays out of the published index.
    assert.match(upload.github, login, `${record.id}: the GitHub account of the commit author`);
    assert.ok(!Object.hasOwn(upload, "author_email"), `${record.id}: the author email is not published`);
    // The repository link is derived from the origin remote; a local clone has none.
    assert.ok(upload.repository === null || upload.repository === "https://github.com/AroundPeking/LibRPA-database", `${record.id}: repository`);
  }
  // Basis records are indexed like calculation records.
  for (const set of catalog.basis_sets) {
    const upload = index.records[set.id];
    if (!upload) continue; // a basis record that is not committed yet has no adding commit; CI checks this strictly
    assert.match(upload.commit, /^[0-9a-f]{40}$/, `${set.id}: full commit hash`);
    assert.match(upload.github, login, `${set.id}: the GitHub account of the commit author`);
  }
  assert.ok(!Object.hasOwn(index.records, "zno-delta-st-gw-k888-20261212") || index.records["zno-delta-st-gw-k888-20261212"].commit, "index entries always carry a commit");
  // Agent sessions that committed under their own tool name uploaded the
  // owner's records; the alias shows the owner and keeps the raw name.
  const aliased = catalog.calculations.filter(record => record.upload && record.upload.git_author !== record.upload.author);
  assert.ok(aliased.length > 0, "historical tool-authored commits are aliased");
  for (const record of aliased) {
    assert.equal(record.upload.author, "AroundPeking");
    assert.equal(record.upload.git_author, "Codex");
  }
  assert.ok(!catalog.calculations.some(record => record.upload?.author === "Codex"), "no record is displayed as authored by a tool");
});

test("the detail page and the optional list column show upload time, author and commit", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const dir = mkdtempSync(join(tmpdir(), "upload-index-"));
  execFileSync("python3", ["scripts/build_upload_index.py", "--skip-uncommitted", "--output", join(dir, "upload-index.json")], { cwd: new URL("..", import.meta.url) });
  const index = JSON.parse(readFileSync(join(dir, "upload-index.json"), "utf8"));
  for (const item of catalog.calculations) item.upload = index.records[item.id] || null;
  const record = catalog.calculations.find(record => record.id === "hbn-h2o-ads-delta-st-3x3-20261213");
  const html = renderMaterial(record, []);
  const instant = record.upload.authored_at.replace("+", "\\+");
  assert.match(html, new RegExp(`<dt>Uploaded</dt><dd><time datetime="${instant}">2026-12-14 13:10 \\+08:00</time> by <a href="https://github\\.com/AroundPeking" target="_blank" rel="noopener">@AroundPeking</a> · <a href="https://github\\.com/AroundPeking/LibRPA-database/commit/${record.upload.commit}"`));
  const facts = catalog.calculations.map(recordFacts);
  const newest = sortFacts(facts, "upload", "desc");
  // Several records can be uploaded in one commit; the top row must carry the newest instant (ties break by material and id).
  const newestInstant = Math.max(...facts.filter(item => item.uploaded).map(item => Date.parse(item.uploaded)));
  assert.ok(newest[0].uploaded && Date.parse(newest[0].uploaded) === newestInstant, "the newest upload sorts first in descending order");
  const dated = newest.filter(facts => facts.uploaded);
  assert.ok(Date.parse(dated.at(-1).uploaded) < Date.parse(dated[0].uploaded), "the oldest upload sorts last");
  assert.ok(COLUMNS.some(column => column.key === "upload" && !column.fixed && !column.visible), "Uploaded is an optional column");
  const columns = visibleColumns(["material", "upload"]);
  assert.deepEqual(columns.map(column => column.key), ["material", "upload"]);
  const row = renderMaterialRow(facts.find(item => item.id === record.id), columns);
  assert.match(row, /<td data-label="Uploaded"><time datetime="[^"]+">2026-12-14<\/time><span class="table-description">AroundPeking<\/span><\/td>/);
  const newestRow = renderMaterialRow(newest[0], columns);
  assert.match(newestRow, new RegExp(`<td data-label="Uploaded"><time datetime="[^"]+">${newest[0].uploaded.slice(0, 10)}<\\/time><span class="table-description">${index.records[newest[0].id].github}<\\/span><\\/td>`));
  const bare = { ...record, upload: null };
  assert.ok(!renderMaterial(bare, []).includes("<dt>Uploaded</dt>"), "a record without provenance renders no upload row");
  assert.ok(!renderMaterial(bare, []).includes("contributor-line"), "a record without provenance renders no contributor line");
  assert.match(renderMaterialRow({ ...newest[0], uploaded: null }, columns), /<td data-label="Uploaded"><span class="not-reported">—<\/span><\/td>/);
});

test("every entry page names its contributor under the title", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const dir = mkdtempSync(join(tmpdir(), "upload-index-"));
  execFileSync("python3", ["scripts/build_upload_index.py", "--skip-uncommitted", "--output", join(dir, "upload-index.json")], { cwd: new URL("..", import.meta.url) });
  const index = JSON.parse(readFileSync(join(dir, "upload-index.json"), "utf8"));
  for (const entry of [...catalog.calculations, ...catalog.basis_sets]) entry.upload = index.records[entry.id] || null;
  const line = /<p class="contributor-line"><span class="contributor-label">Contributor<\/span><a class="contributor-badge" href="https:\/\/github\.com\/([A-Za-z0-9-]+)" target="_blank" rel="noopener" aria-label="Contributor \1 on GitHub">@\1<\/a><span class="contributor-meta">Uploaded <time datetime="[^"]+">\d{4}-\d{2}-\d{2}<\/time> · <a href="https:\/\/github\.com\/AroundPeking\/LibRPA-database\/commit\/[0-9a-f]{40}" target="_blank" rel="noopener">commit [0-9a-f]{7} ↗<\/a><\/span><\/p>/;
  const headerOf = (html, end) => html.slice(html.indexOf('<div class="detail-header">'), html.indexOf(end, html.indexOf('<div class="detail-header">')));
  for (const record of catalog.calculations) {
    if (!record.upload) continue; // a record that is not committed yet has no adding commit; CI checks this strictly
    const html = renderMaterial(record, catalog.basis_sets, catalog.calculations);
    const badge = line.exec(html);
    assert.ok(badge, `${record.id}: the contributor line links the GitHub account and the commit that added the record`);
    assert.ok(headerOf(html, "detail-header-actions").includes(badge[0]), `${record.id}: the contributor is named in the page header`);
    assert.equal(badge[1], record.upload.github, `${record.id}: the badge names the GitHub account`);
  }
  for (const set of catalog.basis_sets) {
    if (!set.upload) continue;
    const html = renderBasis(set, catalog.calculations);
    const badge = line.exec(html);
    assert.ok(badge, `${set.id}: the contributor line links the GitHub account and the commit that added the basis record`);
    assert.ok(headerOf(html, "</div></div>").includes(badge[0]), `${set.id}: the contributor is named in the page header`);
    assert.ok(html.includes("<dt>Uploaded</dt>"), `${set.id}: the evidence section lists the upload`);
  }
  // Without a resolvable account the line still names the commit author, escaped, but never as a profile link.
  const record = catalog.calculations.find(record => record.upload);
  const hostile = `AroundPeking"><script>alert(1)</script>`;
  const unlinked = renderMaterial({ ...record, upload: { ...record.upload, github: null, author: hostile } }, []);
  assert.ok(unlinked.includes('<span class="contributor-badge">AroundPeking&quot;&gt;&lt;script&gt;'), "the commit author is escaped");
  assert.ok(!unlinked.includes("<script>alert(1)"), "the commit author cannot inject markup");
  const malformed = renderMaterial({ ...record, upload: { ...record.upload, github: hostile } }, []);
  assert.ok(!malformed.includes('class="contributor-badge" href='), "a malformed account never becomes a profile link");
  assert.ok(malformed.includes('<span class="contributor-badge">AroundPeking</span>'), "a malformed account falls back to the escaped commit author");
  assert.ok(!malformed.includes("<script>alert(1)"), "a malformed account cannot inject markup");
});

test("QSGW altermagnet records render the QSGW chip and both primary figures", () => {
  const catalog = JSON.parse(readFileSync(new URL("../database/data.json", import.meta.url), "utf8"));
  const mnf2 = catalog.calculations.find(record => record.id === "mnf2-qsgw-k669-20261215");
  assert.ok(mnf2, "mnf2-qsgw-k669-20261215 is archived");
  assert.equal(mnf2.material_class, "altermagnet");
  assert.deepEqual(methodNames(mnf2), ["PBE", "GW", "QSGW"]);
  assert.equal(methodTag("QSGW"), '<span class="method-tag method-qsgw">QSGW</span>');
  const html = renderMaterial(mnf2, catalog.basis_sets, catalog.calculations);
  assert.match(html, /method-tag method-qsgw">QSGW/);
  assert.match(html, /ks_frontier\.svg/);
  assert.match(html, /qsgw_frontier\.svg/);
  assert.match(html, /qsgw_gap_convergence\.svg/);
});
