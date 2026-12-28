// "Why do these calculations of the same material disagree?" The catalog now
// publishes the physics/numerics each archived control file actually declares
// (calculation_setup). This module turns those declarations into a small matrix
// that shows only the settings that differ, plus the important settings that
// are shared. Everything is derived from published data: adding a new upload
// with a different input parameter needs no change here.
import { esc, primaryResult, structureFingerprint } from "./records.mjs";

const FUNCTIONALS = {
  pbe: "PBE", pbe0: "PBE0", hse: "HSE06", hse06: "HSE06", hse03: "HSE03",
  lda: "LDA", gga: "GGA", pbesol: "PBEsol", scan: "SCAN", "pw-lda": "LDA",
};
const TASKS = {
  qsgw: "QSGW", g0w0: "G0W0", gw: "G0W0", evgw: "evGW", rpa: "RPA",
  bse: "BSE", scf: "SCF", delta_sternheimer: "Delta-ST",
};
const TRUE_TOKENS = new Set(["t", "true", "1", "yes", ".true."]);
const FALSE_TOKENS = new Set(["f", "false", "0", "no", ".false."]);

// Raw declaration keys already explained by a curated dimension; the rest are
// still diffed and listed under "Other differing input parameters".
const CURATED_KEYS = new Set([
  "dft_functional", "xc", "task", "qsgw_update_hartree", "qsgw_max_iter",
  "qsgw_min_iter", "ecutwfc", "nspin", "lspinorb", "use_soc", "nbands",
]);
const PARAMETER_LABELS = {
  exx_abfs_mode: "Auxiliary basis mode",
  exx_otf_eps_cut: "OTF ABF threshold",
  exx_hybrid_step: "EXX hybrid step",
  ks_solver: "KS solver",
  scf_thr: "SCF threshold",
  basis_type: "Basis type",
  nfreq: "Imaginary-frequency grids",
  n_params_anacon: "Analytic-continuation parameters",
  option_dielect_func: "Dielectric function option",
  use_soc: "SOC switch",
  use_2d_dielectric: "2D dielectric",
  use_shrink_abfs: "ABF shrinking",
  use_fullcoul_eps: "Full Coulomb in epsilon",
  qsgw_vxc_basis: "QSGW Vxc basis",
  qsgw_mixing_beta: "QSGW mixing beta",
  qsgw_convergence_tolerance_ev: "QSGW convergence tolerance (eV)",
  qsgw_output_qp: "Native band-k QP output",
};
const parameterLabel = key => PARAMETER_LABELS[key]
  || key.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());

const setup = record => (record && typeof record.calculation_setup === "object" && record.calculation_setup) || {};
const text = value => Array.isArray(value) ? value.join(" / ") : (value == null || value === "" ? null : String(value));
const declared = (record, ...keys) => {
  for (const key of keys) {
    const value = text(setup(record)[key]);
    if (value !== null) return value;
  }
  return null;
};
const normative = (value, names) => {
  if (value === null) return null;
  return names[String(value).toLowerCase()] || String(value).toUpperCase();
};

export function startingPoint(record) {
  const token = declared(record, "dft_functional", "xc");
  if (token) return normative(token, FUNCTIONALS);
  if (text(record?.functional)) return normative(record.functional, FUNCTIONALS);
  const ks = (record?.properties || []).find(p => p?.key === "band_gap" && p?.method && /^(PBE|PBE0|HSE06?|LDA|SCAN|EXX)$/i.test(p.method));
  return ks ? normative(ks.method, FUNCTIONALS) : null;
}

const DIMENSIONS = [
  {
    key: "headline", label: "Reported result", priority: 0, kind: "result",
    hint: "Value of this record's declared observable",
    value: r => {
      const summary = r?.summary || {};
      return typeof summary.value === "number" && Number.isFinite(summary.value)
        ? `${summary.value.toFixed(5)} ${summary.unit || ""}`.trim() : null;
    },
  },
  {
    key: "starting_point", label: "Starting point (XC)", priority: 1, kind: "setting",
    hint: "Mean-field functional the GW run starts from",
    value: r => startingPoint(r),
  },
  {
    key: "gw_scheme", label: "GW scheme", priority: 2,
    hint: "Self-consistency level of the many-body step",
    value: r => normative(declared(r, "task") || text(r?.workflow?.task) || text(r?.record_type), TASKS),
  },
  {
    key: "hartree", label: "Hartree iteration", priority: 3,
    hint: "Whether the Hartree potential is updated during QSGW cycles",
    value: r => {
      const flag = declared(r, "qsgw_update_hartree");
      if (flag === null) return null;
      const token = flag.toLowerCase();
      if (TRUE_TOKENS.has(token)) return "Iterated (Hartree updated)";
      if (FALSE_TOKENS.has(token)) return "Not iterated (Hartree fixed)";
      return flag;
    },
  },
  {
    key: "iterations", label: "QSGW iterations", priority: 4,
    hint: "Completed self-consistency cycles",
    value: r => {
      const done = r?.workflow?.qsgw_iterations_completed;
      const requested = declared(r, "qsgw_max_iter") || r?.workflow?.qsgw_max_iter_requested;
      const value = Number.isInteger(done) ? done : requested;
      return value == null ? null : `${value} cycles`;
    },
  },
  {
    key: "spin", label: "Spin / SOC", priority: 5,
    hint: "Spin channel and spin-orbit settings",
    value: r => {
      const nspin = declared(r, "nspin");
      const soc = r?.spin_orbit === true || TRUE_TOKENS.has(String(declared(r, "use_soc", "lspinorb") || "").toLowerCase());
      const spin = r?.spin_polarized === true || nspin === "2" ? "Collinear spin (2 channels)" : nspin ? `nspin ${nspin}` : "Unpolarized";
      return `${spin}${soc ? " + SOC" : ", no SOC"}`;
    },
  },
  {
    key: "k_mesh", label: "k-mesh", priority: 6,
    value: r => {
      const grid = r?.computational_scale?.k_grid;
      return Array.isArray(grid) && grid.length === 3 ? grid.join("×") : null;
    },
  },
  {
    key: "cutoff", label: "Plane-wave cutoff", priority: 7,
    value: r => {
      const ecut = declared(r, "ecutwfc");
      return ecut && /^[\d.]+$/.test(ecut) ? `${ecut} Ry` : ecut;
    },
  },
  {
    key: "basis", label: "Pseudopotential / NAO", priority: 8,
    value: r => {
      const parts = (r?.species || []).map(s => s?.asset_aliases?.pp || s?.set_id).filter(Boolean);
      return parts.length ? parts.join(" + ") : null;
    },
  },
  {
    key: "aux_basis", label: "Auxiliary basis", priority: 9,
    value: r => {
      const mode = r?.auxiliary_basis?.mode || declared(r, "exx_abfs_mode");
      return mode ? mode.replace(/_/g, " ") : null;
    },
  },
  {
    key: "software", label: "LibRPA build", priority: 10,
    value: r => {
      const sha = r?.software?.librpa?.executable_sha256 || r?.software?.abacus?.executable_sha256;
      return typeof sha === "string" && sha.length >= 8 ? sha.slice(0, 8) : null;
    },
  },
  {
    key: "result", label: "Primary result (catalog)", priority: 11, kind: "result",
    hint: "Value shown in the explorer and the result table below",
    value: r => {
      const p = primaryResult(r);
      return p && typeof p.value === "number" ? `${p.value.toFixed(5)} ${p.unit || ""}`.trim() : null;
    },
  },
];

const differs = values => new Set(values.map(v => v ?? "—")).size > 1;
const shortId = id => String(id || "").replace(/-\d{8}$/, "").slice(0, 28);

function columnLabels(records) {
  const points = records.map(startingPoint);
  const labels = records.map((record, index) => {
    const point = points[index];
    const unique = point && points.filter(p => p === point).length === 1;
    return unique ? point : shortId(record.id);
  });
  // Two runs can share both a starting point and a short id (only a date
  // suffix differs); fall back to the full record id so columns stay distinct.
  return labels.map((label, index) => labels.filter(l => l === label).length > 1 ? records[index].id : label);
}

/** Pure comparison used by the detail page and by regression tests. */
export function compareCalculationSetups(records, { limit = 8 } = {}) {
  const all = (records || []).filter(Boolean);
  if (!all.length) return null;
  const shown = all.slice(0, limit);
  const labels = columnLabels(shown);
  const fingerprints = all.map(structureFingerprint);
  const known = fingerprints.filter(Boolean);
  const sameStructure = known.length === all.length && known.length > 0 && new Set(known).size === 1;
  const structureDifferent = known.length === all.length && known.length > 0 && new Set(known).size > 1;

  const rows = DIMENSIONS.map(d => ({
    key: d.key, label: d.label, hint: d.hint || "", priority: d.priority,
    kind: d.kind || "setting",
    values: shown.map(r => d.value(r)),
  })).map(row => ({ ...row, differs: differs(row.values) }));
  const mainDiffs = rows.filter(r => r.differs && r.values.some(v => v !== null));
  const held = rows.filter(r => !r.differs && r.values.every(v => v !== null) && r.kind !== "result")
    .sort((a, b) => a.priority - b.priority);

  const keys = [...new Set(all.flatMap(r => Object.keys(setup(r))))].filter(k => !CURATED_KEYS.has(k)).sort();
  const otherDiffs = keys.map(key => ({
    key, label: parameterLabel(key),
    values: shown.map(r => text(setup(r)[key])),
  })).filter(row => differs(row.values) && row.values.some(v => v !== null));

  return {
    columns: shown.map((record, index) => ({ id: record.id, label: labels[index], current: index === 0 })),
    hiddenColumns: all.length - shown.length,
    runCount: all.length,
    sameStructure,
    structureDifferent,
    fingerprint: sameStructure ? known[0] : null,
    mainDiffs,
    held,
    otherDiffs,
  };
}

const valueCell = (value, current) => `<td${current ? ' class="setup-current"' : ""}>${value === null ? '<span class="setup-unknown">not declared</span>' : esc(value)}</td>`;
const rowsHtml = rows => rows.map(row => `<tr class="setup-diff-row"><th scope="row">${esc(row.label)}${row.hint ? `<span class="setup-hint">${esc(row.hint)}</span>` : ""}</th>${row.values.map((value, index) => valueCell(value, index === 0)).join("")}</tr>`).join("");

/** Rendered "what differs" panel, shown above the existing gap comparison. */
export function renderSetupComparison(records, options = {}) {
  const data = compareCalculationSetups(records, options);
  if (!data || (!data.mainDiffs.length && !data.otherDiffs.length)) return "";
  const head = `<tr><th scope="col">Setting</th>${data.columns.map(c => `<th scope="col"${c.current ? ' class="setup-current"' : ""}>${esc(c.label)}${c.current ? '<span class="setup-this">this page</span>' : ""}</th>`).join("")}</tr>`;
  const structureVerdict = data.sameStructure
    ? `<span class="setup-badge setup-badge-same">Same structure</span> all ${data.runCount} runs share fingerprint <code>${esc(data.fingerprint.slice(0, 12))}…</code>.`
    : data.structureDifferent
      ? '<span class="setup-badge setup-badge-different">Different structures</span> these runs do not share a structure fingerprint.'
      : '<span class="setup-badge">Structure</span> not all runs have a verified structure fingerprint.';
  const diffNames = data.mainDiffs.filter(r => r.kind === "setting").map(r => r.label.toLowerCase());
  const extra = data.otherDiffs.length
    ? `, plus ${data.otherDiffs.length} other input parameter${data.otherDiffs.length > 1 ? "s" : ""}` : "";
  const verdict = diffNames.length
    ? `<strong>What differs:</strong> ${esc(diffNames.join(", "))}${extra}.`
    : `<strong>No declared setting differs</strong>${data.otherDiffs.length ? ` except ${data.otherDiffs.length} input parameter${data.otherDiffs.length > 1 ? "s" : ""} listed below` : ""}.`;
  const held = data.held.length
    ? `<p class="setup-held"><strong>Identical in all runs:</strong> ${data.held.slice(0, 8).map(r => `${esc(r.label.toLowerCase())} ${esc(r.values[0])}`).join(" · ")}${data.held.length > 8 ? ` · +${data.held.length - 8} more` : ""}</p>`
    : "";
  const other = data.otherDiffs.length
    ? `<details class="setup-other"><summary>Other differing input parameters (${data.otherDiffs.length})</summary><div class="compare-panel"><table class="setup-diff-table"><caption class="sr-only">Declared input parameters that differ</caption><thead>${head}</thead><tbody>${rowsHtml(data.otherDiffs)}</tbody></table></div></details>`
    : "";
  const hidden = data.hiddenColumns > 0
    ? `<p class="setup-note">Matrix shows ${data.columns.length} of ${data.runCount} runs; all runs remain in the result table below.</p>` : "";
  return `<div class="setup-compare"><p class="setup-verdict">${structureVerdict} ${verdict}</p><div class="compare-panel"><table class="setup-diff-table"><caption class="sr-only">Main differences between related calculations</caption><thead>${head}</thead><tbody>${rowsHtml(data.mainDiffs)}</tbody></table></div>${held}${other}${hidden}<p class="setup-note">Differences come from parameters explicitly declared in the archived control files; full inputs are linked in the Inputs &amp; files section.</p></div>`;
}
