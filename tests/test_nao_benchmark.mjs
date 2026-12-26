import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import {
  buildBenchmarkIndex,
  renderGapBarChart,
  renderBandComparison,
  renderRadialSmoothnessSection,
  renderArchivedFilesSection,
  renderNaoBenchmark,
  systemStatus,
} from "../database/nao-benchmark.mjs";
import { parseRadial } from "../database/radial.mjs";

const REPO_ROOT = new URL("../", import.meta.url);
const realData = JSON.parse(
  readFileSync(new URL("../database/nao-benchmark/data.json", import.meta.url), "utf8"),
);

test("nao-benchmark data.json enforces verified-only entries, real dense bands only, and archived file integrity", () => {
  assert.equal(realData.schema_version, "1.0");
  assert.equal(realData.methods.length, 4);
  assert.deepEqual(
    realData.methods.map(m => m.id),
    ["delta_st", "dojo_dzp", "dojo_tzdp", "gw_tzdp"],
  );
  assert.ok(realData.systems.length >= 4);
  for (const sys of realData.systems) {
    assert.ok(sys.id && sys.formula && Array.isArray(sys.elements) && sys.elements.length > 0);
    assert.equal(sys.k_mesh, "8×8×8", `${sys.id} must use converged k=8×8×8`);
    if (sys.bands) {
      assert.equal(sys.bands.source, "librpa_band", `${sys.id} bands must come from real LibRPA band output`);
      assert.ok(sys.bands.k_dist.length >= 20, `${sys.id} bands must be a dense k-path, not a coarse grid`);
    }
    for (const [mid, entry] of Object.entries(sys.methods || {})) {
      if (entry === null) continue;
      assert.equal(entry.status, "verified", `${sys.id}.${mid} must be verified if non-null`);
      assert.ok(Number.isFinite(entry.gw_gap_gamma), `${sys.id}.${mid} needs finite gw_gap_gamma`);
      for (const f of entry.files || []) {
        const bytes = readFileSync(new URL(f.path, REPO_ROOT));
        const sha = createHash("sha256").update(bytes).digest("hex");
        assert.equal(sha, f.sha256, `SHA-256 mismatch for ${f.path}`);
        assert.equal(bytes.length, f.size_bytes, `size_bytes mismatch for ${f.path}`);
        if (f.role === "nao") {
          const parsed = parseRadial(bytes.toString("utf8"), { allowHeaderMismatch: true });
          assert.equal(parsed.element, f.element, `Element mismatch in ${f.path}`);
          assert.ok(parsed.channels.length > 0, `No radial channels parsed in ${f.path}`);
        } else if (["INPUT", "STRU", "KPT", "librpa.in"].includes(f.name)) {
          assert.doesNotMatch(bytes.toString("utf8"), /\/home\//, `Private /home/ path leaked in ${f.path}`);
        }
      }
    }
  }
});

test("buildBenchmarkIndex maps all 118 elements and computes GW-TZDP MAE", () => {
  const index = buildBenchmarkIndex(realData);
  assert.equal(index.stats.totalElements, 118);
  assert.equal(index.elementStatus.get("Si"), "verified");
  assert.equal(index.elementStatus.get("Mg"), "in_progress");
  assert.equal(index.elementStatus.get("O"), "in_progress");
  assert.equal(index.elementStatus.get("Fe"), "pending");
  assert.equal(index.stats.verifiedElements, 1);
  assert.ok(index.stats.gwTzdpMaeCount >= 2);
  assert.ok(Number.isFinite(index.stats.gwTzdpMae) && index.stats.gwTzdpMae < 0.1);

  const synthetic = {
    target_accuracy_ev: 0.1,
    methods: realData.methods,
    systems: [
      {
        id: "Si",
        formula: "Si",
        name: "Silicon",
        elements: ["Si"],
        status: "verified",
        methods: {
          delta_st: { status: "verified", ks_gap_gamma: 2.624, gw_gap_gamma: 3.265 },
          dojo_dzp: { status: "verified", ks_gap_gamma: 2.624, gw_gap_gamma: 3.324 },
          dojo_tzdp: { status: "verified", ks_gap_gamma: 2.620, gw_gap_gamma: 3.340 },
          gw_tzdp: { status: "verified", ks_gap_gamma: 2.622, gw_gap_gamma: 3.285 },
        },
      },
    ],
  };
  const synIdx = buildBenchmarkIndex(synthetic);
  assert.equal(systemStatus(synthetic.systems[0], synIdx.methods), "verified");
  assert.equal(synIdx.elementStatus.get("Si"), "verified");
  assert.equal(synIdx.stats.verifiedElements, 1);
  assert.equal(synIdx.stats.gwTzdpMaeCount, 1);
  assert.ok(Math.abs(synIdx.stats.gwTzdpMae - 0.02) < 1e-9);
});

test("renderNaoBenchmark renders 118 cells, radial smoothness section, and downloadable files", () => {
  const html = renderNaoBenchmark(realData, { systemId: "Si", element: "Si" });
  const cellMatches = html.match(/data-nao-element="/g) || [];
  assert.equal(cellMatches.length, 118);
  assert.match(html, /GW-ready NAO basis benchmark\./);
  assert.match(html, /NAO radial wavefunctions &amp; smoothness/);
  assert.match(html, /data-radial-path="database\/nao-benchmark\/files\/Si\/gw_tzdp\/Si_gw_tzdp_2s2p3d1f\.orb"/);
  assert.match(html, /Archived inputs, orbitals &amp; outputs/);
  assert.match(html, /data-preview="database\/nao-benchmark\/files\/Si\/gw_tzdp\/librpa\.in"/);
  assert.match(html, /download="energy_qp"/);

  const pendingHtml = renderNaoBenchmark(realData, { element: "Fe", systemId: null });
  assert.match(pendingHtml, /Iron \(Fe\)/);
  assert.match(pendingHtml, /No verified NAO benchmark system has been published/);
});

test("renderGapBarChart handles both verified data and empty/pending systems", () => {
  const si = realData.systems.find(s => s.id === "Si");
  const siSvg = renderGapBarChart(si, realData.methods, 0.1);
  assert.match(siSvg, /<svg /);
  assert.match(siSvg, /Δ-ST 3\.265 eV/);
  assert.match(siSvg, /3\.27/);

  const emptySys = {
    id: "GaAs",
    formula: "GaAs",
    methods: { delta_st: null, dojo_dzp: null, dojo_tzdp: null, gw_tzdp: null },
  };
  const emptyHtml = renderGapBarChart(emptySys, realData.methods, 0.1);
  assert.match(emptyHtml, /nao-chart-empty/);
  assert.doesNotMatch(emptyHtml, /<svg /);
});

test("renderBandComparison renders awaiting dense-band state and dense interactive curves", () => {
  const si = realData.systems.find(s => s.id === "Si");
  const waiting = renderBandComparison({ ...si, bands: null, figures: [] }, realData.methods, {});
  assert.match(waiting, /Awaiting dense band output/);
  assert.match(waiting, /GW_band_spin_1\.dat/);

  const denseMock = {
    ...si,
    bands: {
      source: "librpa_band",
      k_dist: Array.from({ length: 21 }, (_, i) => i * 0.1),
      ticks: [{ pos: 0, label: "L" }, { pos: 1.0, label: "Γ" }, { pos: 2.0, label: "X" }],
      emin_ev: -4,
      emax_ev: 6,
      series: {
        dojo_dzp: {
          ks: [Array.from({ length: 21 }, (_, i) => -1 + 0.05 * i), Array.from({ length: 21 }, (_, i) => 2.6 + 0.05 * i)],
          gw: [Array.from({ length: 21 }, (_, i) => -1 + 0.05 * i), Array.from({ length: 21 }, (_, i) => 3.3 + 0.05 * i)],
        },
        gw_tzdp: {
          ks: [Array.from({ length: 21 }, (_, i) => -1 + 0.05 * i), Array.from({ length: 21 }, (_, i) => 2.59 + 0.05 * i)],
          gw: [Array.from({ length: 21 }, (_, i) => -1 + 0.05 * i), Array.from({ length: 21 }, (_, i) => 3.27 + 0.05 * i)],
        },
      },
    },
  };
  const realSvg = renderBandComparison(denseMock, realData.methods, {
    bandMode: "both",
    bandMethods: new Set(["dojo_dzp", "gw_tzdp"]),
  });
  assert.match(realSvg, /21 dense k-path points/);
  assert.match(realSvg, /<svg /);
  assert.match(realSvg, /<polyline /);
  assert.match(realSvg, /name="naoBandMode" value="both" checked/);
  assert.match(realSvg, /data-nao-band-method="gw_tzdp" checked/);
  const customWin = renderBandComparison(denseMock, realData.methods, { bandMode: "gw", bandEmin: -2, bandEmax: 5 });
  assert.match(customWin, /data-nao-band-emin value="-2"/);
  assert.match(customWin, /data-nao-band-emax value="5"/);
});

test("renderRadialSmoothnessSection and renderArchivedFilesSection cover binary systems cleanly", () => {
  const mgo = realData.systems.find(s => s.id === "MgO");
  const radHtml = renderRadialSmoothnessSection(mgo, realData.methods);
  assert.match(radHtml, /data-element="Mg"/);
  assert.match(radHtml, /data-element="O"/);
  const filesHtml = renderArchivedFilesSection(mgo, realData.methods);
  assert.match(filesHtml, /Mg_gga_8au_100Ry_4s2p1d\.orb/);
  assert.match(filesHtml, /O_gga_7au_100Ry_2s2p1d\.orb/);
});

test("NAO benchmark route, navigation, radial wiring, and styling are wired into the SPA", () => {
  const index = readFileSync(new URL("../database/index.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../database/app.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("../database/style.css", import.meta.url), "utf8");
  assert.match(index, /href="#\/nao-benchmark" data-nav="nao-benchmark">NAO benchmark</);
  assert.match(index, /<section id="nao-benchmark-view" class="nao-benchmark-view" hidden/);
  assert.match(app, /renderNaoBenchmark/);
  assert.match(app, /installRadial\(\$\("#nao-benchmark-view"\)\)/);
  assert.match(app, /#\/nao-benchmark/);
  assert.match(app, /nao-benchmark\/data\.json/);
  assert.match(css, /\.nao-benchmark-view/);
  assert.doesNotMatch(css, /font(?:-size)?:\s*(?:[6-9]|10|11)px/);
});
