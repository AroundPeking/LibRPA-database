// "Why do these calculations of the same material disagree?" The catalog
// publishes the physics each archived control file declares
// (calculation_setup) plus settings recoverable from published metadata
// (calculation_setup_derived). This module turns them into a small matrix that
// names physical quantities, shows only comparable differences, and keeps
// archival gaps out of the physics verdict. Nothing is material-specific:
// a new upload with different settings needs no change here.
import { esc, bandGap, structureFingerprint } from "./records.mjs";

const FUNCTIONALS = {
  pbe: "PBE", pbe0: "PBE0", hse: "HSE06", hse06: "HSE06", hse03: "HSE03",
  lda: "LDA", gga: "GGA", pbesol: "PBEsol", scan: "SCAN", "pw-lda": "LDA",
};
const TASKS = {
  qsgw: "Self-consistent QSGW", g0w0: "One-shot G0W0", gw: "One-shot G0W0",
  g0w0_band: "One-shot G0W0", gw_band: "One-shot G0W0", exx_band: "EXX band step",
  evgw: "Eigenvalue self-consistent GW", rpa: "RPA", bse: "BSE", scf: "SCF",
  delta_sternheimer: "Delta-Sternheimer response",
};
const TRUE_TOKENS = new Set(["t", "true", "1", "yes", ".true."]);
const FALSE_TOKENS = new Set(["f", "false", "0", "no", ".false."]);

// Declaration keys already explained by a physical dimension; the rest are
// still diffed under "Other differing physics parameters".
const CURATED_KEYS = new Set([
  "dft_functional", "xc", "task", "qsgw_update_hartree", "qsgw_max_iter",
  "qsgw_min_iter", "qsgw_iterations_completed", "ecutwfc", "nspin", "lspinorb",
  "use_soc", "nbands", "k_mesh", "aux_basis_mode", "pseudopotentials",
]);
// Physical names, not raw input-file tokens.
const PARAMETER_LABELS = {
  exx_abfs_mode: "Auxiliary-basis construction",
  exx_otf_eps_cut: "On-the-fly ABF threshold",
  exx_otf_lcap: "On-the-fly ABF angular cutoff",
  n_aux: "Auxiliary basis functions",
  exx_hybrid_step: "Hybrid EXX update interval",
  ks_solver: "Kohn–Sham diagonalization solver",
  scf_thr: "SCF convergence threshold",
  basis_type: "Orbital representation",
  nfreq: "Imaginary-frequency grid points",
  n_params_anacon: "Analytic-continuation fit parameters",
  option_dielect_func: "Dielectric-function option",
  use_2d_dielectric: "2D Coulomb truncation",
  use_shrink_abfs: "Auxiliary-basis shrinking",
  use_fullcoul_eps: "Full Coulomb in dielectric",
  qsgw_vxc_basis: "QSGW exchange-correlation basis",
  qsgw_mixing_beta: "QSGW self-energy mixing",
  qsgw_convergence_tolerance_ev: "QSGW convergence tolerance (eV)",
  qsgw_output_qp: "Native band-k QP output",
};
const PROVENANCE_KEYS = new Set(["abacus_commit", "librpa_git_hash"]);
const DERIVED_NOTE = "Recovered from published record metadata or archived provenance, not from a control-file declaration";
const MISSING_NOTE = "This setting was not retained in the archived inputs; it does not mean the parameter was absent";

const parameterLabel = key => PARAMETER_LABELS[key]
  || key.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());

const declaredSetup = r => (r && typeof r.calculation_setup === "object" && r.calculation_setup) || {};
const derivedSetup = r => (r && typeof r.calculation_setup_derived === "object" && r.calculation_setup_derived) || {};
const setupOf = r => ({ ...derivedSetup(r), ...declaredSetup(r) });
const text = value => Array.isArray(value) ? value.join(" / ") : (value == null || value === "" ? null : String(value));
const declared = (record, ...keys) => {
  const setup = setupOf(record);
  for (const key of keys) {
    const value = text(setup[key]);
    if (value !== null) return value;
  }
  return null;
};
const normative = (value, names) => {
  if (value === null) return null;
  return names[String(value).toLowerCase()] || String(value).toUpperCase();
};
const physicalFlag = value => {
  if (value === null) return null;
  const token = String(value).toLowerCase();
  if (TRUE_TOKENS.has(token)) return "yes";
  if (FALSE_TOKENS.has(token)) return "no";
  return String(value);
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
    key: "headline", label: "Final GW gap (reported)", priority: 0, kind: "result",
    hint: "Quasiparticle gap this record reports — the GW result",
    value: r => {
      const summary = r?.summary || {};
      return typeof summary.value === "number" && Number.isFinite(summary.value)
        ? `${summary.value.toFixed(5)} ${summary.unit || ""}`.trim() : null;
    },
  },
  {
    key: "starting_gap", label: "Starting-point KS gap (DFT)", priority: 0.5, kind: "result",
    hint: "Kohn–Sham gap of the mean-field starting point; not a GW result",
    value: r => {
      const gap = bandGap(r, "DFT");
      return typeof gap === "number" && Number.isFinite(gap) ? `${gap.toFixed(5)} eV` : null;
    },
  },
  {
    key: "starting_point", label: "Mean-field starting point", priority: 1, kind: "setting",
    hint: "Exchange–correlation functional that generates the Kohn–Sham input",
    keys: ["dft_functional", "xc"], value: r => startingPoint(r),
  },
  {
    key: "gw_scheme", label: "GW self-consistency", priority: 2, kind: "setting",
    hint: "How the self-energy is built: one-shot G0W0 or self-consistent QSGW",
    keys: ["task"],
    value: r => normative(declared(r, "task") || text(r?.workflow?.task) || text(r?.record_type), TASKS),
  },
  {
    key: "hartree", label: "Hartree potential in QSGW", priority: 3, kind: "setting",
    hint: "Whether the Hartree potential is rebuilt at every QSGW cycle",
    keys: ["qsgw_update_hartree"],
    value: r => {
      const flag = declared(r, "qsgw_update_hartree");
      if (flag === null) return null;
      const token = flag.toLowerCase();
      if (TRUE_TOKENS.has(token)) return "Iterated (updated each cycle)";
      if (FALSE_TOKENS.has(token)) return "Fixed (not iterated)";
      return flag;
    },
  },
  {
    key: "iterations", label: "Self-consistency cycles", priority: 4, kind: "setting",
    hint: "Number of QSGW cycles actually completed",
    keys: ["qsgw_iterations_completed", "qsgw_max_iter"],
    value: r => {
      const done = r?.workflow?.qsgw_iterations_completed;
      const requested = declared(r, "qsgw_iterations_completed", "qsgw_max_iter") || r?.workflow?.qsgw_max_iter_requested;
      const value = Number.isInteger(done) ? done : requested;
      return value == null ? null : `${value} cycles`;
    },
  },
  {
    key: "spin", label: "Spin channels & SOC", priority: 5, kind: "setting",
    hint: "Spin treatment and spin–orbit coupling",
    keys: ["nspin", "use_soc", "lspinorb"],
    value: r => {
      const nspin = declared(r, "nspin");
      const soc = r?.spin_orbit === true || TRUE_TOKENS.has(String(declared(r, "use_soc", "lspinorb") || "").toLowerCase());
      const spin = r?.spin_polarized === true || nspin === "2" ? "Collinear spin (2 channels)" : nspin ? `nspin ${nspin}` : "Unpolarized";
      return `${spin}${soc ? " + SOC" : ", no SOC"}`;
    },
  },
  {
    key: "k_mesh", label: "Brillouin-zone k-mesh", priority: 6, kind: "setting",
    hint: "k-point grid used for the SCF and GW run",
    keys: ["k_mesh"],
    value: r => {
      const value = declared(r, "k_mesh");
      if (value) return value;
      const grid = r?.computational_scale?.k_grid;
      return Array.isArray(grid) && grid.length === 3 ? grid.join("×") : null;
    },
  },
  {
    key: "cutoff", label: "Plane-wave cutoff energy", priority: 7, kind: "setting",
    hint: "Kinetic-energy cutoff of the plane-wave expansion",
    keys: ["ecutwfc"],
    value: r => {
      const ecut = declared(r, "ecutwfc");
      return ecut && /^[\d.]+$/.test(ecut) ? `${ecut} Ry` : ecut;
    },
  },
  {
    key: "basis", label: "Pseudopotential & atomic orbitals", priority: 8, kind: "setting",
    hint: "Pseudopotentials and numerical atomic orbitals used",
    keys: ["pseudopotentials"],
    value: r => {
      const parts = (r?.species || []).map(s => s?.asset_aliases?.pp || s?.set_id).filter(Boolean);
      return parts.length ? parts.join(" + ") : declared(r, "pseudopotentials");
    },
  },
  {
    key: "aux_basis", label: "Auxiliary basis (RI/ABF)", priority: 9, kind: "setting",
    hint: "Resolution-of-the-identity basis used for exact exchange and response",
    keys: ["exx_abfs_mode", "aux_basis_mode"],
    value: r => {
      const mode = r?.auxiliary_basis?.mode || declared(r, "exx_abfs_mode", "aux_basis_mode");
      return mode ? mode.replace(/_/g, " ") : null;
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

const numericValues = row => (row?.values || [])
  .map(v => typeof v === "string" && /eV\s*$/.test(v) ? Number.parseFloat(v) : null)
  .filter(v => v !== null && Number.isFinite(v));
const spread = row => {
  const values = numericValues(row);
  return values.length >= 2 ? Math.max(...values) - Math.min(...values) : null;
};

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
  const derivedKeys = new Set(all.flatMap(r => Object.keys(derivedSetup(r))));
  const isDerived = row => (row.keys || [row.key]).some(key => derivedKeys.has(key));

  // A GW/quasiparticle headline is named as such; other record types keep the
  // generic "reported result" wording instead of claiming a GW gap.
  const headlineIsGw = shown.every(r => typeof r?.summary?.value !== "number"
    || /\b(?:GW|G0W0|QSGW|quasiparticle)\b/i.test(String(r?.summary?.observable || "")));
  const rows = DIMENSIONS.map(d => ({
    key: d.key, label: d.label, hint: d.hint || "", priority: d.priority,
    kind: d.kind || "setting", keys: d.keys || [d.key],
    values: shown.map(r => d.value(r)),
  })).map(row => ({ ...row, differs: differs(row.values), derived: isDerived(row) }));
  if (!headlineIsGw) {
    const headline = rows.find(row => row.key === "headline");
    if (headline) { headline.label = "Reported result"; headline.hint = "Value of this record's declared observable"; }
  }
  // A setting archived for only one run is an evidence gap, not a physical
  // difference. Keep it out of the headline matrix and out of the verdict.
  const comparable = row => row.kind === "result" || row.values.filter(v => v !== null).length >= 2;
  const mainDiffs = rows.filter(r => r.differs && comparable(r));
  const held = rows.filter(r => !r.differs && r.values.every(v => v !== null) && r.kind !== "result")
    .sort((a, b) => a.priority - b.priority);
  const dimensionGaps = rows.filter(r => r.differs && !comparable(r));

  const keys = [...new Set(all.flatMap(r => Object.keys(setupOf(r))))].filter(k => !CURATED_KEYS.has(k)).sort();
  const keyRows = keys.map(key => ({
    key, label: parameterLabel(key), kind: "setting", keys: [key],
    values: shown.map(r => physicalFlag(text(setupOf(r)[key]))),
  })).map(row => ({ ...row, differs: differs(row.values), derived: isDerived(row) }))
    .filter(row => row.differs && row.values.some(v => v !== null));
  const otherDiffs = keyRows.filter(row => !PROVENANCE_KEYS.has(row.key) && comparable(row));
  const provenanceDiffs = keyRows.filter(row => PROVENANCE_KEYS.has(row.key));
  const evidenceGaps = [...dimensionGaps, ...keyRows.filter(row => !PROVENANCE_KEYS.has(row.key) && !comparable(row))];

  const headline = rows.find(r => r.key === "headline");
  const ksRow = rows.find(r => r.key === "starting_gap");
  return {
    columns: shown.map((record, index) => ({ id: record.id, label: labels[index], current: index === 0 })),
    hiddenColumns: all.length - shown.length,
    runCount: all.length,
    sameStructure,
    structureDifferent,
    fingerprint: sameStructure ? known[0] : null,
    headlineIsGw,
    mainDiffs,
    held,
    otherDiffs,
    provenanceDiffs,
    evidenceGaps,
    resultSpread: { gw: spread(headline), ks: spread(ksRow) },
  };
}

const derivedMark = row => row.derived ? `<span class="setup-derived-mark" title="${DERIVED_NOTE}">°</span>` : "";
const valueCell = (value, current) => `<td${current ? ' class="setup-current"' : ""}>${value === null
  ? `<span class="setup-unknown" title="${MISSING_NOTE}">not archived</span>` : esc(value)}</td>`;
const rowsHtml = rows => rows.map(row => `<tr class="${row.kind === "result" ? "setup-result-row " : ""}setup-diff-row"><th scope="row">${esc(row.label)}${derivedMark(row)}${row.hint ? `<span class="setup-hint">${esc(row.hint)}</span>` : ""}</th>${row.values.map((value, index) => valueCell(value, index === 0)).join("")}</tr>`).join("");

/** Rendered "what differs" panel, shown above the existing gap comparison. */
export function renderSetupComparison(records, options = {}) {
  const data = compareCalculationSetups(records, options);
  if (!data || (!data.mainDiffs.length && !data.otherDiffs.length && !data.evidenceGaps.length)) return "";
  const head = `<tr><th scope="col">Physical setting</th>${data.columns.map(c => `<th scope="col"${c.current ? ' class="setup-current"' : ""}>${esc(c.label)}${c.current ? '<span class="setup-this">this page</span>' : ""}</th>`).join("")}</tr>`;
  const structureVerdict = data.sameStructure
    ? `<span class="setup-badge setup-badge-same">Same structure</span> all ${data.runCount} runs share fingerprint <code>${esc(data.fingerprint.slice(0, 12))}…</code>.`
    : data.structureDifferent
      ? '<span class="setup-badge setup-badge-different">Different structures</span> these runs do not share a structure fingerprint.'
      : '<span class="setup-badge">Structure</span> not all runs have a verified structure fingerprint.';
  // Name the actual values, not the database field names: "starting point
  // (PBE / HSE06 / PBE0)" is physics; "dft_functional" is plumbing.
  const changed = data.mainDiffs.filter(r => r.kind === "setting").slice(0, 3)
    .map(r => `${r.label.toLowerCase()} (${[...new Set(r.values.filter(Boolean))].join(" / ")})`);
  const extra = data.otherDiffs.length
    ? `; plus ${data.otherDiffs.length} other physics parameter${data.otherDiffs.length > 1 ? "s" : ""}` : "";
  const verdict = changed.length
    ? `<strong>What changed:</strong> ${esc(changed.join("; "))}${extra}.`
    : `<strong>No archived physics setting differs</strong>${data.otherDiffs.length ? ` except ${data.otherDiffs.length} other parameter${data.otherDiffs.length > 1 ? "s" : ""} listed below` : ""}.`;
  const { gw, ks } = data.resultSpread;
  const spreadText = ks !== null && gw !== null
    ? `<span class="setup-spread">Kohn–Sham gaps spread ${ks.toFixed(2)} eV across these runs, while ${data.headlineIsGw ? "final GW gaps" : "reported results"} spread ${gw.toFixed(2)} eV.</span>` : "";
  const held = data.held.length
    ? `<p class="setup-held"><strong>Identical in all runs:</strong> ${data.held.slice(0, 8).map(r => `${esc(r.label)}: ${esc(r.values[0])}`).join(" · ")}${data.held.length > 8 ? ` · +${data.held.length - 8} more` : ""}</p>`
    : "";
  const details = (rows, summary, cssClass, note = "") => rows.length
    ? `<details class="${cssClass}"><summary>${esc(summary)} (${rows.length})</summary>${note ? `<p class="setup-gap-note">${esc(note)}</p>` : ""}<div class="compare-panel"><table class="setup-diff-table"><caption class="sr-only">${esc(summary)}</caption><thead>${head}</thead><tbody>${rowsHtml(rows)}</tbody></table></div></details>`
    : "";
  const other = details(data.otherDiffs, "Other differing physics parameters", "setup-other");
  const provenance = details(data.provenanceDiffs, "Program build identity", "setup-other",
    "Executable and version identifiers are provenance, not a physical setting.");
  const gaps = details(data.evidenceGaps, "Settings archived for only one run", "setup-other setup-gaps",
    "These are gaps in the archived evidence, not physical differences: a blank means the upload did not retain that setting.");
  const hidden = data.hiddenColumns > 0
    ? `<p class="setup-note">Matrix shows ${data.columns.length} of ${data.runCount} runs; all runs remain in the result table below.</p>` : "";
  return `<div class="setup-compare"><p class="setup-verdict">${structureVerdict} ${verdict} ${spreadText}</p><div class="compare-panel"><table class="setup-diff-table"><caption class="sr-only">Main physical differences between related calculations</caption><thead>${head}</thead><tbody>${rowsHtml(data.mainDiffs)}</tbody></table></div>${held}${other}${provenance}${gaps}${hidden}<p class="setup-note">GW gaps are quasiparticle results; KS gaps are mean-field starting points, and the explorer's Primary result is the GW gap. Values marked <span class="setup-derived-mark" title="${DERIVED_NOTE}">°</span> were recovered from published record metadata or archived provenance. All other values are parameters explicitly declared in the archived control files, linked under Inputs &amp; files.</p></div>`;
}
