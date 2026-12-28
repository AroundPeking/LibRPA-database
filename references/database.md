# Public basis and calculation database

The repository is both a reusable skill and a small provenance database. It
stores the actual public payloads, not only download links. The database is
deliberately append-oriented: a changed PP, NAO, ABF, generator input, or
runtime protocol receives a new record and a new immutable set ID.

## Directory layout

```text
data/
  elements/<Element>/
    pseudopotentials/<sha256>.upf
    orbitals/<sha256>.orb
    for_aux/<sha256>.orb
    auxiliary/<sha256>.abfs
    sets/<set-id>/set.json
  calculations/
    2d/<material>/<case-id>/
    3d/<material>/<case-id>/
      inputs/
      results/
      logs/
      figures/
      record.json
database/data.json
```

The generated `data/log-index.json` records one owner for each retained log.
Rebuild it with `python3 scripts/build_indexes.py --write` and use `--check`
in CI.

The public basis library in `database/data.json` catalogues ABACUS basis
records only: pseudopotentials, physical numerical orbitals, and auxiliary
basis functions. FHI-aims species defaults (FHI-aims' own tier
classification, for example `intermediate_gw`) remain in the per-element
set registries as byte-exact binding evidence for FHI-aims calculations;
they are inlined in each calculation's archived `control.in` and are not
published as basis-library records.

`set.json` binds one element's PP, physical NAO, optional auxiliary-generation
orbital, and ABF. It may also contain portable generation evidence. A
calculation `record.json` binds the exact set IDs used by that case when the
source audit proves the association. A historical band archive whose exact
production files are not yet proven remains in the database with an empty
`species` list and an explicit `missing` explanation; it must not be silently
treated as a matched benchmark.

When a material has useful but not yet exact evidence, use `basis_candidates`
with an element, set ID, and a short `scope` such as `contextual candidate;
exact production binding pending`. The database UI displays these separately
from the exact `species` linkage. This keeps reusable files discoverable while
preventing a historical result from being misrepresented as a matched test.
For a controlled basis comparison, an optional `basis_comparison` object may
record accepted and failed candidates and a concise evidence-based conclusion.

## Gap comparison and optional experimental references

The comparison page reads calculation records, not a material-level average. The binary transition-metal oxide preset is a composition shortcut (O and exactly one group 3–11 element); it does not assign valence, phase, or magnetic order. **Material** mode does not require a reference value. The **Kohn–Sham** axis does not imply that every starting point used PBE. A path-limited gap, a sampled-grid gap and a paper-reported value retain their original definitions.

### Recording an experimental gap

Edit the calculation’s `record.json`, not the generated catalog. Leave `"experimental_gap": null` when no measurement has been entered. This means **not recorded**, not a measured zero. Older records may omit the field. When a measurement is available, replace `null` with the object below. This is a **fill-in template**, not data: supply a numeric `value`, the measured gap definition (for example optical absorption onset vs. fundamental gap), and a source before submitting it.

```json
{
  "experimental_gap": {
    "value": null,
    "unit": "eV",
    "definition": "",
    "sample_structure": {
      "phase": null,
      "space_group": null,
      "lattice_angstrom": { "a": null, "b": null, "c": null },
      "angles_deg": { "alpha": null, "beta": null, "gamma": null }
    },
    "conditions": { "temperature_K": null, "note": null },
    "source": { "citation": "", "locator": "", "doi": "" },
    "compatibility": null
  }
}
```

- `sample_structure` describes the **measured sample**, not the simulation cell. Record the reported phase, space group and lattice parameters; leave unknown quantities null or omit them. Do not copy lattice parameters from the calculation. Use `conditions.note` for details such as layer count, substrate or pressure.
- `source` gives a citation, a precise locator (figure, table or page), and a DOI or HTTPS `url` for the measurement itself.
- `compatibility: null` stores the measurement **without** plotting it against a calculation. Do not match by formula alone. After review, set `compatibility` to an object with `record_id`, `structure_sha256` matching the record’s `cell-sites-v1` identity, and `structure_note` explaining why the measured phase and conditions apply to that cell. The hash identifies the reviewed calculation; it is not evidence that the cell is physical.
- `compatibility.methods`: keyed by the compared series. Each approved entry needs `compatible: true`, a `reason` explaining why the observable is comparable, and its exact `observable` ID (`property:<key>:<method>`, `paper:<method>`, or `associated:<series>`).

If the geometry is artificial, the phase unknown, or the observables incompatible, do not approve the pairing. Missing references never become zeros or calculated substitutes. For future QSGW or DMFT entries, contribute a finite, evidence-linked electronic gap property with an explicit method, eV unit, status and definition. A workflow tag alone does not create a series.

## Basis-set record

The important fields are:

- `id`: immutable public set ID. Include the element and a short family label,
  then a content-derived suffix.
- `element`, `family`: chemical element and PP/orbital family.
- `validation_scope`: the strongest evidence actually completed, for example
  `generation_only`, `pbe_only`, `historical_producer_use`, or
  `near_gap_GW_only`.
- `files`: entries with `role` (`pp`, `nao`, `for_aux`, `abf`, or evidence),
  repository-relative `path`, lowercase `sha256`, `original_sha256`, byte
  size, and a `transformation` note.
- `source`: public collection or release information. Never put a local path,
  hostname, scheduler ID, or private repository URL here.
- `generation_provenance`: generator version and commit when the evidence
  contains them. Use `null` plus a reason when it does not.

The payload hash is the hash of the file committed here. `original_sha256`
lets a reviewer verify that a text evidence file was redacted without changing
the scientific payload. Binary PP/NAO/ABF files are copied byte-for-byte when
redistribution is permitted.

## Display names and downloads

The catalog generator adds name metadata without renaming any payload:
`display_name`, `download_name`, `name_source`, and `original_names`. Names
come from safe file labels or a unique role in an exact `species.asset_aliases`
binding; matching SHA-256 and role may share that naming evidence. A candidate
binding cannot prove a production filename.

If no original filename is documented, `name_source: descriptive_alias` marks
an explicitly generated, readable name including the element, family, role,
and short hash. Such names must not be described as recovered originals. A
non-basis evidence file may use its archived basename (`archive_name`). The UI
always retains access to the immutable path, full hash, and transformation
note. Identically named files with different hashes remain distinct assets.

Calculation inputs are listed separately from result tables and basis files.
A `files.inputs` entry has a text preview and direct download. An empty input
list is shown as **Inputs not archived**, even if a result or candidate basis
is available. Repeated input names from different stages preserve their
archive basename on download. No missing input or geometry is synthesized.

## Calculation record

Every calculation record has `dimension` (`2d` or `3d`), `material`, `software`,
`summary`, `files`, and `missing`. There is deliberately no record-level
scientific `status` field: the database indexes complete calculations with
their evidence and does not judge whether a result is scientifically correct.
Correctness claims belong in the underlying papers or in per-property
provenance (`properties[].status`), not in a record classification. The
validator rejects a record that reintroduces a top-level `status` field.

`software.abacus.commit` and `software.librpa.commit` must be full immutable
IDs or `null`. A shortened ID may be kept as `abbreviated_commit`, together
with a note that the full identity was not recorded. A full ID resolved from a
unique local object is still marked as historical resolution when the original
log printed only a prefix.

The public catalog adds derived spin-setting flags per calculation (not part
of the record schema): `spin_orbit`, `spin_polarized`, and `functional`. The
catalog build marks `spin_orbit` true only when an archived input file
explicitly enables spin-orbit coupling — `lspinorb 1` in an ABACUS `INPUT`,
or `include_spin_orbit` in an FHI-aims `control.in` — and marks
`spin_polarized` true only for explicit collinear two-channel settings —
`nspin 2` in an ABACUS `INPUT`, or `spin collinear` in an FHI-aims
`control.in`. `functional` is likewise derived only from archived control
files — the `xc`/`dft_functional` line of an ABACUS `INPUT` series or the
`xc` line of an FHI-aims `control.in` — and is set only when every declared
control file agrees on one known functional.
Noncollinear or spinor channel settings alone (`noncolin`, `nspin 4`,
`spin noncollinear`) enable neither mark; a spinor SOC run is covered by
`spin_orbit`. The site shows SOC and SPIN labels in the methods list of
matching records. The methods list also names the concrete mean-field
functional (for example `PBE`) instead of the generic `DFT` label, taking
the archived declaration first and a unique functional among the electronic
properties as fallback; ambiguous or unrecorded functionals keep the `DFT`
label. New intakes therefore get all of these labels automatically whenever
they archive the real control files and the explicit switches the run used.

A record that archives an unambiguous structure input (`STRU` for ABACUS,
`geometry.in` for FHI-aims) carries `structure_identity`: a digest over the
canonicalized cell and atomic sites (`cell-sites-v1`, 1e-5 Angstrom grid),
pointing at that archived input as evidence. Two records with the same digest
used the same structure and the site compares them directly. Records that
cover the same material with the other frontend but a different structure
(independently relaxed or differently sized cells) are shown as cross-frontend
reference points instead, and are never presented as identical-structure
comparisons.

To make repeated uploads of one material distinguishable, the catalog build
also publishes `calculation_setup` per calculation (not part of the record
schema): the physical and numerical settings explicitly declared in the
archived ABACUS `INPUT` series, `librpa.in` and other `*.in` control files, or
FHI-aims `control.in` — for example `dft_functional`, `qsgw_update_hartree`,
`qsgw_max_iter`, `ecutwfc`, and `nspin`. Only whitelisted keys are published;
paths and parallelization flags are excluded, and conflicting declarations keep
every distinct value. Both the full and lightweight catalogs carry this field.
Historical imports often did not retain every control file. `calculation_setup_derived`
carries only settings recoverable, by deterministic rules, from published record
metadata, provenance receipts (`band_window_and_provenance.json`,
`producer_assets_receipt.json`) and small stdout logs — for example the SCF
k-mesh, spin treatment, auxiliary-basis mode and program build hash. A declared
value always wins over a derived one and the two never overlap, so the source of
each value stays visible.

The record page diffs both fields for same-structure and cross-frontend peers,
using physical names (mean-field starting point, Hartree potential in QSGW,
Brillouin-zone k-mesh). It separates the reported GW gap from the starting-point
Kohn–Sham gap, shows only comparable differences, and keeps settings archived
for only one run in a clearly labelled evidence-gap section rather than claiming
a physical difference. These are declared or recovered settings, not a causal
claim about the numerical results; the structure digest decides whether the
structures themselves differ. New intakes get this comparison automatically by
archiving the real control files.

### Referenced storage tier

Files that are too large for GitHub Pages can move to an external object
store while the record keeps the repository path as identity. The current
external archive is the Hugging Face dataset
`AroundPeking/LibRPA-database`
(<https://huggingface.co/datasets/AroundPeking/LibRPA-database>, mirrored
at <https://hf-mirror.com/datasets/AroundPeking/LibRPA-database>); the
record links point at that dataset's `resolve/main` download endpoints.
Such a
`files.results` / `files.logs` / `files.figures` entry carries
`tier: "referenced"`, a positive `size_bytes`, and direct `external_url` /
`external_url_backup` links (both must be `https`). The declared `sha256`
and byte size remain the integrity anchor: the upload tooling verifies the
bytes before upload, and `scripts/externalize_files.py verify` re-downloads
and re-checks every URL before local copies may be removed. Calculation
inputs, results, logs, and figures may all convert; basis-set payloads and
species bindings always keep local bytes — basis readability and radial
functions are validated from the repository. When a gate needs to read a
referenced payload, it fetches the external URL, verifies the declared
SHA-256, and caches the bytes content-addressed under `.external-cache/`,
so acceptance checks read exactly the recorded bytes either way.
itself — and `performance`/`auxiliary_basis`/property evidence that the
completeness gate must read locally cannot point at a referenced file. Band
figures may cite a referenced file in `source_paths`: the derivation stays
verifiable through the declared hash and the public link. The published
site renders referenced rows with an explicit external-archive note, a
primary download link, and a mirror link; text previews stream the first
64 KB from the external store. When the primary archive is unreachable
(for example on networks that cannot route to it), the preview retries
through the mirror and says so. External links and preview requests are
sent without a Referer: the mirror answers referrer-bearing requests
with an anti-hotlink HTML page instead of the file.

## Extensible calculated properties

Put each result that should be searchable and displayed on a material detail
page in a `properties` array. The same schema covers electronic, topological,
optical, magnetic, structural, and future contributed results:

```json
{
  "key": "band_gap",
  "category": "electronic",
  "label": "Band gap",
  "method": "G0W0",
  "value": 2.86,
  "unit": "eV",
  "status": "reported",
  "definition": "Selected band-path quasiparticle gap",
  "evidence": [
    "data/calculations/3d/GaN/gan-paper-pca1e-6/results/GW_band_spin_1.dat"
  ]
}
```

`key`, `category`, `label`, `method`, `value`, `unit`, `status`, and non-empty
`evidence` are required. `value` may be a JSON scalar, array, or object.
Categories are lowercase slugs; the six standard detail-page categories are
always shown and any other contributed slug is added automatically. Status is
property-specific: use `reported`, `validated`, `provisional`, or `failed`.
Evidence must name a file declared in the same calculation record's `files`
groups, where the path and SHA-256 are checked. See `CONTRIBUTING.md` for the
status meanings and contribution steps.

The importer maps existing `summary.dft_gap_ev`, `summary.pbe_gap_ev`,
`summary.exx_gap_ev`, `summary.gw_gap_ev`, and `summary.value` into properties
only when it can identify matching KS/PBE, EXX, or GW result evidence. A
duplicate summary value does not create a duplicate row. Original `summary`
fields remain for compatibility. No RPA-correlation or topological value is
created when the record contains no such result. Migration updates only a
`reported` row explicitly marked with its `source_summary_key`; an unmarked
contribution or a reviewed `failed`, `validated`, or `provisional` status is
never overwritten merely because its value matches an old summary.

A record whose `summary.observable` explicitly describes a restricted
raw-band/frontier observable is not ranked or labelled as an ordinary GW
band gap. Its original value and definition remain visible in the overview
and properties, alongside the recorded failed gates or other limitations.

## Local preview

The site loads `database/data.json` with `fetch`, so preview it over HTTP from
the repository root:

```bash
python3 -m http.server 8765 --bind 127.0.0.1
```

Then open `http://127.0.0.1:8765/database/`. Opening `database/index.html`
directly using a `file://` URL will not reliably load the catalog JSON.

As explicitly approved on 2026-10-12, the Pages browsable preview is independent
of strict **Validate database** acceptance. Publishing still requires passing
schema/hash, catalog/index, public-scan, software-test, and current complete
missing-evidence-report checks. The homepage, each record, and
`database/missing-evidence.html` disclose unresolved evidence. Strict
`--check-completeness` remains blocking, without historical waivers; a
successful Pages deployment does not establish complete-upload or scientific
acceptance, and does not change what the public basis library catalogues.

Band displays preserve the original frozen selections and mappings: 3 occupied
and 4 empty bands for 3D, the original 4/4 for the new hBN record, and the exact
original-sidecar indices for the other 15 2D records. Each method retains its
own original VBM or documented reference energy. Only the viewport expands to
include the full finite selected extent, with
`max(0.5, 0.05 * (selected_max - selected_min))` eV padding; previous limits
never shrink and are retained as `previous_near_gap_limits_ev`. No additional
bands are selected, and source hashes, path observables, pathological
rejections, and scientific statuses remain unchanged. See
[`plotting.md`](plotting.md) for the full rendering and evidence contract.

## How to generate a new set

1. Freeze the PP family, XC, valence/semicore configuration, relativistic mode,
   SOC choice, and target observable. Record the PP SHA before generating any
   orbital.
2. Generate the physical NAO with the exact PP. With SIAB, keep the generator
   input, radial cutoffs, angular channels, level, and training set. Inspect
   radial normalization and spillage; an atomic pass does not prove periodic
   GW quality.
3. Generate an auxiliary-only orbital when additional angular channels are
   needed for products. Mark it `for_aux`; never use it as the physical KS
   orbital unless it has independently passed the physical-NAO tests.
4. Generate the ABF from products of the same physical NAO and PP. Record the
   Gaussian/radial recipe, angular channels, PCA threshold, retained dimension,
   overlap/Coulomb condition diagnostics, and any runtime shrink threshold.
   Generation and LibRPA runtime thresholds are separate parameters.
5. Run the ladder in a fixed producer chain: file/header and hash checks,
   atomic radial checks, periodic PBE and overlap, RI residual and Coulomb
   conditioning, EXX controls, then RPA/GW. For strict 2D, keep the Coulomb
   convention, Gamma head/wing treatment, q mesh, and full-grid response
   preparation explicit.
6. Compare basis candidates one variable at a time. Freeze geometry, PP,
   physical NAO, ABF, executable commits, k/q mesh, empty-state window, and
   observable while changing the one candidate under test. Preserve failed
   candidates because an unstable large basis is useful diagnostic evidence.
7. Copy only permitted public assets into `data/elements/<Element>/`, create a
   new `set.json`, and put portable inputs, logs, results, and figures under the
   matching `data/calculations/2d/` or `data/calculations/3d/` case directory.
   Run `python3 scripts/library.py --write-catalog` and the public scan before
   opening a pull request.

The database intentionally does not assign a universal “best” basis. A set can
be the current contextual choice for one material and only a generation
candidate for another. The `validation_scope`, exact set IDs, hashes, and gate
notes are the decision record.
