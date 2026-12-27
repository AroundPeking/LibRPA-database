// Standalone ML-GW "Dataset" tab: the 122 untwisted MoS2 ABACUS + LibRPA
// G0W0 training configurations of HamGNNGW V8.1, archived on df_dcu.
//
// Deliberately separate from the first-principles Materials catalog and from
// the ML-GW twisted-moire prediction cases. The per-config detail panel uses
// the same card / metric / file vocabulary as a Materials record so the
// archived numbers can be checked against the raw energy_qp output.
import { esc, formulaHtml as formatFormula, fileUrl } from "./records.mjs";
import { renderFiles } from "./files.mjs";
import {
  CAMERA_PRESETS,
  brillouinZone,
  loadStructureFile,
  sceneSvg,
  structureScene,
  zoneScene,
} from "./structure.mjs?v=20261224-ml-gw-v42";

const WINDOWS = {
  full: { label: "Full (−1.5..3.0 eV)", emin: -1.5, emax: 3.0, step: 0.5 },
  frontier: { label: "Frontier (−0.8..2.5 eV)", emin: -0.8, emax: 2.5, step: 0.5 },
  vbm: { label: "VBM zoom (−0.8..0.5 eV)", emin: -0.8, emax: 0.5, step: 0.2 },
};

function fmtNum(val, digits = 3) {
  return Number.isFinite(val) ? val.toFixed(digits) : "—";
}

function safeId(id) {
  return String(id || "").replace(/[^a-z0-9_-]/gi, "");
}

function fileByRole(entry, role) {
  return (entry?.files || []).find(f => f.role === role) || null;
}

function kLabel(label) {
  return { G: "Γ", K: "K", M: "M" }[label] || label;
}

function transition(m) {
  if (!m) return "—";
  return `${kLabel(m.vbm_label)} → ${kLabel(m.cbm_label)}`;
}

export function renderMlGwDatasetBandPlot(entry, bands, uiState = {}) {
  const mode = uiState.datasetBandMode || "both";
  const winKey = WINDOWS[uiState.datasetBandWindow] ? uiState.datasetBandWindow : "full";
  const win = WINDOWS[winKey];
  const controls = `<div class="mlgw-band-controls">
    <div class="element-mode" role="group" aria-label="Band curve overlay">
      ${[["both", "PBE + G₀W₀"], ["g0w0", "G₀W₀"], ["pbe", "PBE"]].map(([val, label]) =>
        `<label><input type="radio" name="mlgwDatasetBandMode" value="${val}"${mode === val ? " checked" : ""}><span>${label}</span></label>`
      ).join("")}
    </div>
    <label class="mlgw-window-select"><span>Window</span>
      <select data-mlgw-dataset-window aria-label="Energy window">
        ${Object.entries(WINDOWS).map(([key, cfg]) =>
          `<option value="${key}"${key === winKey ? " selected" : ""}>${esc(cfg.label)}</option>`
        ).join("")}
      </select>
    </label>
  </div>`;

  const head = `<div class="mlgw-card-head"><div>
      <h3>Frontier PBE vs G₀W₀ quasiparticle energies</h3>
      <p class="mlgw-card-sub">${bands ? `${bands.s_path.length} SCF-mesh k-points · ${bands.bands_gw?.[0]?.length || "—"} frontier bands · E<sub>VBM</sub> = 0 eV each` : `${entry.band_summary?.n_kpoints || "—"} mesh k-points`}</p>
    </div>${controls}</div>`;

  if (!bands) {
    return `<article class="mlgw-card mlgw-band-card" data-mlgw-dataset-bands-host="${esc(entry.id)}">${head}
      <div class="mlgw-loading" role="status">Loading verified frontier energies…</div></article>`;
  }

  const sPath = bands.s_path || [];
  const xMin = sPath[0] ?? 0;
  const xMax = sPath[sPath.length - 1] ?? 1;
  const W = 680, H = 370;
  const pad = { top: 20, right: 20, bottom: 44, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const xOf = x => pad.left + (xMax > xMin ? ((x - xMin) / (xMax - xMin)) * plotW : 0);
  const yOf = y => pad.top + plotH * (1 - (y - win.emin) / (win.emax - win.emin));
  const yTicks = [];
  for (let i = 0; i <= Math.round((win.emax - win.emin) / win.step); i++) yTicks.push(Number((win.emin + i * win.step).toFixed(4)));
  const yGrid = yTicks.map(y => `<line x1="${pad.left}" y1="${yOf(y).toFixed(1)}" x2="${W - pad.right}" y2="${yOf(y).toFixed(1)}" class="${Math.abs(y) < 1e-6 ? "chart-parity" : "chart-grid"}"/><text x="${pad.left - 8}" y="${(yOf(y) + 4).toFixed(1)}" text-anchor="end" class="chart-tick">${y.toFixed(1)}</text>`).join("");
  const kGrid = (bands.ticks || []).map((idx, i) => {
    const s = sPath[idx];
    if (!Number.isFinite(s)) return "";
    return `<line x1="${xOf(s).toFixed(1)}" y1="${pad.top}" x2="${xOf(s).toFixed(1)}" y2="${pad.top + plotH}" class="chart-grid"/><text x="${xOf(s).toFixed(1)}" y="${H - pad.bottom + 22}" text-anchor="middle" class="chart-label">${esc(kLabel((bands.labels || [])[i] || ""))}</text>`;
  }).join("");

  const draw = (matrix, color, dashed, width) => {
    if (!Array.isArray(matrix) || !matrix.length) return "";
    let out = "";
    for (let b = 0; b < (matrix[0].length || 0); b++) {
      const pts = [];
      for (let k = 0; k < matrix.length && k < sPath.length; k++) {
        const e = matrix[k][b];
        if (Number.isFinite(e)) pts.push(`${xOf(sPath[k]).toFixed(1)},${yOf(e).toFixed(1)}`);
      }
      if (pts.length >= 2) out += `<polyline fill="none" stroke="${color}" stroke-width="${width}"${dashed ? ' stroke-dasharray="4 3" stroke-opacity="0.72"' : ""} points="${pts.join(" ")}"/>`;
    }
    return out;
  };
  let curves = "";
  if (mode === "pbe" || mode === "both") curves += draw(bands.bands_pbe, "#0f766e", mode === "both", mode === "both" ? 1.3 : 1.7);
  if (mode === "g0w0" || mode === "both") curves += draw(bands.bands_gw, "#dc2626", false, 1.85);
  const clipId = `mlgw-dataset-clip-${safeId(entry.id)}`;

  return `<article class="mlgw-card mlgw-band-card" data-mlgw-dataset-bands-host="${esc(entry.id)}">
    ${head}
    <ul class="chart-legend mlgw-band-legend">
      <li><span class="mlgw-line-swatch mlgw-line-pbe"></span>ABACUS PBE (KS)</li>
      <li><span class="mlgw-line-swatch mlgw-line-gw"></span>LibRPA G₀W₀ (QP)</li>
    </ul>
    <div class="chart-frame">
      <svg class="gap-scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="PBE and G0W0 frontier energies for ${esc(entry.id)}">
        <defs><clipPath id="${clipId}"><rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}"/></clipPath></defs>
        ${yGrid}${kGrid}
        <g clip-path="url(#${clipId})">${curves}</g>
        <rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="none" class="chart-axis"/>
        <text x="16" y="${pad.top + plotH / 2}" text-anchor="middle" transform="rotate(-90 16 ${pad.top + plotH / 2})" class="chart-label">E − E_VBM (eV)</text>
      </svg>
    </div>
    <p class="mlgw-card-sub">Sampled on the SCF Monkhorst-Pack mesh and snapped to the nearest mesh point along Γ–M–K–Γ; this is a verification chart of archived QP/KS energies, not a continuous band calculation.</p>
  </article>`;
}

function renderStructureCard(entry, uiState = {}) {
  const stru = fileByRole(entry, "structure");
  const preset = uiState.datasetViewPreset || "top";
  return `<article class="mlgw-card mlgw-structure-card" data-mlgw-dataset-structure-host="${esc(entry.id)}">
    <div class="mlgw-card-head"><div>
      <h3>Crystal structure &amp; Brillouin zone</h3>
      <p class="mlgw-card-sub">${entry.natoms} atoms · ${entry.layers}L ${esc(entry.stacking)} · θ = 0° · ABACUS <code>STRU</code></p>
    </div>
    <div class="structure-view-actions mlgw-stru-actions">
      ${["top", "side", "iso"].map(p => `<button type="button" data-mlgw-dataset-preset="${p}" aria-pressed="${preset === p}" class="${preset === p ? "is-active" : ""}">${p === "top" ? "Top (c)" : p === "side" ? "Side" : "3D"}</button>`).join("")}
      <button type="button" data-mlgw-dataset-zoom="out" aria-label="Zoom out structure">−</button>
      <button type="button" data-mlgw-dataset-zoom="in" aria-label="Zoom in structure">+</button>
    </div></div>
    <div class="mlgw-stru-toggles"><label class="nao-toggle"><input type="checkbox" data-mlgw-dataset-tile${uiState.datasetTile2x2 ? " checked" : ""}><span>2×2 tiling</span></label></div>
    <div class="mlgw-stru-stage"><div class="mlgw-stru-main">
      <div class="structure-canvas mlgw-stru-canvas" data-mlgw-dataset-canvas="cell" tabindex="0" role="group" aria-label="Interactive untwisted MoS2 structure"><p class="structure-status" role="status">Loading verified STRU…</p></div>
      <div class="structure-legend mlgw-stru-legend" data-mlgw-dataset-legend></div>
    </div><div class="mlgw-bz-box"><h4>First Brillouin zone</h4><div class="structure-canvas mlgw-bz-canvas" data-mlgw-dataset-canvas="bz"></div></div></div>
    <p class="structure-metrics mlgw-stru-metrics" data-mlgw-dataset-metrics></p>
    <div class="mlgw-card-links">${stru ? `<button type="button" class="text-button" data-preview="${esc(stru.path)}">Preview STRU</button><a href="${esc(fileUrl(stru))}" download="${esc(entry.id)}.STRU">Download STRU ↓</a>` : ""}</div>
  </article>`;
}

function renderDetail(entry, uiState) {
  const pbe = entry.metrics?.pbe || {};
  const gw = entry.metrics?.g0w0 || {};
  const bands = uiState.datasetBandsCache?.get(entry.id) || null;
  const files = [entry.record_file, ...(entry.files || [])].filter(Boolean);
  const prov = entry.provenance || {};
  const setup = entry.ab_initio_setup || null;
  return `<section class="mlgw-detail-panel" aria-labelledby="mlgw-dataset-config-heading">
    <div class="breadcrumb"><a href="#/materials">Materials</a><span>/</span><a href="#/ml-gw">ML-GW</a><span>/</span><a href="#/ml-gw/dataset">Dataset</a><span>/</span><span>${esc(entry.id)}</span></div>
    <div class="mlgw-case-header"><div>
      <div class="detail-tags">
        <span class="mlgw-badge">First-principles training data</span>
        <span class="dimension-tag">2D</span>
        <span class="type-tag">θ = 0° (untwisted)</span>
        <span class="type-tag">${entry.layers}L ${esc(entry.stacking)}</span>
        <span class="type-tag">${esc(entry.split)} split</span>
      </div>
      <h2 id="mlgw-dataset-config-heading">${formatFormula(entry.formula)} · ${esc(entry.id)}</h2>
      <p class="nao-sys-note">${esc(entry.notes || "")}</p>
    </div></div>

    <div class="metric-grid mlgw-model-grid">
      <div><span>PBE gap</span><strong>${fmtNum(pbe.gap_ev)} eV</strong><small>${esc(transition(pbe))}</small></div>
      <div><span>G₀W₀ gap</span><strong class="gw-value">${fmtNum(gw.gap_ev)} eV</strong><small>${esc(transition(gw))}</small></div>
      <div><span>Direct K–K gap</span><strong>${fmtNum(pbe.direct_k_gap_ev)} → ${fmtNum(gw.direct_k_gap_ev)} eV</strong><small>PBE → G₀W₀</small></div>
      <div><span>Δ-learning reconstruction</span><strong>${Number.isFinite(entry.reconstruction_diag_mae_mev) ? fmtNum(entry.reconstruction_diag_mae_mev, 2) + " meV" : "—"}</strong><small>diagonal MAE, V8.1</small></div>
      <div><span>SCF k-mesh / NAOs</span><strong>${(entry.k_mesh || []).join("×")} · ${entry.norb}</strong><small>${entry.n_occ} occupied states</small></div>
      <div><span>Frontier window</span><strong>${(entry.frontier_window || []).join("–")}</strong><small>8 bands, 1-based state index</small></div>
    </div>

    <section class="nao-sub-section" aria-labelledby="mlgw-dataset-gap-title">
      <div class="nao-sub-head"><h3 id="mlgw-dataset-gap-title">Gap definition &amp; k-resolved values</h3>
      <p>Fundamental gap = min unoccupied − max occupied QP energy over the full SCF k-mesh inside the frontier window. Values in eV, k in fractional reciprocal coordinates.</p></div>
      <div class="table-wrap"><table class="catalog-table">
        <thead><tr><th scope="col">Method</th><th scope="col" class="numeric">Gap (eV)</th><th scope="col">Transition</th><th scope="col" class="numeric">VBM (eV / band / k)</th><th scope="col" class="numeric">CBM (eV / band / k)</th><th scope="col" class="numeric">Direct K–K (eV)</th></tr></thead>
        <tbody>${[["ABACUS PBE (KS)", pbe], ["LibRPA G₀W₀ (QP)", gw]].map(([name, m]) => `<tr>
          <th scope="row">${esc(name)}</th><td class="numeric"><strong>${fmtNum(m.gap_ev)}</strong></td>
          <td>${esc(transition(m))}</td>
          <td class="numeric">${fmtNum(m.vbm_ev)} / ${m.vbm_band} / (${(m.vbm_k || []).join(", ")})</td>
          <td class="numeric">${fmtNum(m.cbm_ev)} / ${m.cbm_band} / (${(m.cbm_k || []).join(", ")})</td>
          <td class="numeric">${fmtNum(m.direct_k_gap_ev)}</td></tr>`).join("")}</tbody>
      </table></div>
    </section>

    <div class="mlgw-visuals-grid">
      ${renderMlGwDatasetBandPlot(entry, bands, uiState)}
      ${renderStructureCard(entry, uiState)}
    </div>

    ${setup ? `<section class="nao-sub-section" aria-labelledby="mlgw-dataset-setup-title">
      <div class="nao-sub-head"><h3 id="mlgw-dataset-setup-title">Reproducibility: ABACUS + LibRPA inputs</h3>
      <p>The exact <code>INPUT</code>, <code>KPT</code>, <code>STRU</code>, SG15 pseudopotentials, NAO <code>.orb</code> basis sets and <code>librpa.in</code> of the producer run are archived below. Put them in one directory as the ABACUS producer folder to rerun the PBE SCF; the auxiliary basis is generated on the fly, so no <code>.abfs</code> file is needed.</p></div>
      <div class="metric-grid mlgw-model-grid">
        <div><span>DFT functional &amp; cutoff</span><strong>${esc(setup.functional || "PBE")} · ${setup.ecutwfc_ry ?? "—"} Ry</strong><small>${esc(setup.frontend || "ABACUS")} ${esc(String(setup.basis_type || "lcao").toUpperCase())} · ${esc(setup.smearing || "")}</small></div>
        <div><span>k-mesh &amp; solver</span><strong>${esc(setup.kmesh || "—")}</strong><small>nbands = ${setup.nbands ?? "—"} · ${esc(setup.ks_solver || "")}</small></div>
        <div><span>Mo NAO basis &amp; PP</span><strong>4s2p2d1f (27 NAOs)</strong><small><code>${esc(String(setup.nao_basis?.Mo || "").split(" ")[0] || "Mo_14e-4s2p2d1f-27-abf256.orb")}</code> · <code>Mo.upf</code></small></div>
        <div><span>S NAO basis &amp; PP</span><strong>2s2p2d1f (25 NAOs)</strong><small><code>${esc(String(setup.nao_basis?.S || "").split(" ")[0] || "S_6e-2s2p2d1f-25-abf298.orb")}</code> · <code>S.upf</code></small></div>
      </div>
      <p class="nao-sys-note"><strong>Auxiliary basis &amp; 2D Coulomb:</strong> ${esc(setup.abf_mode || "")} · ${esc(setup.gw_engine || "")}.</p>
      <div class="code-block mlgw-api-snippet"><button type="button" class="copy-button" data-copy>Copy</button><pre><code># Reproduce ${esc(entry.id)} from the archived inputs
mkdir -p producer gw &amp;&amp; cd producer
# download STRU, INPUT, KPT, Mo.upf, S.upf, and both .orb files here
abacus &gt; abacus.out        # PBE SCF, writes OUT.ABACUS/*.csr
cd ../gw &amp;&amp; cp ../dataset/inputs/librpa.in ./
# librpa.in: input_dir = ../producer, nfreq = 16, use_2d_dielectric = t
librpa &gt; librpa.out        # SOS-G0W0, writes energy_qp
sha256sum energy_qp          # compare with the archived hash below</code></pre></div>
    </section>` : ""}

    <section class="nao-sub-section" aria-labelledby="mlgw-dataset-files-title">
      <div class="nao-sub-head"><h3 id="mlgw-dataset-files-title">Archived files &amp; AI access</h3>
      <p>Same file-card format as a Materials record. Every file (including the ABACUS inputs, SG15 pseudopotentials and NAO basis sets needed to reproduce this configuration) is SHA-256 anchored; the raw <code>energy_qp</code> stays on df_dcu with its hash recorded below for verification.</p></div>
      ${renderFiles(files)}
      <div class="code-block mlgw-api-snippet"><button type="button" class="copy-button" data-copy>Copy</button><pre><code># MCP tool calls for ${esc(entry.id)}
get_ml_gw_dataset_config({"config_id": "${esc(entry.id)}"})
get_ml_gw_dataset_bands({"config_id": "${esc(entry.id)}", "method": "both"})

# raw source on df_dcu (verification)
${esc(prov.energy_qp_path || "")}
sha256: ${esc(prov.energy_qp_sha256 || "")}</code></pre></div>
    </section>
  </section>`;
}

export function renderMlGwDataset(data, uiState = {}) {
  const configs = Array.isArray(data?.configs) ? data.configs : [];
  const counts = data?.counts || {};
  const split = uiState.datasetSplit || "all";
  const layers = uiState.datasetLayers || "all";
  const query = String(uiState.datasetQuery || "").trim().toLowerCase();
  const matches = c => (split === "all" || c.split === split)
    && (layers === "all" || String(c.layers) === layers)
    && (!query || `${c.id} ${c.title || ""} ${c.formula || ""}`.toLowerCase().includes(query));
  const visible = configs.filter(matches);
  const active = visible.find(c => c.id === uiState.datasetId) || visible[0] || null;
  const gwTransitions = data?.g0w0_transitions || {};

  const rows = visible.map(c => {
    const pbe = c.metrics?.pbe || {};
    const gw = c.metrics?.g0w0 || {};
    return `<tr class="material-row mlgw-case-row${active && c.id === active.id ? " is-selected" : ""}" data-mlgw-dataset-config="${esc(c.id)}" tabindex="0" aria-selected="${active && c.id === active.id ? "true" : "false"}">
      <th scope="row"><span class="mlgw-row-title"><strong class="material-link">${formatFormula(c.formula)} · ${c.layers}L ${esc(c.stacking)}</strong></span><span class="table-description"><code>${esc(c.id)}</code></span></th>
      <td>${esc(c.split)}</td>
      <td class="numeric">${c.k_mesh?.join("×") || "—"}</td>
      <td class="numeric">${fmtNum(pbe.gap_ev)} → <strong class="gw-value">${fmtNum(gw.gap_ev)}</strong></td>
      <td>${esc(transition(pbe))} → <strong>${esc(transition(gw))}</strong></td>
      <td class="numeric">${fmtNum(pbe.direct_k_gap_ev)} → ${fmtNum(gw.direct_k_gap_ev)}</td>
      <td class="numeric">${Number.isFinite(c.reconstruction_diag_mae_mev) ? fmtNum(c.reconstruction_diag_mae_mev, 2) : "—"}</td>
    </tr>`;
  }).join("");

  return `
    <div class="explorer-hero mlgw-hero">
      <div class="intro-text">
        <p class="kicker">ML-GW · TRAINING DATASET</p>
        <h1 id="ml-gw-title">Untwisted MoS₂ training configurations.</h1>
        <p>The ${counts.total ?? configs.length} ABACUS PBE + LibRPA SOS-G₀W₀ configurations used to train <strong>HamGNNGW V8.1</strong>, archived here as their own dataset instead of flooding the Materials catalog with duplicate MoS₂ rows. Select any row for a Materials-style detail page with gap definitions, k-resolved values, frontier energies and SHA-256-anchored files.</p>
      </div>
      <div class="stats" aria-label="ML-GW dataset inventory">
        <div><strong>${counts.total ?? configs.length}</strong><span>Configurations</span></div>
        <div><strong>${counts.monolayer ?? "—"} / ${counts.bilayer ?? "—"}</strong><span>1L / 2L</span></div>
        <div><strong>${counts.train ?? "—"}/${counts.val ?? "—"}/${counts.test ?? "—"}</strong><span>Train / val / test</span></div>
        <div><strong>${gwTransitions["G-K"] ?? "—"}</strong><span>G₀W₀ Γ–K gaps</span></div>
      </div>
    </div>

    <div class="mlgw-dataset-tabs" role="group" aria-label="ML-GW sections">
      <a href="#/ml-gw" data-nav="ml-gw-cases">Twisted predictions</a>
      <a href="#/ml-gw/dataset" data-nav="ml-gw-dataset" class="is-active" aria-current="page">Dataset (${counts.total ?? configs.length})</a>
    </div>

    <section class="mlgw-table-section" aria-labelledby="mlgw-dataset-title">
      <div class="catalog-toolbar">
        <div><h2 id="mlgw-dataset-title">Training configurations</h2>
          <p>θ = 0° (untwisted) · ${esc(data?.source?.cluster || "df_dcu")} · ${esc(data?.source?.dataset_dir || "")}. Gaps in eV from the SCF k-mesh frontier window; “transition” names the VBM → CBM k points (Γ, K, M or fractional coordinates).</p></div>
        <div class="mlgw-dataset-filters">
          <label>Split <select data-mlgw-dataset-filter="datasetSplit">
            ${[["all", "All"], ["train", "Train"], ["val", "Val"], ["test", "Test"]].map(([v, l]) => `<option value="${v}"${split === v ? " selected" : ""}>${l}</option>`).join("")}
          </select></label>
          <label>Layers <select data-mlgw-dataset-filter="datasetLayers">
            ${[["all", "All"], ["1", "1L"], ["2", "2L"]].map(([v, l]) => `<option value="${v}"${layers === v ? " selected" : ""}>${l}</option>`).join("")}
          </select></label>
          <label>Find <input type="search" data-mlgw-dataset-search placeholder="config id, title…" value="${esc(uiState.datasetQuery || "")}" aria-label="Filter configurations by id or title"></label>
          <span class="mlgw-dataset-count" data-mlgw-dataset-count>${visible.length} / ${configs.length} shown</span>
        </div>
      </div>
      <div class="catalog"><div class="table-wrap" tabindex="0" role="region" aria-label="ML-GW training configurations">
        <table class="catalog-table mlgw-cases-table">
          <thead><tr>
            <th scope="col">Configuration</th><th scope="col">Split</th><th scope="col" class="numeric">k-mesh</th>
            <th scope="col" class="numeric">E<sub>g</sub> PBE → G₀W₀ (eV)</th><th scope="col">Transition PBE → G₀W₀</th>
            <th scope="col" class="numeric">K–K PBE → G₀W₀ (eV)</th><th scope="col" class="numeric">Rec. MAE (meV)</th>
          </tr></thead>
          <tbody>${rows || '<tr><td colspan="7">No configurations match the filters.</td></tr>'}</tbody>
        </table>
      </div></div>
      <p class="catalog-footnote">One row per training configuration. These are first-principles training labels, not ML predictions; the twisted moiré predictions are on the other ML-GW tab.</p>
    </section>

    ${active ? renderDetail(active, uiState) : ""}
  `;
}

async function fetchVerifiedJson(file, fetcher = fetch) {
  const response = await fetcher(fileUrl(file), { signal: AbortSignal.timeout(15000), referrerPolicy: "no-referrer" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const bytes = await response.arrayBuffer();
  if (/^[a-f0-9]{64}$/.test(file.sha256 || "")) {
    const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map(v => v.toString(16).padStart(2, "0")).join("");
    if (digest !== file.sha256) throw new Error("bands.json SHA-256 mismatch");
  }
  return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
}

export function installMlGwDataset(container, { getData, getState, onChange }) {
  const structureCache = new Map();
  let activeViewer = null;
  let drag = null;

  const activeConfig = () => {
    const st = getState();
    const configs = getData()?.configs || [];
    return configs.find(c => c.id === st.datasetId) || configs[0] || null;
  };

  const drawViewer = () => {
    if (!activeViewer || !activeViewer.host.isConnected) return;
    const st = getState();
    const repeat = st.datasetTile2x2 ? [2, 2, 1] : [1, 1, 1];
    const scene = structureScene(activeViewer.structure, { repeat, layerColors: true });
    const cell = activeViewer.host.querySelector('[data-mlgw-dataset-canvas="cell"]');
    const bz = activeViewer.host.querySelector('[data-mlgw-dataset-canvas="bz"]');
    const legend = activeViewer.host.querySelector("[data-mlgw-dataset-legend]");
    const metrics = activeViewer.host.querySelector("[data-mlgw-dataset-metrics]");
    if (cell) cell.innerHTML = sceneSvg(scene, activeViewer.cameras.cell, "Untwisted MoS2 structure", { atomScale: 0.95 });
    if (bz && activeViewer.bzScene) bz.innerHTML = sceneSvg(activeViewer.bzScene, activeViewer.cameras.bz, "First Brillouin zone");
    if (legend) legend.innerHTML = (scene.legend || []).map(i => `<span><i style="background:${i.color}"></i>${esc(i.label)}</span>`).join("");
    if (metrics) metrics.textContent = `${activeViewer.structure.sites.length} atoms/cell · a, b, c = ${activeViewer.structure.cell.map(a => Math.hypot(...a).toFixed(3)).join(", ")} Å`;
  };

  async function hydrateActiveConfig() {
    const st = getState();
    const entry = activeConfig();
    if (!entry) return;
    const bandsFile = fileByRole(entry, "bands_json");
    if (bandsFile && !st.datasetBandsCache.has(entry.id)) {
      try {
        const data = await fetchVerifiedJson(bandsFile);
        st.datasetBandsCache.set(entry.id, data);
        const host = container.querySelector(`[data-mlgw-dataset-bands-host="${CSS.escape(entry.id)}"]`);
        if (host) host.outerHTML = renderMlGwDatasetBandPlot(entry, data, st);
      } catch (error) {
        const status = container.querySelector(`[data-mlgw-dataset-bands-host="${CSS.escape(entry.id)}"] .mlgw-loading`);
        if (status) status.textContent = `Frontier energies unavailable: ${error.message}`;
      }
    }
    const struFile = fileByRole(entry, "structure");
    const host = container.querySelector(`[data-mlgw-dataset-structure-host="${CSS.escape(entry.id)}"]`);
    if (!struFile || !host) return;
    try {
      let structure = structureCache.get(entry.id);
      if (!structure) {
        structure = await loadStructureFile(struFile);
        structureCache.set(entry.id, structure);
      }
      if (!host.isConnected) return;
      let bz = null;
      try { bz = zoneScene(brillouinZone(structure.cell)); } catch { bz = null; }
      const preset = st.datasetViewPreset || "top";
      const makeCam = CAMERA_PRESETS[preset] || CAMERA_PRESETS.top;
      activeViewer = { host, structure, bzScene: bz, cameras: { cell: makeCam(), bz: CAMERA_PRESETS.top() } };
      drawViewer();
    } catch (error) {
      const status = host.querySelector(".structure-status");
      if (status) status.textContent = `Structure preview unavailable: ${error.message}`;
    }
  }

  container.addEventListener("keydown", event => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const row = event.target.closest("[data-mlgw-dataset-config]");
    if (row && !event.target.closest("a,button")) {
      event.preventDefault();
      onChange({ datasetId: row.dataset.mlgwDatasetConfig });
    }
  });

  container.addEventListener("click", event => {
    const row = event.target.closest("[data-mlgw-dataset-config]");
    if (row && !event.target.closest("a")) { onChange({ datasetId: row.dataset.mlgwDatasetConfig }); return; }
    const preset = event.target.closest("[data-mlgw-dataset-preset]");
    if (preset && activeViewer) {
      const key = preset.dataset.mlgwDatasetPreset;
      getState().datasetViewPreset = key;
      activeViewer.cameras.cell = (CAMERA_PRESETS[key] || CAMERA_PRESETS.top)();
      container.querySelectorAll("[data-mlgw-dataset-preset]").forEach(btn => {
        const on = btn.dataset.mlgwDatasetPreset === key;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-pressed", String(on));
      });
      drawViewer();
      return;
    }
    const zoom = event.target.closest("[data-mlgw-dataset-zoom]");
    if (zoom && activeViewer) {
      const factor = zoom.dataset.mlgwDatasetZoom === "in" ? 1.15 : 1 / 1.15;
      activeViewer.cameras.cell.zoom = Math.max(0.5, Math.min(3.2, activeViewer.cameras.cell.zoom * factor));
      drawViewer();
    }
  });

  container.addEventListener("change", event => {
    const filter = event.target.closest("[data-mlgw-dataset-filter]");
    if (filter) {
      onChange({ [filter.dataset.mlgwDatasetFilter]: filter.value, datasetId: null });
      return;
    }
    if (event.target.name === "mlgwDatasetBandMode") {
      const st = getState();
      st.datasetBandMode = event.target.value;
      const entry = activeConfig();
      const host = container.querySelector(`[data-mlgw-dataset-bands-host="${entry ? CSS.escape(entry.id) : ""}"]`);
      if (entry && host) host.outerHTML = renderMlGwDatasetBandPlot(entry, st.datasetBandsCache.get(entry.id) || null, st);
      return;
    }
    if (event.target.matches("[data-mlgw-dataset-window]")) {
      const st = getState();
      st.datasetBandWindow = event.target.value;
      const entry = activeConfig();
      const host = container.querySelector(`[data-mlgw-dataset-bands-host="${entry ? CSS.escape(entry.id) : ""}"]`);
      if (entry && host) host.outerHTML = renderMlGwDatasetBandPlot(entry, st.datasetBandsCache.get(entry.id) || null, st);
      return;
    }
    if (event.target.matches("[data-mlgw-dataset-tile]")) {
      getState().datasetTile2x2 = event.target.checked;
      drawViewer();
    }
  });

  container.addEventListener("input", event => {
    if (!event.target.matches("[data-mlgw-dataset-search]")) return;
    const q = event.target.value.trim().toLowerCase();
    getState().datasetQuery = event.target.value;
    const rows = [...container.querySelectorAll("[data-mlgw-dataset-config]")];
    let shown = 0;
    rows.forEach(row => {
      const text = `${row.dataset.mlgwDatasetConfig} ${row.textContent || ""}`.toLowerCase();
      row.hidden = Boolean(q) && !text.includes(q);
      if (!row.hidden) shown += 1;
    });
    const counter = container.querySelector("[data-mlgw-dataset-count]");
    if (counter) counter.textContent = `${shown} / ${rows.length} shown`;
  });

  container.addEventListener("pointerdown", event => {
    const canvas = event.target.closest("[data-mlgw-dataset-canvas]");
    if (!canvas || event.button !== 0 || !activeViewer) return;
    drag = { canvas, kind: canvas.dataset.mlgwDatasetCanvas, x: event.clientX, y: event.clientY, id: event.pointerId };
    canvas.setPointerCapture(event.pointerId);
  });
  container.addEventListener("pointermove", event => {
    if (!drag || drag.id !== event.pointerId || !activeViewer) return;
    const cam = activeViewer.cameras[drag.kind];
    if (!cam) return;
    cam.yaw += (event.clientX - drag.x) * 0.01;
    cam.pitch += (event.clientY - drag.y) * 0.01;
    drag.x = event.clientX; drag.y = event.clientY;
    drawViewer();
  });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) container.addEventListener(ev, () => { drag = null; });

  return { hydrateActiveConfig };
}
