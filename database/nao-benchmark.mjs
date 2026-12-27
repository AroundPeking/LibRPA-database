// Standalone NAO benchmark view: periodic-table progress tracker comparing
// Full Delta-ST, Dojo DZP, Dojo TZDP, and GW-Tier1 on KS gaps, GW gaps, and
// band structures. Kept separate from the main materials catalog.
import { esc, formulaHtml as formatFormula } from "./records.mjs";
import { ELEMENTS, ELEMENT_BY_SYMBOL } from "./ptable.mjs";
import { renderFiles } from "./files.mjs";

const DEFAULT_METHODS = [
  { id: "delta_st", label: "Full Δ-ST", short_label: "Δ-ST", role: "reference", color: "#0f766e" },
  { id: "dojo_dzp", label: "Dojo DZP", short_label: "DZP", role: "baseline", color: "#64748b" },
  { id: "dojo_tzdp", label: "Dojo TZDP", short_label: "TZDP", role: "baseline", color: "#d97706" },
  { id: "gw_tzdp", label: "GW-Tier1", short_label: "GW-Tier1", role: "target", color: "#2563eb" },
];

export function methodList(data) {
  return Array.isArray(data?.methods) && data.methods.length ? data.methods : DEFAULT_METHODS;
}

function isVerifiedMethod(entry) {
  return Boolean(entry && entry.status === "verified" && Number.isFinite(entry.gw_gap_gamma));
}

export function systemStatus(system, methods = DEFAULT_METHODS) {
  if (!system) return "pending";
  const m = system.methods || {};
  const verifiedCount = methods.filter(def => isVerifiedMethod(m[def.id])).length;
  if (verifiedCount === methods.length && system.status === "verified") return "verified";
  if (verifiedCount > 0 || system.status === "in_progress") return "in_progress";
  return "pending";
}

export function buildBenchmarkIndex(data) {
  const methods = methodList(data);
  const systems = Array.isArray(data?.systems) ? data.systems : [];
  const byElement = new Map();
  for (const sys of systems) {
    for (const el of sys.elements || []) {
      if (!byElement.has(el)) byElement.set(el, []);
      byElement.get(el).push(sys);
    }
  }
  const elementStatus = new Map();
  let verifiedElements = 0;
  let inProgressElements = 0;
  for (const el of ELEMENTS) {
    const linked = byElement.get(el.symbol) || [];
    if (!linked.length) {
      elementStatus.set(el.symbol, "pending");
      continue;
    }
    const statuses = linked.map(sys => systemStatus(sys, methods));
    if (statuses.some(s => s === "verified")) {
      elementStatus.set(el.symbol, "verified");
      verifiedElements++;
    } else if (statuses.some(s => s === "in_progress")) {
      elementStatus.set(el.symbol, "in_progress");
      inProgressElements++;
    } else {
      elementStatus.set(el.symbol, "pending");
    }
  }

  // Compute target-basis MAE vs the complete-basis-set reference across systems
  // that have both verified. The target is resolved by role, not by a hardcoded
  // label, so renaming the basis cannot leave the stats behind.
  const targetDef = methods.find(d => d.role === "target") || methods[methods.length - 1];
  const referenceDef = methods.find(d => d.role === "reference") || methods[0];
  const errs = [];
  for (const sys of systems) {
    const ref = sys.methods?.[referenceDef.id];
    const gw = sys.methods?.[targetDef.id];
    if (isVerifiedMethod(ref) && isVerifiedMethod(gw)) {
      errs.push(Math.abs(gw.gw_gap_gamma - ref.gw_gap_gamma));
    }
  }
  const mae = errs.length ? errs.reduce((a, b) => a + b, 0) / errs.length : null;
  const verifiedSystems = systems.filter(s => systemStatus(s, methods) === "verified").length;

  return {
    methods,
    systems,
    byElement,
    elementStatus,
    targetMethod: targetDef,
    referenceMethod: referenceDef,
    stats: {
      totalElements: ELEMENTS.length,
      verifiedElements,
      inProgressElements,
      totalSystems: systems.length,
      verifiedSystems,
      targetMae: mae,
      targetMaeCount: errs.length,
      // Legacy aliases kept for external consumers of the old field names.
      gwTzdpMae: mae,
      gwTzdpMaeCount: errs.length,
    },
  };
}

function fmtEv(val, digits = 3) {
  return Number.isFinite(val) ? val.toFixed(digits) : "—";
}

function fmtSignedEv(val, digits = 3) {
  if (!Number.isFinite(val)) return "—";
  const sign = val > 0 ? "+" : val < 0 ? "−" : "";
  return `${sign}${Math.abs(val).toFixed(digits)}`;
}

function errorClass(diff, target = 0.1) {
  if (!Number.isFinite(diff)) return "";
  const a = Math.abs(diff);
  if (a <= target) return "nao-err-good";
  if (a <= 0.25) return "nao-err-warn";
  return "nao-err-high";
}

function statusBadge(status) {
  if (status === "verified") return '<span class="nao-badge nao-badge-verified">Verified</span>';
  if (status === "in_progress") return '<span class="nao-badge nao-badge-progress">In progress</span>';
  return '<span class="nao-badge nao-badge-pending">Pending</span>';
}

export function renderBenchmarkPeriodicTable(index, selectedElement) {
  const cells = ELEMENTS.map(el => {
    const status = index.elementStatus.get(el.symbol) || "pending";
    const linked = index.byElement.get(el.symbol) || [];
    const isSelected = selectedElement === el.symbol;
    const style = `grid-row:${el.row};grid-column:${el.column}`;
    const sysTag = linked.length ? linked[0].id : "";
    const statusLabel = status === "verified" ? "verified" : status === "in_progress" ? "in progress" : "pending";
    const label = `${el.name} (${el.symbol}) — ${statusLabel}${linked.length ? `, ${linked.map(s => s.formula).join(", ")}` : ""}`;
    return `<button type="button" class="pt-cell nao-pt-cell nao-pt-${status}${isSelected ? " is-selected" : ""}" style="${style}" data-nao-element="${esc(el.symbol)}" aria-pressed="${isSelected}" aria-label="${esc(label)}" title="${esc(label)}"><small>${el.z}</small><b>${el.symbol}</b><i>${esc(sysTag)}</i></button>`;
  }).join("");
  return `<div class="ptable has-f-block nao-ptable" role="group" aria-label="NAO benchmark periodic table">${cells}</div>`;
}

export function renderGapBarChart(system, methods, targetEv = 0.1) {
  const m = system.methods || {};
  const entries = methods.map(def => ({ def, data: m[def.id] || null }));
  const values = entries.flatMap(e => [e.data?.ks_gap_gamma, e.data?.gw_gap_gamma]).filter(Number.isFinite);
  if (!values.length) {
    return '<div class="nao-chart-empty"><p>No verified k=8×8×8 gap values for this system yet. Completed values will appear here automatically once verified.</p></div>';
  }
  const refGap = isVerifiedMethod(m.delta_st) ? m.delta_st.gw_gap_gamma : null;
  const maxVal = Math.max(...values, refGap || 0, 1.0);
  const yMax = Math.ceil(maxVal * 1.15 * 2) / 2;

  const W = 620, H = 260;
  const pad = { top: 24, right: 24, bottom: 52, left: 54 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const yOf = v => pad.top + plotH * (1 - v / yMax);

  const ticks = [];
  const step = yMax <= 2 ? 0.5 : yMax <= 5 ? 1 : 2;
  for (let v = 0; v <= yMax + 1e-9; v += step) ticks.push(Number(v.toFixed(2)));

  const gridSvg = ticks.map(v => {
    const y = yOf(v);
    return `<line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" class="chart-grid"/>` +
      `<text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" class="chart-tick">${v.toFixed(v % 1 ? 1 : 0)}</text>`;
  }).join("");

  let refBandSvg = "";
  if (Number.isFinite(refGap)) {
    const yHi = yOf(Math.min(yMax, refGap + targetEv));
    const yLo = yOf(Math.max(0, refGap - targetEv));
    const yRef = yOf(refGap);
    refBandSvg =
      `<rect x="${pad.left}" y="${yHi}" width="${plotW}" height="${Math.max(2, yLo - yHi)}" fill="#0f766e" fill-opacity="0.14"/>` +
      `<line x1="${pad.left}" y1="${yRef}" x2="${W - pad.right}" y2="${yRef}" stroke="#0f766e" stroke-width="1.5" stroke-dasharray="5 4"/>` +
      `<text x="${W - pad.right - 4}" y="${yRef - 6}" text-anchor="end" class="nao-ref-label">Δ-ST ${refGap.toFixed(3)} eV (±${targetEv.toFixed(1)})</text>`;
  }

  const groupW = plotW / entries.length;
  const barW = Math.min(34, groupW * 0.28);
  const barsSvg = entries.map((e, i) => {
    const cx = pad.left + groupW * (i + 0.5);
    const ks = e.data?.ks_gap_gamma;
    const gw = e.data?.gw_gap_gamma;
    let out = `<text x="${cx}" y="${H - pad.bottom + 20}" text-anchor="middle" class="chart-label">${esc(e.def.label)}</text>`;
    if (!Number.isFinite(ks) && !Number.isFinite(gw)) {
      out += `<text x="${cx}" y="${pad.top + plotH / 2}" text-anchor="middle" class="chart-tick">pending</text>`;
      return out;
    }
    if (Number.isFinite(ks)) {
      const y = yOf(ks);
      const h = pad.top + plotH - y;
      out += `<rect x="${cx - barW - 3}" y="${y}" width="${barW}" height="${Math.max(1, h)}" rx="4" fill="${e.def.color}" fill-opacity="0.34" stroke="${e.def.color}" stroke-width="1.2"/>` +
        `<text x="${cx - barW / 2 - 3}" y="${y - 5}" text-anchor="middle" class="nao-bar-val">${ks.toFixed(2)}</text>`;
    }
    if (Number.isFinite(gw)) {
      const y = yOf(gw);
      const h = pad.top + plotH - y;
      out += `<rect x="${cx + 3}" y="${y}" width="${barW}" height="${Math.max(1, h)}" rx="4" fill="${e.def.color}"/>` +
        `<text x="${cx + barW / 2 + 3}" y="${y - 5}" text-anchor="middle" class="nao-bar-val nao-bar-val-gw">${gw.toFixed(2)}</text>`;
    }
    return out;
  }).join("");

  return `<figure class="chart-card nao-gap-chart">
    <figcaption>
      <div><h3>KS vs GW direct gap at Γ (${esc(system.formula)})</h3><p>Light bars show Kohn–Sham gaps; solid bars show G<sub>0</sub>W<sub>0</sub> gaps. Shaded band marks ±${targetEv.toFixed(1)} eV around Full Δ-ST.</p></div>
      <ul class="chart-legend">
        <li><span class="nao-swatch nao-swatch-ks"></span>KS gap</li>
        <li><span class="nao-swatch nao-swatch-gw"></span>GW gap</li>
        <li><span class="legend-line"></span>Full Δ-ST ±${targetEv.toFixed(1)} eV</li>
      </ul>
    </figcaption>
    <div class="chart-frame">
      <svg class="gap-scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="KS and GW gap comparison for ${esc(system.formula)}">
        ${gridSvg}
        ${refBandSvg}
        <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" class="chart-axis"/>
        <line x1="${pad.left}" y1="${pad.top}" x2="${pad.left}" y2="${pad.top + plotH}" class="chart-axis"/>
        <text x="16" y="${pad.top + plotH / 2}" text-anchor="middle" transform="rotate(-90 16 ${pad.top + plotH / 2})" class="chart-label">Band gap (eV)</text>
        ${barsSvg}
      </svg>
    </div>
  </figure>`;
}

export function renderBandComparison(system, methods, uiState) {
  const bands = system.bands;
  const figures = Array.isArray(system.figures) ? system.figures : [];
  if (!bands && !figures.length) {
    return `<div class="nao-band-card">
      <div class="nao-band-head">
        <h3>Band structure comparison (KS &amp; GW)</h3>
        <span class="nao-badge nao-badge-progress">Awaiting dense band output</span>
      </div>
      <p class="nao-band-empty">Interactive KS and GW band-structure overlays will render directly from dense LibRPA band outputs (<code>KS_band_spin_1.dat</code> / <code>GW_band_spin_1.dat</code>) once the dense k-path G<sub>0</sub>W<sub>0</sub> runs for ${esc(system.formula)} finish and pass verification. Coarse regular-grid k-points are not connected as band curves.</p>
    </div>`;
  }

  if (bands && Array.isArray(bands.k_dist) && bands.series) {
    const mode = uiState.bandMode || "gw";
    const enabled = uiState.bandMethods || new Set(methods.map(m => m.id));
    const kDist = bands.k_dist;
    const xMin = kDist[0] ?? 0;
    const xMax = kDist[kDist.length - 1] ?? 1;
    const defaultYMin = Number.isFinite(bands.emin_ev) ? bands.emin_ev : -6;
    const defaultYMax = Number.isFinite(bands.emax_ev) ? bands.emax_ev : 8;
    let yMin = Number.isFinite(uiState.bandEmin) ? uiState.bandEmin : defaultYMin;
    let yMax = Number.isFinite(uiState.bandEmax) ? uiState.bandEmax : defaultYMax;
    if (yMax <= yMin + 0.5) { yMin = defaultYMin; yMax = defaultYMax; }

    const W = 680, H = 340;
    const pad = { top: 20, right: 20, bottom: 42, left: 54 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const xOf = x => pad.left + (xMax > xMin ? ((x - xMin) / (xMax - xMin)) * plotW : 0);
    const yOf = y => pad.top + plotH * (1 - (y - yMin) / (yMax - yMin));

    const ySpan = yMax - yMin;
    const yStep = ySpan <= 6 ? 1 : ySpan <= 16 ? 2 : ySpan <= 30 ? 4 : 5;
    const yTicks = [];
    for (let y = Math.ceil(yMin / yStep) * yStep; y <= yMax + 1e-9; y += yStep) yTicks.push(Number(y.toFixed(2)));
    const yGrid = yTicks.map(y => {
      const py = yOf(y);
      const cls = y === 0 ? "chart-parity" : "chart-grid";
      return `<line x1="${pad.left}" y1="${py}" x2="${W - pad.right}" y2="${py}" class="${cls}"/>` +
        `<text x="${pad.left - 8}" y="${py + 4}" text-anchor="end" class="chart-tick">${y}</text>`;
    }).join("");

    const kTicks = (bands.ticks || []).map(t => {
      const px = xOf(t.pos);
      return `<line x1="${px}" y1="${pad.top}" x2="${px}" y2="${pad.top + plotH}" class="chart-grid"/>` +
        `<text x="${px}" y="${H - pad.bottom + 20}" text-anchor="middle" class="chart-label">${esc(t.label)}</text>`;
    }).join("");

    const drawCurves = (curves, color, dashed) => (curves || []).map(branch => {
      const pts = branch.map((e, idx) => {
        if (!Number.isFinite(e) || idx >= kDist.length) return null;
        return `${xOf(kDist[idx]).toFixed(1)},${yOf(e).toFixed(1)}`;
      }).filter(Boolean);
      if (pts.length < 2) return "";
      return `<polyline fill="none" stroke="${color}" stroke-width="${dashed ? 1.4 : 2}" ${dashed ? 'stroke-dasharray="4 3" stroke-opacity="0.65"' : ""} points="${pts.join(" ")}"/>`;
    }).join("");

    let pathsSvg = "";
    for (const def of methods) {
      if (!enabled.has(def.id)) continue;
      const s = bands.series[def.id];
      if (!s) continue;
      if (mode === "ks" || mode === "both") pathsSvg += drawCurves(s.ks, def.color, mode === "both");
      if (mode === "gw" || mode === "both") pathsSvg += drawCurves(s.gw, def.color, false);
    }

    const methodToggles = methods.map(def => {
      const hasData = Boolean(bands.series[def.id]);
      const checked = enabled.has(def.id) && hasData;
      return `<label class="nao-toggle${hasData ? "" : " is-disabled"}"><input type="checkbox" data-nao-band-method="${esc(def.id)}"${checked ? " checked" : ""}${hasData ? "" : " disabled"}><span class="nao-dot" style="background:${def.color}"></span>${esc(def.label)}</label>`;
    }).join("");

    return `<div class="nao-band-card">
      <div class="nao-band-head">
        <div>
          <h3>Band structure comparison (${esc(system.formula)})</h3>
          <p class="nao-band-meta">${kDist.length} dense k-path points · direct LibRPA band output</p>
        </div>
        <div class="nao-band-controls">
          <div class="element-mode" role="group" aria-label="Band curve type">
            ${[["gw", "GW"], ["ks", "KS"], ["both", "KS + GW"]].map(([val, label]) =>
              `<label><input type="radio" name="naoBandMode" value="${val}"${mode === val ? " checked" : ""}><span>${label}</span></label>`
            ).join("")}
          </div>
          <div class="nao-ewin-controls" role="group" aria-label="Energy window (eV)">
            <label><span>E<sub>min</sub></span><input type="number" step="0.5" data-nao-band-emin value="${yMin}" aria-label="Minimum energy (eV)"></label>
            <label><span>E<sub>max</sub></span><input type="number" step="0.5" data-nao-band-emax value="${yMax}" aria-label="Maximum energy (eV)"></label>
            <button type="button" class="text-button nao-ewin-reset" data-nao-band-ereset title="Reset energy window">Reset</button>
          </div>
        </div>
      </div>
      <div class="nao-method-toggles">${methodToggles}</div>
      <div class="chart-frame">
        <svg class="gap-scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="Band structure comparison for ${esc(system.formula)}">
          <defs><clipPath id="nao-band-clip"><rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}"/></clipPath></defs>
          ${yGrid}
          ${kTicks}
          <g clip-path="url(#nao-band-clip)">${pathsSvg}</g>
          <rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="none" class="chart-axis"/>
          <text x="16" y="${pad.top + plotH / 2}" text-anchor="middle" transform="rotate(-90 16 ${pad.top + plotH / 2})" class="chart-label">E − E_VBM (eV)</text>
        </svg>
      </div>
    </div>`;
  }

  return `<div class="nao-band-card">
    <div class="nao-band-head"><h3>Band structure figures (${esc(system.formula)})</h3></div>
    <div class="figure-grid">${figures.map(fig => `<figure><img src="${esc(fig.src)}" alt="${esc(fig.title || system.formula)}" loading="lazy"><figcaption><span>${esc(fig.caption || fig.title || "")}</span></figcaption></figure>`).join("")}</div>
  </div>`;
}

export function renderRadialSmoothnessSection(system, methods) {
  const m = system.methods || {};
  const ordered = [
    ...methods.filter(d => d.id === "gw_tzdp"),
    ...methods.filter(d => d.id === "dojo_tzdp"),
    ...methods.filter(d => d.id === "dojo_dzp"),
    ...methods.filter(d => !["gw_tzdp", "dojo_tzdp", "dojo_dzp"].includes(d.id)),
  ];
  const entries = [];
  for (const def of ordered) {
    const files = Array.isArray(m[def.id]?.files) ? m[def.id].files : [];
    for (const f of files) {
      if (f.role === "nao" && f.path && f.sha256) {
        entries.push({ def, file: f });
      }
    }
  }
  if (!entries.length) return "";
  const cards = entries.map(({ def, file }, idx) => {
    const el = file.element || system.elements?.[0] || "";
    const fname = file.name || file.path.split("/").pop();
    return `<div class="radial-view" data-element="${esc(el)}">
      <details class="radial-file" ${idx === 0 ? "open" : ""} data-radial-path="${esc(file.path)}" data-radial-sha="${esc(file.sha256)}">
        <summary><span class="nao-dot" style="background:${def.color}"></span><strong>${esc(def.label)}</strong> · ${esc(el)} · <code>${esc(fname)}</code></summary>
        <div class="radial-content">
          <button type="button" class="text-button" data-radial-load>Load verified radial plots</button>
          <p class="radial-status" role="status">Click to inspect R(r), finite-difference dR/dr, and cutoff-tail smoothness.</p>
        </div>
      </details>
    </div>`;
  }).join("");

  return `<section class="nao-sub-section nao-radial-section" aria-labelledby="nao-radial-title">
    <div class="nao-sub-head">
      <h3 id="nao-radial-title">NAO radial wavefunctions &amp; smoothness</h3>
      <p>Original stored <code>.orb</code> mesh samples without smoothing or renormalization. Switch between <em>Original R(r)</em>, <em>Finite-difference dR/dr</em>, and <em>Cutoff-tail zoom</em> (last 20% of radius) to inspect orbital smoothness.</p>
    </div>
    ${cards}
  </section>`;
}

export function renderArchivedFilesSection(system, methods) {
  const m = system.methods || {};
  const groups = methods
    .map(def => ({ def, entry: m[def.id], files: Array.isArray(m[def.id]?.files) ? m[def.id].files : [] }))
    .filter(g => g.files.length > 0);
  if (!groups.length) return "";
  const archiveNote = methods.find(d => d.archive_note)?.archive_note || "";

  const panels = groups.map(({ def, entry, files }) => `
    <details class="nao-method-files" open>
      <summary>
        <span class="nao-dot" style="background:${def.color}"></span>
        <strong>${esc(def.label)}</strong>
        ${entry?.basis_spec ? `<code>${esc(entry.basis_spec)}</code>` : ""}
        ${entry?.basis_family ? `<span class="nao-basis-family">${esc(entry.basis_family)}</span>` : ""}
        <span class="nao-file-count">${files.length} file${files.length === 1 ? "" : "s"}</span>
      </summary>
      <div class="nao-method-files-body">
        ${renderFiles(files)}
      </div>
    </details>
  `).join("");

  return `<section class="nao-sub-section nao-files-section" aria-labelledby="nao-files-title">
    <div class="nao-sub-head">
      <h3 id="nao-files-title">Archived inputs, orbitals &amp; outputs</h3>
      <p>Sanitized ABACUS / LibRPA inputs, numerical atomic orbitals (<code>.orb</code>), and quasiparticle / band outputs — preview read-only in browser or download directly.</p>
      ${archiveNote ? `<p class="nao-archive-note">${esc(archiveNote)}</p>` : ""}
    </div>
    <div class="nao-files-groups">${panels}</div>
  </section>`;
}

function renderSystemPanel(system, index, targetEv, uiState) {
  const methods = index.methods;
  const m = system.methods || {};
  const refGap = isVerifiedMethod(m.delta_st) ? m.delta_st.gw_gap_gamma : null;
  const status = systemStatus(system, methods);

  const rows = methods.map(def => {
    const entry = m[def.id];
    const verified = isVerifiedMethod(entry);
    const diff = verified && Number.isFinite(refGap) && def.id !== "delta_st" ? entry.gw_gap_gamma - refGap : null;
    const diffHtml = def.id === "delta_st"
      ? '<span class="nao-ref-pill">Reference</span>'
      : Number.isFinite(diff)
        ? `<span class="nao-err-pill ${errorClass(diff, targetEv)}">${fmtSignedEv(diff)} eV</span>`
        : '<span class="not-reported">—</span>';
    return `<tr class="${def.id === "gw_tzdp" ? "nao-row-target" : ""}">
      <th scope="row"><span class="nao-dot" style="background:${def.color}"></span><strong>${esc(def.label)}</strong></th>
      <td>${entry?.basis_spec ? `<code>${esc(entry.basis_spec)}</code>` : '<span class="not-reported">—</span>'}${entry?.basis_family ? `<span class="nao-basis-family">${esc(entry.basis_family)}</span>` : ""}</td>
      <td class="numeric">${fmtEv(entry?.ks_gap_gamma)}</td>
      <td class="numeric">${fmtEv(entry?.ks_gap_fund)}</td>
      <td class="numeric gw-value">${fmtEv(entry?.gw_gap_gamma)}</td>
      <td class="numeric">${diffHtml}</td>
      <td class="numeric">${fmtEv(entry?.gw_gap_fund)}</td>
      <td>${verified ? statusBadge("verified") : statusBadge("in_progress")}</td>
    </tr>`;
  }).join("");

  return `<section class="nao-system-panel" aria-labelledby="nao-sys-title">
    <div class="nao-sys-header">
      <div>
        <div class="detail-tags">
          ${statusBadge(status)}
          <span class="dimension-tag">${esc(system.k_mesh || "8×8×8")}</span>
          <span class="type-tag">${esc(system.structure || "")}</span>
          <span class="type-tag">${esc(system.pseudopotential || "PseudoDojo PBE")}</span>
        </div>
        <h2 id="nao-sys-title">${formatFormula(system.formula)} <small>${esc(system.name || "")}</small></h2>
        ${system.notes ? `<p class="nao-sys-note">${esc(system.notes)}</p>` : ""}
        ${system.setup_note ? `<p class="nao-sys-setup">${esc(system.setup_note)}</p>` : ""}
      </div>
    </div>
    <div class="nao-compare-wrap">
      <div class="table-wrap" tabindex="0" role="region" aria-label="Method comparison table">
        <table class="catalog-table nao-compare-table">
          <thead>
            <tr>
              <th scope="col">Method</th>
              <th scope="col">Basis / setup</th>
              <th scope="col" class="numeric">KS gap Γ (eV)</th>
              <th scope="col" class="numeric">KS gap fund (eV)</th>
              <th scope="col" class="numeric">GW gap Γ (eV)</th>
              <th scope="col" class="numeric">GW gap − Δ-ST</th>
              <th scope="col" class="numeric">GW gap fund (eV)</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
    <div class="nao-visuals-grid">
      ${renderGapBarChart(system, methods, targetEv)}
      ${renderBandComparison(system, methods, uiState)}
    </div>
    ${renderRadialSmoothnessSection(system, methods)}
    ${renderArchivedFilesSection(system, methods)}
  </section>`;
}

function renderPendingElementPanel(symbol) {
  const el = ELEMENT_BY_SYMBOL.get(symbol);
  if (!el) return "";
  return `<section class="nao-system-panel nao-pending-panel">
    <div class="nao-sys-header">
      <div>
        <div class="detail-tags">${statusBadge("pending")}<span class="type-tag">Z = ${el.z}</span></div>
        <h2>${esc(el.name)} (${esc(el.symbol)})</h2>
        <p class="nao-sys-note">No verified NAO benchmark system has been published for ${esc(el.name)} yet. Only converged k=8×8×8 results verified against Full Δ-ST are added to this table.</p>
      </div>
    </div>
  </section>`;
}

function renderAllSystemsTable(index, activeSystemId, targetEv) {
  const methods = index.methods;
  const labelOf = id => esc(methods.find(d => d.id === id)?.label || id);
  const targetLabel = esc(index.targetMethod.label);
  const refShort = esc(index.referenceMethod.short_label);
  const rows = index.systems.map(sys => {
    const m = sys.methods || {};
    const status = systemStatus(sys, methods);
    const ref = isVerifiedMethod(m[index.referenceMethod.id]) ? m[index.referenceMethod.id].gw_gap_gamma : null;
    const targetGap = isVerifiedMethod(m[index.targetMethod.id]) ? m[index.targetMethod.id].gw_gap_gamma : null;
    const diff = Number.isFinite(ref) && Number.isFinite(targetGap) ? targetGap - ref : null;
    return `<tr class="material-row${sys.id === activeSystemId ? " nao-row-active" : ""}" data-nao-system="${esc(sys.id)}">
      <th scope="row"><strong class="material-link">${formatFormula(sys.formula)}</strong><span class="table-description">${esc(sys.structure || "")}</span></th>
      <td>${(sys.elements || []).map(el => `<span class="element-chip">${esc(el)}</span>`).join(" ")}</td>
      <td class="numeric">${fmtEv(m.dojo_dzp?.ks_gap_gamma ?? m.delta_st?.ks_gap_gamma)}</td>
      <td class="numeric gw-value">${fmtEv(m.delta_st?.gw_gap_gamma)}</td>
      <td class="numeric">${fmtEv(m.dojo_dzp?.gw_gap_gamma)}</td>
      <td class="numeric">${fmtEv(m.dojo_tzdp?.gw_gap_gamma)}</td>
      <td class="numeric gw-value">${fmtEv(m[index.targetMethod.id]?.gw_gap_gamma)}</td>
      <td class="numeric">${Number.isFinite(diff) ? `<span class="nao-err-pill ${errorClass(diff, targetEv)}">${fmtSignedEv(diff)} eV</span>` : '<span class="not-reported">—</span>'}</td>
      <td>${statusBadge(status)}</td>
    </tr>`;
  }).join("");

  return `<section class="nao-overview-section" aria-labelledby="nao-overview-title">
    <div class="catalog-toolbar">
      <div>
        <h2 id="nao-overview-title">Benchmark systems</h2>
        <p>Click any row or periodic-table element to inspect KS/GW gaps and band structures. Separate from the main materials library.</p>
      </div>
    </div>
    <div class="catalog">
      <div class="table-wrap" tabindex="0" role="region" aria-label="NAO benchmark systems">
        <table class="catalog-table nao-overview-table">
          <thead>
            <tr>
              <th scope="col">System</th>
              <th scope="col">Elements</th>
              <th scope="col" class="numeric">KS Γ (eV)</th>
              <th scope="col" class="numeric">${labelOf("delta_st")} (eV)</th>
              <th scope="col" class="numeric">${labelOf("dojo_dzp")} (eV)</th>
              <th scope="col" class="numeric">${labelOf("dojo_tzdp")} (eV)</th>
              <th scope="col" class="numeric">${targetLabel} (eV)</th>
              <th scope="col" class="numeric">${targetLabel} − ${refShort}</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  </section>`;
}

export function renderNaoBenchmark(data, uiState = {}) {
  const index = buildBenchmarkIndex(data);
  const targetEv = Number.isFinite(data?.target_accuracy_ev) ? data.target_accuracy_ev : 0.1;
  const s = index.stats;
  const names = index.methods.map(d => `<strong>${esc(d.label)}</strong>`);
  const methodPhrase = names.length > 1
    ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
    : (names[0] || "");
  const targetLabel = esc(index.targetMethod.label);
  const refShort = esc(index.referenceMethod.short_label);

  // Determine active element and active system
  let activeSystem = index.systems.find(sys => sys.id === uiState.systemId) || null;
  let selectedElement = uiState.element || null;
  if (!activeSystem && selectedElement) {
    const linked = index.byElement.get(selectedElement) || [];
    activeSystem = linked[0] || null;
  }
  if (!activeSystem && !selectedElement && index.systems.length) {
    activeSystem = index.systems[0];
    selectedElement = activeSystem.elements?.[0] || null;
  }

  const systemPills = index.systems.map(sys => {
    const st = systemStatus(sys, index.methods);
    const active = activeSystem && activeSystem.id === sys.id;
    return `<button type="button" class="nao-sys-pill nao-sys-pill-${st}${active ? " is-active" : ""}" data-nao-system="${esc(sys.id)}" aria-pressed="${active}">${formatFormula(sys.formula)}</button>`;
  }).join("");

  const detailHtml = activeSystem
    ? renderSystemPanel(activeSystem, index, targetEv, uiState)
    : selectedElement
      ? renderPendingElementPanel(selectedElement)
      : "";

  return `
    <div class="explorer-hero nao-hero">
      <div class="intro-text">
        <p class="kicker">NAO BENCHMARK · PERIODIC TABLE</p>
        <h1 id="nao-benchmark-title">GW-ready NAO basis benchmark.</h1>
        <p>Periodic-table benchmark comparing ${methodPhrase} on Kohn–Sham gaps, G<sub>0</sub>W<sub>0</sub> gaps, and band structures — maintained independently from the main materials library, publishing verified results only.</p>
      </div>
      <div class="stats" aria-label="NAO benchmark progress">
        <div><strong>${s.verifiedElements}<small>/${s.totalElements}</small></strong><span>Verified elements</span></div>
        <div><strong>${s.inProgressElements}</strong><span>In progress</span></div>
        <div><strong>${s.totalSystems}</strong><span>Benchmark systems</span></div>
        <div><strong>${Number.isFinite(s.targetMae) ? `${s.targetMae.toFixed(2)} eV` : "—"}</strong><span>${targetLabel} MAE vs ${refShort}</span></div>
      </div>
    </div>

    <section class="nao-ptable-card" aria-labelledby="nao-ptable-heading">
      <div class="nao-ptable-header">
        <div>
          <h2 id="nao-ptable-heading">Periodic table coverage</h2>
          <p class="ptable-hint">Select any element to inspect its benchmark system. Updated as converged k=8×8×8 calculations pass verification.</p>
        </div>
        <ul class="nao-legend" aria-label="Coverage legend">
          <li><span class="nao-legend-box nao-pt-verified"></span>Verified (all ${index.methods.length} methods)</li>
          <li><span class="nao-legend-box nao-pt-in_progress"></span>In progress (partial k=8×8×8)</li>
          <li><span class="nao-legend-box nao-pt-pending"></span>Pending</li>
        </ul>
      </div>
      <div class="ptable-wrap">${renderBenchmarkPeriodicTable(index, selectedElement)}</div>
      <div class="nao-quick-bar">
        <span>Active systems:</span>
        <div class="nao-quick-pills">${systemPills}</div>
        ${data?.updated_at ? `<span class="nao-updated">Updated ${esc(data.updated_at)}</span>` : ""}
      </div>
    </section>

    ${detailHtml}
    ${renderAllSystemsTable(index, activeSystem?.id || null, targetEv)}
  `;
}

export function installNaoBenchmark(container, { getData, getState, onChange }) {
  container.addEventListener("click", event => {
    const elBtn = event.target.closest("[data-nao-element]");
    if (elBtn) {
      const symbol = elBtn.dataset.naoElement;
      const data = getData();
      const index = buildBenchmarkIndex(data);
      const linked = index.byElement.get(symbol) || [];
      onChange({ element: symbol, systemId: linked[0]?.id || null, bandEmin: null, bandEmax: null });
      return;
    }
    const resetBtn = event.target.closest("[data-nao-band-ereset]");
    if (resetBtn) {
      onChange({ bandEmin: null, bandEmax: null });
      return;
    }
    const sysTarget = event.target.closest("[data-nao-system]");
    if (sysTarget) {
      const sysId = sysTarget.dataset.naoSystem;
      const data = getData();
      const sys = (data?.systems || []).find(s => s.id === sysId);
      onChange({ systemId: sysId, element: sys?.elements?.[0] || null, bandEmin: null, bandEmax: null });
    }
  });

  container.addEventListener("change", event => {
    if (event.target.name === "naoBandMode") {
      onChange({ bandMode: event.target.value });
      return;
    }
    if (event.target.matches("[data-nao-band-emin]")) {
      const v = Number.parseFloat(event.target.value);
      if (Number.isFinite(v)) onChange({ bandEmin: v });
      return;
    }
    if (event.target.matches("[data-nao-band-emax]")) {
      const v = Number.parseFloat(event.target.value);
      if (Number.isFinite(v)) onChange({ bandEmax: v });
      return;
    }
    const methodBox = event.target.closest("[data-nao-band-method]");
    if (methodBox) {
      const st = getState();
      const next = new Set(st.bandMethods || DEFAULT_METHODS.map(m => m.id));
      const id = methodBox.dataset.naoBandMethod;
      if (methodBox.checked) next.add(id);
      else next.delete(id);
      onChange({ bandMethods: next });
    }
  });
}
