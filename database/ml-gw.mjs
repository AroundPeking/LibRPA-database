// Standalone ML-GW view: machine-learned quasiparticle band structures for
// twisted 2D moiré supercells with interactive band overlays and interactive
// crystal structure / Brillouin-zone inspection. Kept separate from the main
// first-principles materials catalog.
import { esc, formulaHtml as formatFormula, fileUrl } from "./records.mjs";
import { renderFiles } from "./files.mjs";
import {
  CAMERA_PRESETS,
  brillouinZone,
  loadStructureFile,
  sceneSvg,
  structureScene,
  zoneScene,
} from "./structure.mjs?v=20261226-ml-gw-v47";

const BAND_WINDOWS = {
  full: { label: "Full (−1.5..3.0 eV)", emin: -1.5, emax: 3.0, step: 0.5 },
  frontier: { label: "Frontier (−1.0..2.5 eV)", emin: -1.0, emax: 2.5, step: 0.5 },
  cbm: { label: "CBM zoom (1.2..2.8 eV)", emin: 1.2, emax: 2.8, step: 0.4 },
  vbm: { label: "VBM zoom (−1.2..0.2 eV)", emin: -1.2, emax: 0.2, step: 0.2 },
};

function fmtNum(val, digits = 3) {
  return Number.isFinite(val) ? val.toFixed(digits) : "—";
}

function fmtSignedMev(val, digits = 1) {
  if (!Number.isFinite(val)) return "—";
  const sign = val > 0 ? "+" : val < 0 ? "−" : "";
  return `${sign}${Math.abs(val).toFixed(digits)}`;
}

function caseFileByRole(entry, role) {
  return (entry?.files || []).find(f => f.role === role) || null;
}

export function renderMlGwBandPlot(entry, bandsData, uiState = {}) {
  const figFile = caseFileByRole(entry, "figure");
  const bandsFile = caseFileByRole(entry, "bands_json");
  const mode = uiState.bandMode || "both";
  const winKey = BAND_WINDOWS[uiState.bandWindow] ? uiState.bandWindow : "full";
  const win = BAND_WINDOWS[winKey];

  const controlsHtml = `
    <div class="mlgw-band-controls">
      <div class="element-mode" role="group" aria-label="Band curve overlay">
        ${[["both", "PBE + ML-GW"], ["ml_gw", "ML-GW"], ["pbe", "PBE"]].map(([val, label]) =>
          `<label><input type="radio" name="mlgwBandMode" value="${val}"${mode === val ? " checked" : ""}><span>${label}</span></label>`
        ).join("")}
      </div>
      <label class="mlgw-window-select">
        <span>Window</span>
        <select data-mlgw-window aria-label="Energy window">
          ${Object.entries(BAND_WINDOWS).map(([key, cfg]) =>
            `<option value="${key}"${key === winKey ? " selected" : ""}>${esc(cfg.label)}</option>`
          ).join("")}
        </select>
      </label>
    </div>`;

  if (!bandsData) {
    return `<article class="mlgw-card mlgw-band-card" data-mlgw-bands-host="${esc(entry.id)}">
      <div class="mlgw-card-head">
        <div>
          <h3>Quasiparticle band structure</h3>
          <p class="mlgw-card-sub">Aligned to E<sub>VBM</sub> = 0 eV · ${entry.band_summary?.n_kpoints || "—"} k-points · ${entry.band_summary?.n_bands || "—"} frontier bands</p>
        </div>
        ${controlsHtml}
      </div>
      <div class="mlgw-loading" role="status">Loading verified band data…</div>
    </article>`;
  }

  const sPath = bandsData.s_path || [];
  const xMin = sPath[0] ?? 0;
  const xMax = sPath[sPath.length - 1] ?? 1;
  const yMin = win.emin;
  const yMax = win.emax;

  const W = 680, H = 370;
  const pad = { top: 20, right: 20, bottom: 44, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const xOf = x => pad.left + (xMax > xMin ? ((x - xMin) / (xMax - xMin)) * plotW : 0);
  const yOf = y => pad.top + plotH * (1 - (y - yMin) / (yMax - yMin));

  const yTicks = [];
  const nSteps = Math.round((yMax - yMin) / win.step);
  for (let i = 0; i <= nSteps; i++) yTicks.push(Number((yMin + i * win.step).toFixed(4)));
  const yGrid = yTicks.map(y => {
    const py = yOf(y);
    const cls = Math.abs(y) < 1e-6 ? "chart-parity" : "chart-grid";
    return `<line x1="${pad.left}" y1="${py.toFixed(1)}" x2="${W - pad.right}" y2="${py.toFixed(1)}" class="${cls}"/>` +
      `<text x="${pad.left - 8}" y="${(py + 4).toFixed(1)}" text-anchor="end" class="chart-tick">${y.toFixed(1)}</text>`;
  }).join("");

  const ticks = bandsData.ticks || [];
  const labels = bandsData.labels || [];
  const kGrid = ticks.map((idx, i) => {
    const s = sPath[idx];
    if (!Number.isFinite(s)) return "";
    const px = xOf(s);
    return `<line x1="${px.toFixed(1)}" y1="${pad.top}" x2="${px.toFixed(1)}" y2="${pad.top + plotH}" class="chart-grid"/>` +
      `<text x="${px.toFixed(1)}" y="${H - pad.bottom + 22}" text-anchor="middle" class="chart-label">${esc(labels[i] || "")}</text>`;
  }).join("");

  const drawSeries = (matrix, color, dashed, width) => {
    if (!Array.isArray(matrix) || !matrix.length) return "";
    const nBands = matrix[0].length;
    const out = [];
    for (let b = 0; b < nBands; b++) {
      let minB = Infinity, maxB = -Infinity;
      for (let k = 0; k < matrix.length; k++) {
        const v = matrix[k][b];
        if (v < minB) minB = v;
        if (v > maxB) maxB = v;
      }
      if (maxB < yMin - 0.5 || minB > yMax + 0.5) continue;
      const pts = [];
      for (let k = 0; k < matrix.length && k < sPath.length; k++) {
        const e = matrix[k][b];
        if (!Number.isFinite(e)) continue;
        pts.push(`${xOf(sPath[k]).toFixed(1)},${yOf(e).toFixed(1)}`);
      }
      if (pts.length >= 2) {
        out.push(`<polyline fill="none" stroke="${color}" stroke-width="${width}"${dashed ? ' stroke-dasharray="4 3" stroke-opacity="0.72"' : ""} points="${pts.join(" ")}"/>`);
      }
    }
    return out.join("");
  };

  let curves = "";
  if (mode === "pbe" || mode === "both") curves += drawSeries(bandsData.bands_pbe, "#0f766e", mode === "both", mode === "both" ? 1.3 : 1.7);
  if (mode === "ml_gw" || mode === "both") curves += drawSeries(bandsData.bands_ml_gw, "#dc2626", false, 1.85);

  const pbe = entry.metrics?.pbe || {};
  const gw = entry.metrics?.ml_gw || {};
  const clipId = `mlgw-band-clip-${entry.id.replace(/[^a-z0-9_-]/gi, "")}`;

  return `<article class="mlgw-card mlgw-band-card" data-mlgw-bands-host="${esc(entry.id)}">
    <div class="mlgw-card-head">
      <div>
        <h3>Quasiparticle band structure</h3>
        <p class="mlgw-card-sub">Aligned to E<sub>VBM</sub> = 0 eV · ${sPath.length} dense k-points · ${esc(bandsData.solver || "Sub_damp_0.05")} (σ<sub>d</sub> = ${bandsData.sigma_d_ev ?? 0.05} eV)</p>
      </div>
      ${controlsHtml}
    </div>
    <ul class="chart-legend mlgw-band-legend">
      <li><span class="mlgw-line-swatch mlgw-line-pbe"></span>ABACUS PBE (KS)</li>
      <li><span class="mlgw-line-swatch mlgw-line-gw"></span>ML-GW (HamGNNGW V8.1)</li>
    </ul>
    <div class="chart-frame">
      <svg class="gap-scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="PBE and ML-GW band structure for ${esc(entry.title || entry.id)}">
        <defs><clipPath id="${clipId}"><rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}"/></clipPath></defs>
        ${yGrid}
        ${kGrid}
        <g clip-path="url(#${clipId})">${curves}</g>
        <rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="none" class="chart-axis"/>
        <text x="16" y="${pad.top + plotH / 2}" text-anchor="middle" transform="rotate(-90 16 ${pad.top + plotH / 2})" class="chart-label">E − E_VBM (eV)</text>
      </svg>
    </div>
    <div class="mlgw-band-metrics">
      <span><strong>E<sub>g</sub><sup>ind</sup>:</strong> ${fmtNum(pbe.ind_gap_ev)} → <b>${fmtNum(gw.ind_gap_ev)} eV</b></span>
      <span><strong>E<sub>g</sub><sup>K</sup>:</strong> ${fmtNum(pbe.dir_gap_k_ev)} → <b>${fmtNum(gw.dir_gap_k_ev)} eV</b></span>
      <span title="Topmost valence moiré miniband bandwidth W_VBM = max_k E_VBM(k) − min_k E_VBM(k) along Γ→M→K→Γ (Γ-valley interlayer-hybridized flat band)"><strong>W<sub>VBM</sub>:</strong> ${fmtNum(pbe.vbm_bandwidth_mev, 1)} → <b>${fmtNum(gw.vbm_bandwidth_mev, 1)} meV</b></span>
      <span title="Lowest conduction moiré miniband bandwidth W_CBM = max_k E_CBM(k) − min_k E_CBM(k) along Γ→M→K→Γ (K/Q-valley folded miniband)"><strong>W<sub>CBM</sub>:</strong> ${fmtNum(pbe.cbm_bandwidth_mev, 1)} → <b>${fmtNum(gw.cbm_bandwidth_mev, 1)} meV</b></span>
    </div>
    <div class="mlgw-card-links">
      ${bandsFile ? `<a href="${esc(fileUrl(bandsFile))}" download="${esc(bandsFile.name || "bands.json")}">Download bands.json ↓</a>` : ""}
      ${figFile ? `<a href="${esc(fileUrl(figFile))}" target="_blank" rel="noopener">Open publication PNG ↗</a>` : ""}
    </div>
  </article>`;
}

export function renderMlGwStructureCard(entry, uiState = {}) {
  const struFile = caseFileByRole(entry, "structure");
  const viewPreset = uiState.viewPreset || "top";
  const tiled = Boolean(uiState.tile2x2);
  const layerColors = uiState.layerColors !== false;
  return `<article class="mlgw-card mlgw-structure-card" data-mlgw-structure-host="${esc(entry.id)}" data-stru-path="${esc(struFile?.path || "")}">
    <div class="mlgw-card-head">
      <div>
        <h3>Crystal structure &amp; moiré registry</h3>
        <p class="mlgw-card-sub">${entry.natoms} atoms · θ = ${entry.twist_angle_deg}° · ${esc(entry.stacking)} · ABACUS <code>STRU</code></p>
      </div>
      <div class="structure-view-actions mlgw-stru-actions">
        <button type="button" data-mlgw-preset="top" aria-pressed="${viewPreset === "top"}" class="${viewPreset === "top" ? "is-active" : ""}">Top (c)</button>
        <button type="button" data-mlgw-preset="side" aria-pressed="${viewPreset === "side"}" class="${viewPreset === "side" ? "is-active" : ""}">Side</button>
        <button type="button" data-mlgw-preset="iso" aria-pressed="${viewPreset === "iso"}" class="${viewPreset === "iso" ? "is-active" : ""}">3D</button>
        <button type="button" data-mlgw-zoom="out" aria-label="Zoom out structure">−</button>
        <button type="button" data-mlgw-zoom="in" aria-label="Zoom in structure">+</button>
      </div>
    </div>
    <div class="mlgw-stru-toggles">
      <label class="nao-toggle"><input type="checkbox" data-mlgw-tile${tiled ? " checked" : ""}><span>2×2 moiré tiling</span></label>
      <label class="nao-toggle"><input type="checkbox" data-mlgw-layers${layerColors ? " checked" : ""}><span>Color by layer (Top / Bottom)</span></label>
    </div>
    <div class="mlgw-stru-stage">
      <div class="mlgw-stru-main">
        <div class="structure-canvas mlgw-stru-canvas" data-mlgw-canvas="cell" tabindex="0" role="group" aria-label="Interactive twisted crystal structure. Drag or use arrow keys to rotate; plus and minus to zoom.">
          <p class="structure-status" role="status">Loading verified STRU…</p>
        </div>
        <div class="structure-legend mlgw-stru-legend" data-mlgw-legend></div>
      </div>
      <div class="mlgw-bz-box">
        <h4>First Brillouin zone</h4>
        <div class="structure-canvas mlgw-bz-canvas" data-mlgw-canvas="bz" tabindex="0" role="group" aria-label="First Brillouin zone"></div>
      </div>
    </div>
    <p class="structure-metrics mlgw-stru-metrics" data-mlgw-metrics></p>
    <div class="mlgw-card-links">
      ${struFile ? `<button type="button" class="text-button" data-preview="${esc(struFile.path)}">Preview STRU</button><a href="${esc(fileUrl(struFile))}" download="${esc(`${entry.id}.STRU`)}">Download STRU ↓</a>` : ""}
    </div>
  </article>`;
}

export function renderModelProvenance(model) {
  if (!model) return "";
  const vm = model.validation_metrics || {};
  const ts = model.training_set || {};
  const backend = model.dft_gw_backend || {};
  const fig = (model.files || []).find(f => f.role === "figure");
  return `<section class="mlgw-model-card" aria-labelledby="mlgw-model-title">
    <div class="mlgw-model-head">
      <div>
        <div class="detail-tags">
          <span class="mlgw-badge">ML-Predicted GW</span>
          <span class="type-tag">${esc(model.version)}</span>
          <span class="type-tag">${esc(model.solver?.id || "Sub_damp_0.05")}</span>
        </div>
        <h2 id="mlgw-model-title">${esc(model.name)}</h2>
        <p class="mlgw-model-desc">${esc(model.target)} · ${esc(model.architecture)}</p>
      </div>
      ${model.repository_url ? `<a class="outline-button" href="${esc(model.repository_url)}" target="_blank" rel="noopener">HamGNNGW repo ↗</a>` : ""}
    </div>
    <div class="metric-grid mlgw-model-grid">
      <div><span>Training set</span><strong>${ts.total_configs || "—"} untwisted configs</strong><small>${ts.split ? `${ts.split.train} train / ${ts.split.val} val / ${ts.split.test} test` : ""}</small></div>
      <div><span>Held-out test MAE</span><strong>${vm.test_2l_mae_mev ?? "—"}–${vm.test_1l_mae_mev ?? "—"} meV</strong><small>${esc(vm.frontier_window || "8 frontier bands")}</small></div>
      <div><span>Inference solver</span><strong>${esc(model.solver?.id || "Sub_damp_0.05")}</strong><small>σ<sub>d</sub> = ${model.solver?.sigma_d_ev ?? 0.05} eV · ${model.solver?.ghost_states ?? 0} ghosts</small></div>
      <div><span>DFT / GW backend</span><strong>ABACUS + LibRPA</strong><small>${esc(backend.gw_engine || "SOS-G0W0")} · ${esc(backend.basis_mo || "4s2p2d1f")}</small></div>
    </div>
    ${fig ? `<details class="mlgw-model-fig"><summary>Inspect held-out 1L/2L MoS₂ test-set benchmark figure</summary><figure><img src="${esc(fileUrl(fig))}" alt="${esc(fig.label || model.name)}" loading="lazy"><figcaption><span>${esc(fig.label || "")}</span><a href="${esc(fileUrl(fig))}" target="_blank" rel="noopener">Open full size ↗</a></figcaption></figure></details>` : ""}
  </section>`;
}

export function renderMlGw(data, uiState = {}) {
  const models = Array.isArray(data?.models) ? data.models : [];
  const cases = Array.isArray(data?.cases) ? data.cases : [];
  const activeCase = cases.find(c => c.id === uiState.caseId) || cases[0] || null;
  const activeModel = models.find(m => m.id === activeCase?.model_id) || models[0] || null;
  const maxAtoms = cases.reduce((m, c) => Math.max(m, Number(c.natoms) || 0), 0);
  const vm = activeModel?.validation_metrics || {};

  const rows = cases.map(c => {
    const pbe = c.metrics?.pbe || {};
    const gw = c.metrics?.ml_gw || {};
    const active = activeCase && c.id === activeCase.id;
    return `<tr class="material-row mlgw-case-row${active ? " is-selected" : ""}" data-mlgw-case="${esc(c.id)}" tabindex="0" aria-selected="${active ? "true" : "false"}">
      <th scope="row"><span class="mlgw-row-title"><strong class="material-link">${formatFormula(c.formula)} · ${c.twist_angle_deg}° (${esc(c.stacking)})</strong>${active ? '<span class="mlgw-selected-pill">Selected</span>' : ""}</span><span class="table-description"><code>${esc(c.id)}</code></span></th>
      <td class="numeric">${c.natoms} / ${c.norb}</td>
      <td class="numeric">${Number.isFinite(c.inference_time_s) ? `${c.inference_time_s.toFixed(1)} s` : "—"}</td>
      <td class="numeric">${fmtNum(pbe.ind_gap_ev)} → <strong class="gw-value">${fmtNum(gw.ind_gap_ev)}</strong></td>
      <td class="numeric">${fmtNum(pbe.dir_gap_k_ev)} → <strong class="gw-value">${fmtNum(gw.dir_gap_k_ev)}</strong></td>
      <td class="numeric">${fmtNum(pbe.vbm_bandwidth_mev, 1)} → <strong class="gw-value">${fmtNum(gw.vbm_bandwidth_mev, 1)}</strong></td>
      <td class="numeric">${fmtNum(pbe.cbm_bandwidth_mev, 1)} → <strong class="gw-value">${fmtNum(gw.cbm_bandwidth_mev, 1)}</strong></td>
      <td>${c.exact_gw_ref ? `<a href="#/material/${encodeURIComponent(c.exact_gw_ref)}">Linked ↗</a>` : c.metrics?.exact_gw ? `<span class="nao-badge nao-badge-verified" title="Exact LibRPA G0W0 (${esc(c.metrics.exact_gw.kmesh || '3×3×1')}): E_g^ind = ${fmtNum(c.metrics.exact_gw.ind_gap_ev)} eV (Δ ${fmtSignedMev(c.metrics.exact_gw.ind_gap_err_mev)} meV), VBM MAE ${fmtNum(c.metrics.exact_gw.vbm_mae_mev, 1)} meV">Verified (${fmtNum(c.metrics.exact_gw.mae_28band_1st_mev, 1)} meV)</span>` : '<span class="nao-badge nao-badge-pending">Pending</span>'}</td>
    </tr>`;
  }).join("");

  const sharedBasisFiles = (activeModel?.files || []).filter(f => f.role === "pseudopotential" || f.role === "nao_basis");
  const caseFiles = activeCase ? [activeCase.record_file, ...(activeCase.files || []), ...sharedBasisFiles].filter(Boolean) : [];
  const abInitio = activeCase?.ab_initio_setup || null;
  const figFile = activeCase ? caseFileByRole(activeCase, "figure") : null;
  const bandsData = activeCase ? uiState.bandsCache?.get(activeCase.id) || null : null;

  return `
    <div class="explorer-hero mlgw-hero">
      <div class="intro-text">
        <p class="kicker">ML-GW · TWISTED 2D MOIRÉ SUPERCELLS</p>
        <h1 id="ml-gw-title">Machine-learned GW band structures.</h1>
        <p>Zero-shot quasiparticle band structures predicted by equivariant Hamiltonian Δ-learning (<strong>HamGNNGW</strong>) trained on untwisted ABACUS + LibRPA G<sub>0</sub>W<sub>0</sub> data — kept separate from the first-principles catalog, with interactive band plots, verifiable <code>STRU</code> structures, and AI-readable JSON/MCP endpoints.</p>
      </div>
      <div class="stats" aria-label="ML-GW inventory">
        <div><strong>${cases.length}</strong><span>Twisted cases</span></div>
        <div><strong>${models.length}</strong><span>Frozen model${models.length === 1 ? "" : "s"}</span></div>
        <div><strong>${vm.test_2l_mae_mev ?? "1.92"}–${vm.test_1l_mae_mev ?? "2.50"}</strong><span>Test MAE (meV)</span></div>
        <div><strong>${maxAtoms}</strong><span>Max atoms</span></div>
      </div>
    </div>

    <div class="mlgw-dataset-tabs" role="group" aria-label="ML-GW sections">
      <a href="#/ml-gw" data-nav="ml-gw-cases" class="is-active" aria-current="page">Twisted predictions</a>
      <a href="#/ml-gw/dataset" data-nav="ml-gw-dataset">Dataset (${activeModel?.training_set?.total_configs || "122"})</a>
    </div>

    ${renderModelProvenance(activeModel)}

    <section class="mlgw-table-section" aria-labelledby="mlgw-cases-title">
      <div class="catalog-toolbar">
        <div>
          <h2 id="mlgw-cases-title">Twisted 2L MoS₂ predictions</h2>
          <p>Select any row to inspect its interactive PBE vs ML-GW band structure and crystal structure. Gaps in eV; moiré miniband bandwidths in meV, evaluated along Γ→M→K→Γ as <code>W = max<sub>k</sub> E<sub>n</sub>(k) − min<sub>k</sub> E<sub>n</sub>(k)</code> for the topmost valence band (<strong>W<sub>VBM</sub></strong>, the Γ-valley interlayer-hybridized band standardly quoted as the flat-band bandwidth in twisted MoS₂) and the lowest conduction band (<strong>W<sub>CBM</sub></strong>, K/Q-valley folded miniband).</p>
        </div>
      </div>
      <div class="catalog">
        <div class="table-wrap" tabindex="0" role="region" aria-label="ML-GW twisted cases">
          <table class="catalog-table mlgw-cases-table">
            <thead>
              <tr>
                <th scope="col">System</th>
                <th scope="col" class="numeric">Atoms / NAOs</th>
                <th scope="col" class="numeric">Time (1 DCU)</th>
                <th scope="col" class="numeric">E<sub>g</sub><sup>ind</sup> PBE → ML-GW (eV)</th>
                <th scope="col" class="numeric">E<sub>g</sub><sup>K</sup> PBE → ML-GW (eV)</th>
                <th scope="col" class="numeric" title="Topmost valence moiré band bandwidth: max_k E_VBM(k) − min_k E_VBM(k) along Γ→M→K→Γ">W<sub>VBM</sub> PBE → ML-GW (meV)</th>
                <th scope="col" class="numeric" title="Lowest conduction moiré band bandwidth: max_k E_CBM(k) − min_k E_CBM(k) along Γ→M→K→Γ">W<sub>CBM</sub> PBE → ML-GW (meV)</th>
                <th scope="col">Exact GW</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>
    </section>

    ${activeCase ? `
    <section class="mlgw-detail-panel" aria-labelledby="mlgw-case-heading">
      <div class="mlgw-case-header">
        <div>
          <div class="detail-tags">
            <span class="mlgw-badge">ML-Predicted GW</span>
            <span class="dimension-tag">${esc(activeCase.dimension.toUpperCase())}</span>
            <span class="type-tag">θ = ${activeCase.twist_angle_deg}°</span>
            <span class="type-tag">${esc(activeCase.stacking)}</span>
            <span class="type-tag">${activeCase.natoms} atoms · ${activeCase.norb} NAOs</span>
          </div>
          <h2 id="mlgw-case-heading">${esc(activeCase.title)}</h2>
          <p class="nao-sys-note">${esc(activeCase.notes || "")}</p>
        </div>
      </div>

      <div class="mlgw-visuals-grid">
        ${renderMlGwBandPlot(activeCase, bandsData, uiState)}
        ${renderMlGwStructureCard(activeCase, uiState)}
      </div>

      ${figFile ? `
      <details class="mlgw-pub-figure"${activeCase.metrics?.exact_gw ? " open" : ""}>
        <summary>Publication-grade band figure (${esc(figFile.name || "bands.png")})</summary>
        <figure>
          <img src="${esc(fileUrl(figFile))}" alt="${esc(figFile.label || activeCase.title)}" loading="lazy">
          <figcaption><span>${esc(figFile.label || "")}</span><a href="${esc(fileUrl(figFile))}" download="${esc(figFile.name || "bands.png")}">Download PNG ↓</a></figcaption>
        </figure>
      </details>` : ""}

      ${abInitio ? `
      <section class="nao-sub-section" aria-labelledby="mlgw-abinitio-title">
        <div class="nao-sub-head">
          <h3 id="mlgw-abinitio-title">Ab-initio calculation setup (ABACUS + LibRPA)</h3>
          <p>Complete DFT input, k-mesh, SG15 pseudopotentials, and NAO basis set required to reproduce the ABACUS PBE SCF / LibRPA setup from scratch. Download <code>STRU</code>, <code>INPUT</code>, <code>KPT</code>, <code>Mo.upf</code>, <code>S.upf</code>, and both <code>.orb</code> files below into one directory to run ABACUS directly.</p>
        </div>
        <div class="metric-grid mlgw-model-grid">
          <div><span>DFT functional &amp; cutoff</span><strong>${esc(abInitio.functional || "PBE")} · ${abInitio.ecutwfc_ry ?? 120} Ry</strong><small>${esc(abInitio.frontend || "ABACUS")} ${esc((abInitio.basis_type || "lcao").toUpperCase())} · ${esc(abInitio.smearing || "gaussian")}</small></div>
          <div><span>k-mesh &amp; solver</span><strong>${esc(abInitio.kmesh || "Gamma")}</strong><small>${abInitio.nbands ? `nbands = ${abInitio.nbands} · ` : ""}${esc(abInitio.ks_solver || "genelpa")}</small></div>
          <div><span>Mo NAO basis &amp; PP</span><strong>4s2p2d1f (27 NAOs)</strong><small><code>${esc(abInitio.nao_basis?.Mo?.split(" ")[0] || "Mo_14e-4s2p2d1f-27-abf256.orb")}</code> · <code>Mo.upf</code></small></div>
          <div><span>S NAO basis &amp; PP</span><strong>2s2p2d1f (25 NAOs)</strong><small><code>${esc(abInitio.nao_basis?.S?.split(" ")[0] || "S_6e-2s2p2d1f-25-abf298.orb")}</code> · <code>S.upf</code></small></div>
        </div>
        <p class="nao-sys-note"><strong>Auxiliary basis &amp; 2D Coulomb:</strong> ${esc(abInitio.abf_mode || "otf_2c_lri (exx_otf_eps_cut = 1e-5, 2D Ewald truncation)")} — no external <code>.abfs</code> file required.</p>
      </section>` : ""}

      <section class="nao-sub-section" aria-labelledby="mlgw-files-title">
        <div class="nao-sub-head">
          <h3 id="mlgw-files-title">Archived files &amp; AI access</h3>
          <p>Every file (including ABACUS <code>INPUT</code>, <code>KPT</code>, <code>STRU</code>, SG15 pseudopotentials, and NAO <code>.orb</code> basis sets) is SHA-256 anchored. AI agents can query this case over HTTP (<code>database/ml-gw/data.json</code>) or via MCP tools <code>list_ml_gw_cases</code>, <code>get_ml_gw_case</code>, and <code>get_ml_gw_bands</code>.</p>
        </div>
        ${renderFiles(caseFiles)}
        <div class="code-block mlgw-api-snippet"><button type="button" class="copy-button" data-copy>Copy</button><pre><code># MCP tool calls for ${esc(activeCase.id)}
get_ml_gw_case({"case_id": "${esc(activeCase.id)}"})
get_ml_gw_bands({"case_id": "${esc(activeCase.id)}", "method": "both", "emin_ev": -1.5, "emax_ev": 3.0})</code></pre></div>
      </section>
    </section>` : ""}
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

export function installMlGw(container, { getData, getState, onChange }) {
  const structureCache = new Map();
  let activeViewer = null;
  let drag = null;

  const drawViewer = () => {
    if (!activeViewer || !activeViewer.host.isConnected) return;
    const st = getState();
    const repeat = st.tile2x2 ? [2, 2, 1] : [1, 1, 1];
    const layerColors = st.layerColors !== false;
    const atomScale = activeViewer.structure.sites.length > 90 || st.tile2x2 ? 0.72 : 0.95;
    const cellScene = structureScene(activeViewer.structure, { repeat, layerColors });
    const cellCanvas = activeViewer.host.querySelector('[data-mlgw-canvas="cell"]');
    const bzCanvas = activeViewer.host.querySelector('[data-mlgw-canvas="bz"]');
    const legendEl = activeViewer.host.querySelector("[data-mlgw-legend]");
    const metricsEl = activeViewer.host.querySelector("[data-mlgw-metrics]");
    if (cellCanvas) cellCanvas.innerHTML = sceneSvg(cellScene, activeViewer.cameras.cell, "Twisted crystal structure", { atomScale });
    if (bzCanvas && activeViewer.bzScene) bzCanvas.innerHTML = sceneSvg(activeViewer.bzScene, activeViewer.cameras.bz, "First Brillouin zone");
    if (legendEl) {
      legendEl.innerHTML = (cellScene.legend || []).map(item => `<span><i style="background:${item.color}"></i>${esc(item.label)}</span>`).join("");
    }
    if (metricsEl) {
      const lengths = activeViewer.structure.cell.map(a => Math.hypot(...a).toFixed(3)).join(", ");
      metricsEl.textContent = `${activeViewer.structure.sites.length} atoms/cell${st.tile2x2 ? ` (${activeViewer.structure.sites.length * 4} shown in 2×2)` : ""} · a, b, c = ${lengths} Å`;
    }
  };

  async function hydrateActiveCase() {
    const data = getData();
    const st = getState();
    const cases = data?.cases || [];
    const entry = cases.find(c => c.id === st.caseId) || cases[0];
    if (!entry) return;

    // 1. Hydrate interactive bands
    const bandsFile = caseFileByRole(entry, "bands_json");
    if (bandsFile && !st.bandsCache.has(entry.id)) {
      try {
        const bandsData = await fetchVerifiedJson(bandsFile);
        st.bandsCache.set(entry.id, bandsData);
        const host = container.querySelector(`[data-mlgw-bands-host="${CSS.escape(entry.id)}"]`);
        if (host) host.outerHTML = renderMlGwBandPlot(entry, bandsData, st);
      } catch (error) {
        const host = container.querySelector(`[data-mlgw-bands-host="${CSS.escape(entry.id)}"] .mlgw-loading`);
        if (host) host.textContent = `Band data unavailable: ${error.message}`;
      }
    }

    // 2. Hydrate interactive structure
    const struFile = caseFileByRole(entry, "structure");
    const host = container.querySelector(`[data-mlgw-structure-host="${CSS.escape(entry.id)}"]`);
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
      const preset = st.viewPreset || "top";
      const makeCam = CAMERA_PRESETS[preset] || CAMERA_PRESETS.top;
      activeViewer = {
        caseId: entry.id,
        host,
        structure,
        bzScene: bz,
        cameras: { cell: makeCam(), bz: CAMERA_PRESETS.top() },
      };
      drawViewer();
    } catch (error) {
      const status = host.querySelector(".structure-status");
      if (status) status.textContent = `Structure preview unavailable: ${error.message}`;
    }
  }

  container.addEventListener("keydown", event => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const row = event.target.closest("[data-mlgw-case]");
    if (row && !event.target.closest("a,button")) {
      event.preventDefault();
      onChange({ caseId: row.dataset.mlgwCase });
    }
  });

  container.addEventListener("click", event => {
    const row = event.target.closest("[data-mlgw-case]");
    if (row && !event.target.closest("a")) {
      onChange({ caseId: row.dataset.mlgwCase });
      return;
    }
    const presetBtn = event.target.closest("[data-mlgw-preset]");
    if (presetBtn && activeViewer) {
      const preset = presetBtn.dataset.mlgwPreset;
      getState().viewPreset = preset;
      activeViewer.cameras.cell = (CAMERA_PRESETS[preset] || CAMERA_PRESETS.top)();
      container.querySelectorAll("[data-mlgw-preset]").forEach(btn => {
        const on = btn.dataset.mlgwPreset === preset;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-pressed", String(on));
      });
      drawViewer();
      return;
    }
    const zoomBtn = event.target.closest("[data-mlgw-zoom]");
    if (zoomBtn && activeViewer) {
      const factor = zoomBtn.dataset.mlgwZoom === "in" ? 1.15 : 1 / 1.15;
      activeViewer.cameras.cell.zoom = Math.max(0.5, Math.min(3.2, activeViewer.cameras.cell.zoom * factor));
      drawViewer();
    }
  });

  container.addEventListener("change", event => {
    if (event.target.name === "mlgwBandMode") {
      onChange({ bandMode: event.target.value }, { rerenderBandsOnly: true });
      return;
    }
    if (event.target.matches("[data-mlgw-window]")) {
      onChange({ bandWindow: event.target.value }, { rerenderBandsOnly: true });
      return;
    }
    if (event.target.matches("[data-mlgw-tile]")) {
      getState().tile2x2 = event.target.checked;
      drawViewer();
      return;
    }
    if (event.target.matches("[data-mlgw-layers]")) {
      getState().layerColors = event.target.checked;
      drawViewer();
    }
  });

  container.addEventListener("pointerdown", event => {
    const canvas = event.target.closest("[data-mlgw-canvas]");
    if (!canvas || event.button !== 0 || !activeViewer) return;
    drag = { canvas, kind: canvas.dataset.mlgwCanvas, x: event.clientX, y: event.clientY, id: event.pointerId };
    canvas.setPointerCapture(event.pointerId);
  });
  container.addEventListener("pointermove", event => {
    if (!drag || drag.id !== event.pointerId || !activeViewer) return;
    const cam = activeViewer.cameras[drag.kind];
    if (!cam) return;
    cam.yaw += (event.clientX - drag.x) * 0.01;
    cam.pitch += (event.clientY - drag.y) * 0.01;
    drag.x = event.clientX;
    drag.y = event.clientY;
    drawViewer();
  });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) {
    container.addEventListener(ev, () => { drag = null; });
  }

  return { hydrateActiveCase };
}
