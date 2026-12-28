#!/usr/bin/env python3
"""Validate element assets and ABACUS + LibRPA calculation records."""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path, PurePosixPath

from asset_names import enrich_catalog

from basis_labels import build_labels as apply_basis_labels

SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
GROUPS = {"inputs", "results", "logs", "figures"}
PRIVATE_PATH = re.compile(
    r"(?:/" + r"Users/|/" + r"home/[A-Za-z0-9_.-]+|/work[0-9]/|/scratch/|/private/var/|file:" + r"//|ssh:" + r"//)"
)
PROPERTY_CATEGORY = re.compile(r"^[a-z][a-z0-9_]*$")
PROPERTY_STATUSES = {"reported", "validated", "provisional", "failed"}
RECORD_TYPES = {"band", "large_system_gw", "rpa_energy", "reader_conversion", "bse"}
# 按性质划分的材料大类：交错磁、金属。新增类别时在此登记，并同步前端筛选项与 MCP 枚举。
MATERIAL_CLASSES = {"altermagnet", "metal"}
# 金属没有带隙；每个方法以“跨越费米能级的能带在采样路径上的能量跨度”作为可比观测量。
METAL_BAND_PROPERTY = "metal_band_width"
# 外部存储直链必须是 https，主机名含点（排除裸 localhost），且不含空白或控制字符。
EXTERNAL_URL = re.compile(
    r"^https://[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])*)+"
    r"(?::[0-9]{1,5})?(?:/[^\s#]*)?(?:\?[^\s#]*)?(?:#[^\s]*)?$"
)
SOFTWARE_NAMES = {"abacus", "fhi_aims", "librpa", "libbse"}
SOFTWARE_IDENTITY_ISSUE = re.compile(
    r"^software\.(abacus|fhi_aims|librpa)\.identity: full immutable commit or executable SHA-256 is required$"
)
HISTORICAL_SOFTWARE_EXCEPTIONS = Path("data/historical-software-identity-exceptions.json")
DELTA_ST_OUTPUT_ROLES = {"abacus_program_stdout", "librpa_program_output"}
DELTA_ST_PROGRAM_OUTPUT_ISSUE = re.compile(
    r"^files\.logs\.delta_st\.(abacus_program_stdout|librpa_program_output): "
)
HISTORICAL_PROGRAM_OUTPUT_EXCEPTIONS = Path("data/historical-program-output-exceptions.json")


def _fail(message: str) -> None:
    raise ValueError(message)


def _validate_referenced(item: dict, label: str) -> None:
    """referenced 档：字节存放在外部对象存储，仓库只保留身份与直链。

    完整性锚点是声明的 sha256/size_bytes：上传脚本在上传前逐字节核对，
    verify 子命令在上线门禁前对外部字节再次核对。Hugging Face 链接还必须
    固定到完整提交 OID，避免 resolve/main 在原地覆盖后改变历史证据字节。
    """
    size = item.get("size_bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        _fail(f"{label}: referenced tier requires a positive integer size_bytes")
    url = item.get("external_url")
    if not isinstance(url, str) or not EXTERNAL_URL.fullmatch(url):
        _fail(f"{label}: referenced tier requires an https external_url with a dotted host")
    backup = item.get("external_url_backup")
    if backup is not None and (not isinstance(backup, str) or not EXTERNAL_URL.fullmatch(backup)):
        _fail(f"{label}: external_url_backup must be an https URL with a dotted host")
    for field, candidate in (("external_url", url), ("external_url_backup", backup)):
        if candidate is None:
            continue
        parsed = urllib.parse.urlsplit(candidate)
        if parsed.hostname not in {"huggingface.co", "hf-mirror.com"}:
            continue
        match = re.search(r"/resolve/([^/]+)/", parsed.path)
        if match is None or not COMMIT.fullmatch(match.group(1)):
            _fail(f"{label}: {field} must pin Hugging Face bytes to a full commit OID")


def _file(root: Path, item: dict, label: str, *, allow_referenced: bool = False) -> None:
    path_text = item.get("path")
    path = PurePosixPath(path_text) if isinstance(path_text, str) else None
    if path is None or path.is_absolute() or ".." in path.parts:
        _fail(f"{label}: expected a portable repository path")
    digest = item.get("sha256")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        _fail(f"{label}: expected lowercase SHA-256")
    tier = item.get("tier")
    if tier is not None and tier != "referenced":
        _fail(f"{label}: unsupported tier {tier!r}")
    if tier == "referenced":
        # 基组载荷与物种绑定（默认 allow_referenced=False 的调用点）必须
        # 保持本地字节；计算记录的全部文件组都可以外部化，字节由
        # _payload_bytes 的回源解析器按声明 SHA-256 校验读取。
        if not allow_referenced:
            _fail(f"{label}: this entry type must keep repository-local bytes")
        _validate_referenced(item, label)
        return
    full = root.joinpath(*path.parts).resolve()
    try:
        full.relative_to(root.resolve())
    except ValueError:
        _fail(f"{label}: file is missing or escapes the repository")
    if not full.is_file():
        _fail(f"{label}: file is missing or escapes the repository")
    with full.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != actual:
        _fail(f"{label}: SHA-256 mismatch ({digest} != {actual})")


def _json_value(value: object) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return value == value and abs(value) != float("inf")
    if isinstance(value, list):
        return all(_json_value(entry) for entry in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _json_value(entry) for key, entry in value.items())
    return False


def _validate_properties(case: dict, label: str, declared_paths: set[str]) -> None:
    properties = case.get("properties", [])
    if not isinstance(properties, list):
        _fail(f"{label}.properties: expected a list")
    seen = set()
    required_strings = ("key", "category", "label", "method", "unit", "status")
    for index, item in enumerate(properties):
        prop_label = f"{label}.properties[{index}]"
        if not isinstance(item, dict):
            _fail(f"{prop_label}: expected an object")
        for field in required_strings:
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                _fail(f"{prop_label}.{field}: expected a non-empty string")
        if not PROPERTY_CATEGORY.fullmatch(item["category"]):
            _fail(f"{prop_label}.category: expected a lowercase slug")
        if item["status"] not in PROPERTY_STATUSES:
            _fail(f"{prop_label}.status: unsupported status {item['status']!r}")
        if "value" not in item or item["value"] is None or not _json_value(item["value"]):
            _fail(f"{prop_label}.value: expected a JSON scalar, array, or object")
        identity = (item["category"], item["key"], item["method"])
        if identity in seen:
            _fail(f"{prop_label}: duplicate property category/key/method")
        seen.add(identity)
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            _fail(f"{prop_label}.evidence: expected a non-empty list of declared files")
        for path in evidence:
            parsed = PurePosixPath(path) if isinstance(path, str) else None
            if (parsed is None or parsed.is_absolute() or ".." in parsed.parts
                    or path not in declared_paths):
                _fail(f"{prop_label}.evidence: path must be a file declared by this calculation")


def _positive_int(value: object) -> bool:
    return type(value) is int and value > 0


def _immutable_software_identity(app: object) -> bool:
    if not isinstance(app, dict):
        return False
    return bool((isinstance(app.get("commit"), str) and COMMIT.fullmatch(app["commit"]))
                or (isinstance(app.get("executable_sha256"), str)
                    and SHA256.fullmatch(app["executable_sha256"])))


def _validate_workflow_contract(case: dict, label: str, declared_paths: set[str]) -> None:
    record_type = case.get("record_type", "band")
    if record_type not in RECORD_TYPES:
        _fail(f"{label}.record_type: unsupported record type {record_type!r}")

    auxiliary = case.get("auxiliary_basis")
    if auxiliary is not None:
        if not isinstance(auxiliary, dict) or auxiliary.get("mode") not in ("pca_generated", "prebuilt_abfs_pca", "otf_2c_lri_generated"):
            _fail(f"{label}.auxiliary_basis: only explicit pca_generated, prebuilt_abfs_pca, or otf_2c_lri_generated provenance is supported")
        threshold = auxiliary.get("threshold")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or threshold <= 0:
            _fail(f"{label}.auxiliary_basis.threshold: a positive finite threshold is required")
        evidence = auxiliary.get("evidence")
        if (not isinstance(evidence, list) or not evidence
                or any(not isinstance(path, str) or path not in declared_paths for path in evidence)):
            _fail(f"{label}.auxiliary_basis.evidence: declared same-record evidence is required")

    performance = case.get("performance")
    if performance is not None:
        fields = ("wall_time_seconds", "nodes", "mpi_ranks", "omp_threads_per_rank")
        if not isinstance(performance, dict) or any(not _positive_int(performance.get(field)) for field in fields):
            _fail(f"{label}.performance: positive wall time, node, rank, and thread counts are required")
        evidence = performance.get("evidence")
        if (not isinstance(evidence, list) or not evidence
                or any(not isinstance(path, str) or path not in declared_paths for path in evidence)):
            _fail(f"{label}.performance.evidence: declared same-record evidence is required")
        for field in ("cluster_label", "accelerator_label"):
            if field in performance and (not isinstance(performance[field], str) or not performance[field].strip()):
                _fail(f"{label}.performance.{field}: expected a non-empty public label")
        if "accelerators" in performance and not _positive_int(performance["accelerators"]):
            _fail(f"{label}.performance.accelerators: expected a positive count")

    if record_type == "reader_conversion":
        workflow = case.get("workflow")
        scale = case.get("computational_scale")
        conversion = case.get("conversion")
        if (not isinstance(workflow, dict) or workflow.get("task") != "reader_v1_conversion"
                or workflow.get("scientific_result_available") is not False):
            _fail(f"{label}.workflow: reader conversion must explicitly disclaim a scientific result")
        if (not isinstance(scale, dict)
                or any(not _positive_int(scale.get(field)) for field in ("atom_count", "matrix_rows", "matrix_columns"))):
            _fail(f"{label}.computational_scale: reader conversion requires positive atom and matrix dimensions")
        evidence = conversion.get("evidence") if isinstance(conversion, dict) else None
        header = conversion.get("reader_header") if isinstance(conversion, dict) else None
        if (not isinstance(conversion, dict) or not _positive_int(conversion.get("elapsed_seconds"))
                or not isinstance(conversion.get("converter_sha256"), str)
                or not SHA256.fullmatch(conversion["converter_sha256"])
                or not isinstance(header, list) or len(header) != 6
                or header[-2:] != [scale["matrix_rows"], scale["matrix_columns"]]
                or not isinstance(evidence, list) or len(evidence) != 1
                or evidence[0] not in declared_paths):
            _fail(f"{label}.conversion: reader-v1 header, converter identity, runtime and same-record receipt are required")
        associated = case.get("associated_gw_run")
        if associated is not None:
            fermi = associated.get("fermi_energy") if isinstance(associated, dict) else None
            frontier = associated.get("frontier_states") if isinstance(associated, dict) else None
            gap = associated.get("gap") if isinstance(associated, dict) else None
            markers = associated.get("program_completion_markers") if isinstance(associated, dict) else None
            common_ok = (isinstance(associated, dict)
                    and associated.get("scheduler_state") == "COMPLETED"
                    and associated.get("exit_code") == "0:0"
                    and all(_positive_int(associated.get(field)) for field in ("elapsed_seconds", "nodes", "cpus"))
                    and isinstance(markers, list)
                    and "Solve quasi-particle equation" in markers
                    and "libRPA finished successfully" in markers
                    and isinstance(fermi, dict)
                    and not isinstance(fermi.get("value"), bool)
                    and isinstance(fermi.get("value"), (int, float))
                    and math.isfinite(fermi["value"])
                    and fermi.get("unit") == "Ha"
                    and re.search(r"not .*gap", str(fermi.get("role", "")), re.I)
                    and isinstance(frontier, dict)
                    and frontier.get("occupied_state") == 4096
                    and frontier.get("unoccupied_state") == 4097
                    and isinstance(gap, dict)
                    and isinstance(gap.get("reason"), str)
                    and gap["reason"].strip())
            frontier_retained = isinstance(frontier, dict) and frontier.get("retained") is True
            if frontier_retained:
                if not common_ok or frontier.get("retained") is not True:
                    _fail(f"{label}.associated_gw_run: completed QP provenance is required")
                for flag, val in (("ks_available", "ks_value"), ("g0w0_available", "g0w0_value")):
                    if (not isinstance(gap.get(flag), bool) or (gap[flag] and (
                            not isinstance(gap.get(val), (int, float)) or isinstance(gap.get(val), bool)
                            or not math.isfinite(gap[val]) or gap.get("unit") != "eV"))):
                        _fail(f"{label}.associated_gw_run: retained frontier requires finite eV gap values")
            elif not common_ok or frontier.get("retained") is not False or gap.get("ks_available") is not False or gap.get("g0w0_available") is not False:
                _fail(f"{label}.associated_gw_run: completed QP provenance and explicit unavailable-gap boundary are required")
            if frontier_retained and case.get("properties"):
                allowed = all(p.get("key") == "sampled_grid_gap_ev" and p.get("unit") == "eV"
                              and p.get("status") in {"reported", "validated", "provisional"}
                              and isinstance(p.get("value"), (int, float)) and not isinstance(p.get("value"), bool)
                              and math.isfinite(p["value"])
                              for p in case["properties"])
                if not allowed:
                    _fail(f"{label}.properties: retained-frontier reader conversion allows only finite sampled_grid_gap_ev properties")
            elif not frontier_retained and case.get("properties"):
                _fail(f"{label}.properties: conversion-only records cannot claim scientific properties")
        return

    if record_type == "rpa_energy":
        workflow = case.get("workflow")
        if (not isinstance(workflow, dict) or not isinstance(workflow.get("task"), str)
                or workflow["task"].strip() not in {"rpa", "rpa_correlation"}):
            _fail(f"{label}.workflow: rpa_energy requires task = rpa or rpa_correlation")
        if performance is None:
            script_evaluated = workflow.get("rpa_evaluation") == "archived_campaign_script"
            delta_sternheimer = workflow.get("response") == "delta_sternheimer"
            wall_gap_documented = any(isinstance(note, str) and "wall" in note.lower()
                                      for note in case.get("missing", []))
            if not ((script_evaluated or delta_sternheimer) and wall_gap_documented):
                _fail(f"{label}.performance: RPA energy requires recorded wall time and resources "
                      "(script-evaluated or Delta-Sternheimer records may omit it only with a "
                      "documented wall-clock gap)")
        return
    if record_type != "large_system_gw":
        return
    workflow = case.get("workflow")
    if (not isinstance(workflow, dict) or not isinstance(workflow.get("task"), str)
            or not workflow["task"].strip() or workflow.get("sampling") != "regular_grid"
            or workflow.get("band_path_available") is not False
            or workflow.get("k_point_count") != 1):
        _fail(f"{label}.workflow: large-system GW requires a one-k-point regular-grid contract without a band path")
    scale = case.get("computational_scale")
    required_scale = ("atom_count", "ao_count", "state_count", "occupied_states", "unoccupied_states")
    if not isinstance(scale, dict) or any(not _positive_int(scale.get(field)) for field in required_scale):
        _fail(f"{label}.computational_scale: positive atom/AO/state counts are required")
    if scale["occupied_states"] + scale["unoccupied_states"] != scale["state_count"]:
        _fail(f"{label}.computational_scale: occupied and unoccupied counts must sum to state_count")
    window = workflow.get("qp_state_window")
    if window is not None and (
        not isinstance(window, dict)
        or not all(_positive_int(window.get(key)) for key in ("first", "last"))
        or window["last"] - window["first"] + 1 != scale["state_count"]
    ):
        _fail(f"{label}.workflow.qp_state_window: positive endpoints must span the archived state count")
    if performance is None:
        _fail(f"{label}.performance: large-system GW requires recorded wall time and resources")
    if not isinstance(auxiliary, dict):
        _fail(f"{label}.auxiliary_basis: large-system GW requires explicit pca_generated provenance")


def _validate_paper_values(root: Path, case: dict, label: str) -> None:
    paper = case.get("paper_values")
    if paper is None:
        return
    if not isinstance(paper, dict) or type(paper.get("schema_version")) is not int or paper["schema_version"] != 1:
        _fail(f"{label}.paper_values: invalid schema")
    source = paper.get("source", {})
    if (not isinstance(source, dict) or not isinstance(source.get("title"), str) or not source["title"].strip()
            or not isinstance(source.get("document_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", source["document_sha256"])
            or type(source.get("pdf_page")) is not int or source["pdf_page"] < 1
            or not isinstance(source.get("table"), str) or not source["table"].strip()):
        _fail(f"{label}.paper_values: title, document SHA, PDF page and table are required")
    evidence = paper.get("evidence")
    owned = [item for item in case.get("files", {}).get("results", []) if item.get("path") == evidence]
    if (not isinstance(evidence, str) or len(owned) != 1
            or not evidence.endswith("/results/paper_reported_values.json")
            or Path(owned[0]["path"]).parent.parent.name != case.get("id")):
        _fail(f"{label}.paper_values: a same-record declared extract is required")
    try:
        excerpt = json.loads(_payload_bytes(root, owned[0]))
    except (ValueError, OSError, UnicodeError) as exc:
        _fail(f"{label}.paper_values: unreadable extract: {exc}")
    if (not isinstance(excerpt, dict) or excerpt.get("case_id") != case.get("id") or excerpt.get("paper_values") != paper
            or json.dumps(excerpt.get("paper_values"), sort_keys=True, allow_nan=False)
            != json.dumps(paper, sort_keys=True, allow_nan=False)):
        _fail(f"{label}.paper_values: extract and displayed metadata do not match")
    values = paper.get("values")
    if not isinstance(values, dict) or set(values) != {"DFT", "GW"}:
        _fail(f"{label}.paper_values: these main tables report DFT and GW only, not EXX")
    for method, item in values.items():
        if (not isinstance(item, dict) or item.get("unit") != "eV"
                or isinstance(item.get("value"), bool) or not isinstance(item.get("value"), (int, float))
                or not math.isfinite(item["value"]) or type(item.get("precision")) is not int
                or not 0 <= item["precision"] <= 8
                or any(not isinstance(item.get(field), str) or not item[field].strip() for field in ("column", "scope"))):
            _fail(f"{label}.paper_values.{method}: finite eV value, precision, column and scope are required")


def _https_source_url(value: object) -> bool:
    if not isinstance(value, str) or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        return False
    try:
        url = urllib.parse.urlsplit(value)
        _ = url.port  # Reject malformed or out-of-range ports.
        return bool(url.scheme == "https" and url.hostname and url.username is None)
    except ValueError:
        return False


def _validate_experimental_gap(case: dict, label: str) -> None:
    gap = case.get("experimental_gap")
    if gap is None:
        return
    label += ".experimental_gap"

    def obj(value: object, path: str) -> dict:
        if not isinstance(value, dict):
            _fail(f"{path}: expected an object")
        return value

    def text(value: object, path: str) -> None:
        if not isinstance(value, str) or not value.strip():
            _fail(f"{path}: expected a non-empty string")

    def finite(value: object) -> bool:
        return type(value) is int or (type(value) is float and math.isfinite(value))

    obj(gap, label)
    value = gap.get("value")
    if not finite(value) or value < 0:
        _fail(f"{label}.value: expected a finite nonnegative number")
    if gap.get("unit") != "eV":
        _fail(f"{label}.unit: expected eV")
    text(gap.get("definition"), f"{label}.definition")
    source = obj(gap.get("source"), f"{label}.source")
    for field in ("citation", "locator"):
        text(source.get(field), f"{label}.source.{field}")
    doi = source.get("doi")
    if not ((isinstance(doi, str) and re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi))
            or _https_source_url(source.get("url"))):
        _fail(f"{label}.source: expected a DOI or HTTPS URL without credentials")

    sample = gap.get("sample_structure")
    if sample is not None:
        path = f"{label}.sample_structure"
        obj(sample, path)
        for field in ("phase", "space_group"):
            if sample.get(field) is not None:
                text(sample[field], f"{path}.{field}")
        for field, axes in (("lattice_angstrom", ("a", "b", "c")), ("angles_deg", ("alpha", "beta", "gamma"))):
            if sample.get(field) is None:
                continue
            for axis, number in obj(sample[field], f"{path}.{field}").items():
                if axis not in axes:
                    _fail(f"{path}.{field}.{axis}: expected one of {', '.join(axes)}")
                if number is None:
                    continue
                if not finite(number) or number <= 0:
                    _fail(f"{path}.{field}.{axis}: expected a finite positive number")
                if field == "angles_deg" and number >= 180:
                    _fail(f"{path}.{field}.{axis}: angle must be less than 180 degrees")

    conditions = gap.get("conditions")
    if conditions is not None:
        path = f"{label}.conditions"
        obj(conditions, path)
        temperature = conditions.get("temperature_K")
        if temperature is not None and (not finite(temperature) or temperature < 0):
            _fail(f"{path}.temperature_K: expected a finite nonnegative number")
        if conditions.get("note") is not None:
            text(conditions["note"], f"{path}.note")

    # No match is inferred from the material, measured cell or conditions. The
    # comparison reader checks the attested observable against the selected one.
    compatibility = gap.get("compatibility")
    if compatibility is None:
        return
    path = f"{label}.compatibility"
    obj(compatibility, path)
    methods = obj(compatibility.get("methods", {}), f"{path}.methods")
    approved = False
    for key, match in methods.items():
        method_path = f"{path}.methods.{key}"
        obj(match, method_path)
        if not isinstance(match.get("compatible"), bool):
            _fail(f"{method_path}.compatible: expected a boolean")
        if match["compatible"]:
            approved = True
            for field in ("observable", "reason"):
                text(match.get(field), f"{method_path}.{field}")
    if approved:
        if compatibility.get("record_id") != case["id"]:
            _fail(f"{path}.record_id: must match this record's id")
        identity = case.get("structure_identity")  # Already checked against the archived input.
        if (not isinstance(identity, dict) or identity.get("algorithm") != _STRUCTURE_ALGORITHM
                or compatibility.get("structure_sha256") != identity["sha256"]):
            _fail(f"{path}.structure_sha256: must match this record's {_STRUCTURE_ALGORITHM} identity")
        text(compatibility.get("structure_note"), f"{path}.structure_note")


def validate(root: Path, sets: list[dict], cases: list[dict]) -> None:
    def check_private_paths(value: object, label: str) -> None:
        if isinstance(value, str) and PRIVATE_PATH.search(value):
            _fail(f"{label}: private path or host in public metadata")
        if isinstance(value, dict):
            for key, nested in value.items():
                check_private_paths(nested, f"{label}.{key}")
        elif isinstance(value, list):
            for index, nested in enumerate(value):
                check_private_paths(nested, f"{label}[{index}]")

    by_id = {}
    for index, item in enumerate(sets):
        label = f"sets[{index}]"
        check_private_paths(item, label)
        set_id, element = item.get("id"), item.get("element")
        if not isinstance(set_id, str) or not set_id or set_id in by_id:
            _fail(f"{label}: missing or duplicate id")
        if not isinstance(element, str) or not element:
            _fail(f"{label}: missing element")
        if not isinstance(item.get("files"), list) or not item["files"]:
            _fail(f"{label}: files must be a non-empty list")
        roles = set()
        for n, file_item in enumerate(item["files"]):
            _file(root, file_item, f"{label}.files[{n}]")
            roles.add(file_item.get("role"))
        if not roles.intersection({"pp", "nao", "abf", "species_defaults"}):
            _fail(f"{label}: no basis payload is registered")
        by_id[set_id] = item

    all_case_ids = {case.get("id") for case in cases if isinstance(case.get("id"), str)}
    case_ids = set()
    for index, case in enumerate(cases):
        label = f"cases[{index}]"
        check_private_paths(case, label)
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in case_ids:
            _fail(f"{label}: missing or duplicate id")
        case_ids.add(case_id)
        if case.get("dimension") not in {"2d", "3d"}:
            _fail(f"{label}: dimension must be 2d or 3d")
        material_class = case.get("material_class")
        if material_class is not None and material_class not in MATERIAL_CLASSES:
            _fail(f"{label}.material_class: expected one of {sorted(MATERIAL_CLASSES)}")
        # Record-level scientific status labels were removed by design: the
        # database indexes complete calculations and does not judge whether a
        # result is correct.  A reintroduced top-level status field must fail
        # so the classification system cannot silently come back.
        if "status" in case:
            _fail(f"{label}: record-level status labels are removed; scientific acceptance is out of scope")
        species = case.get("species")
        if not isinstance(species, list):
            _fail(f"{label}: species must be a list")
        # A historical band record may be useful before its exact production
        # STRU/PP/NAO/ABF binding has been audited.  It must carry an explicit
        # missing-evidence note so an empty list cannot look like a complete
        # calculation record.
        if not species and not case.get("missing"):
            _fail(f"{label}: empty species requires an explicit missing-evidence note")
        for entry in species:
            set_id = entry.get("set_id")
            if set_id is None:
                continue
            if set_id not in by_id:
                _fail(f"{label}: unknown basis set {set_id}")
            if by_id[set_id]["element"] != entry.get("element"):
                _fail(f"{label}: element does not match basis set {set_id}")
        candidates = case.get("basis_candidates", [])
        if not isinstance(candidates, list):
            _fail(f"{label}: basis_candidates must be a list")
        for n, entry in enumerate(candidates):
            if not isinstance(entry, dict):
                _fail(f"{label}.basis_candidates[{n}]: expected an object")
            set_id = entry.get("set_id")
            if set_id not in by_id:
                _fail(f"{label}: unknown candidate basis set {set_id}")
            if by_id[set_id]["element"] != entry.get("element"):
                _fail(f"{label}: candidate element does not match basis set {set_id}")
            if not entry.get("scope"):
                _fail(f"{label}.basis_candidates[{n}]: scope is required")
        software = case.get("software", {})
        workflow_identity = case.get("workflow")
        frontend = workflow_identity.get("frontend", "abacus") if isinstance(workflow_identity, dict) else "abacus"
        if frontend not in {"abacus", "fhi_aims"}:
            _fail(f"{label}.workflow.frontend: expected abacus or fhi_aims")
        if frontend == "fhi_aims" and "abacus" in software:
            _fail(f"{label}.software: FHI-aims record cannot claim ABACUS as the executing frontend")
        # 纯 FHI-aims GW 记录没有运行 LibRPA；未参与的软件不必声明。
        # 脚本评估的分子 Delta-ST 记录的 EcRPA 由归档 campaign 脚本计算，同样
        # 没有 LibRPA 可执行文件参与（completeness 强制归档该评估脚本）。
        script_evaluated = (frontend == "abacus" and isinstance(workflow_identity, dict)
                            and workflow_identity.get("rpa_evaluation") == "archived_campaign_script")
        identity_apps = [frontend]
        if not (frontend == "fhi_aims" and isinstance(workflow_identity, dict) and workflow_identity.get("task") == "gw") and not script_evaluated:
            identity_apps.append("librpa")
        # LibBSE participates only when the record declares it; when it does, it
        # needs the same immutable identity as the other two codes.
        if "libbse" in software:
            identity_apps.append("libbse")
        for name in identity_apps:
            app = software.get(name)
            if not isinstance(app, dict):
                _fail(f"{label}: software.{name} must be an object")
            commit = app.get("commit")
            if commit is not None and (not isinstance(commit, str) or not COMMIT.fullmatch(commit)):
                _fail(f"{label}: software.{name}.commit must be a full commit or null")
            executable = app.get("executable_sha256")
            if executable is not None and (not isinstance(executable, str) or not SHA256.fullmatch(executable)):
                _fail(f"{label}: software.{name}.executable_sha256 must be a lowercase SHA-256 or null")
        files = case.get("files", {})
        if not isinstance(files, dict):
            _fail(f"{label}: files must be an object")
        declared_paths = set()
        for group in GROUPS:
            values = files.get(group, [])
            if not isinstance(values, list):
                _fail(f"{label}: files.{group} must be a list")
            for n, file_item in enumerate(values):
                _file(root, file_item, f"{label}.files.{group}[{n}]",
                      allow_referenced=True)
                declared_paths.add(file_item["path"])

        _validate_workflow_contract(case, label, declared_paths)
        _validate_structure_identity(root, case, declared_paths)
        _validate_experimental_gap(case, label)
        _validate_properties(case, label, declared_paths)
        _validate_paper_values(root, case, label)

        recommendation = case.get("recommendation")
        if recommendation is not None:
            if not recommendation.get("scope") or not recommendation.get("evidence_case_ids"):
                _fail(f"{label}: recommendation needs a narrow scope and evidence")
            if any(ref not in all_case_ids for ref in recommendation["evidence_case_ids"]):
                _fail(f"{label}: recommendation references an unknown case")



ELEMENTS = set("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split())


def _formula_elements(value: object) -> set[str]:
    if not isinstance(value, str):
        return set()
    # 材料名只做化学式解析；少数非化学式名称必须明确映射，不能拆成伪元素。
    value = {"hBN": "BN", "Phosphorene": "P"}.get(value, value)
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d*(?:\.\d+)?|[-+()·\s])+", value):
        return set()
    symbols = set(re.findall(r"[A-Z][a-z]?", value))
    return symbols if symbols.issubset(ELEMENTS) else set()


def _external_bytes(root: Path, item: dict, label: str) -> bytes:
    """按声明 SHA-256 从外部档案取回 referenced 字节并做本地缓存。

    验收门禁读的是真实字节：下载后逐字节核对哈希，任何失配或不可达都
    直接失败，而不是把证据当作缺失静默放过。缓存按内容寻址，命中时
    同样复核哈希，避免中毒缓存影响验收。主站与备用镜像都必须通过同一
    完整性检查；任一来源失败都不会让未验证字节进入返回值或缓存。
    """
    digest = item.get("sha256")
    primary = item.get("external_url")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest) or not isinstance(primary, str):
        _fail(f"{label}: referenced payload is missing its hash or direct URL")
    urls = [primary]
    backup = item.get("external_url_backup")
    if isinstance(backup, str) and backup and backup not in urls:
        urls.append(backup)
    cache = root / ".external-cache" / digest[:2] / digest
    if cache.is_file():
        data = cache.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            return data
        cache.unlink()
    errors = []
    for url in urls:
        data = None
        last_error = None
        for attempt in range(3):
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "librpa-database-gate/1.0"})
                with urllib.request.urlopen(request, timeout=180) as response:
                    data = response.read()
                break
            except Exception as exc:  # noqa: BLE001 - retry transient transport errors
                last_error = exc
                if attempt < 2:
                    time.sleep(4 * (attempt + 1))
        if data is None:
            errors.append(f"{url}: {last_error}")
            continue
        if hashlib.sha256(data).hexdigest() != digest:
            errors.append(f"{url}: SHA-256 mismatch")
            continue
        cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache.with_name(digest + ".part")
        temporary.write_bytes(data)
        try:
            temporary.replace(cache)
        except FileNotFoundError:
            # A concurrent gate populated the same entry; trust the winner
            # only when it still hash-matches.
            if not cache.is_file() or hashlib.sha256(cache.read_bytes()).hexdigest() != digest:
                cache.write_bytes(data)
            temporary.unlink(missing_ok=True)
        return data
    _fail(f"{label}: external payload unreachable with matching SHA-256 ({'; '.join(errors)})")


def _payload_bytes(root: Path, item: dict, limit: int | None = None) -> bytes:
    path = PurePosixPath(item.get("path", ""))
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return b""
    full = root.joinpath(*path.parts).resolve()
    if not full.is_relative_to(root.resolve()):
        return b""
    if item.get("tier") == "referenced":
        # During plan → apply → git rm, a referenced entry can briefly coexist
        # with repository-local bytes. Use that fast path only after hashing the
        # complete local payload; a stale remnant must never satisfy a preview,
        # a completeness gate, or a limited-prefix read.
        if full.is_file():
            with full.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if actual == item.get("sha256"):
                    stream.seek(0)
                    return stream.read(limit) if limit else stream.read()
        data = _external_bytes(root, item, item.get("path") or "payload")
        return data[:limit] if limit else data
    if full.is_file():
        with full.open("rb") as stream:
            return stream.read(limit) if limit else stream.read()
    return b""


def _input_name(item: dict, name: str) -> bool:
    basename = PurePosixPath(item.get("path", "")).name.split("__")[-1]
    if name in {"librpa.in", "control.in", "geometry.in"}:
        return basename == name
    return bool(re.fullmatch(re.escape(name) + r"(?:_(?:scf|nscf|band|band_path|path|df))?", basename))


def _stru_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = None
    for raw in text.splitlines():
        line = re.split(r"[#!]", raw, maxsplit=1)[0].strip()
        if not line:
            continue
        if re.fullmatch(r"[A-Z][A-Z_]+", line):
            current = line
            sections.setdefault(current, [])
        elif current:
            sections[current].append(line)
    return sections


def _aims_species_blocks(text: str) -> dict[str, str]:
    """逐字节提取 control.in 内联的 FHI-aims 物种基组块；intake 与绑定证明共用同一函数。"""
    blocks: dict[str, str] = {}
    lines = text.splitlines()
    starts = [index for index, raw in enumerate(lines)
              if re.fullmatch(r"\s*species\s+([A-Z][a-z]?)\s*", raw)]
    for number, start in enumerate(starts):
        element = lines[start].split()[1]
        end = starts[number + 1] if number + 1 < len(starts) else len(lines)
        block = lines[start:end]
        while block and not block[-1].strip():
            block.pop()
        if element in blocks:
            _fail(f"control.in species block for {element} is declared more than once")
        blocks[element] = "\n".join(block) + "\n"
    return blocks


# Conservative structure identity: identical cells and atomic positions to 1e-5 Å.
# Distinct cell settings, origins, or periodic images remain separate until reviewed.
_STRUCTURE_ALGORITHM = "cell-sites-v1"
_BOHR_ANGSTROM = 0.529177210903


def _finite_xyz(tokens: list[str]) -> tuple[float, float, float]:
    if len(tokens) < 3:
        _fail("structure identity: expected three coordinates")
    try:
        xyz = tuple(float(value) for value in tokens[:3])
    except ValueError:
        _fail("structure identity: invalid coordinate")
    if not all(math.isfinite(value) for value in xyz):
        _fail("structure identity: nonfinite coordinate")
    return xyz


def _cell_sites(text: str, kind: str) -> tuple[list[tuple[float, float, float]], list[tuple[str, tuple[float, float, float]]]]:
    if kind == "STRU":
        sections = _stru_sections(text)
        try:
            scale = float(sections["LATTICE_CONSTANT"][0].split()[0]) * _BOHR_ANGSTROM
            lattice = [tuple(value * scale for value in _finite_xyz(line.split()))
                       for line in sections["LATTICE_VECTORS"][:3]]
            positions = sections["ATOMIC_POSITIONS"]
            mode = positions[0].lower()
        except (KeyError, IndexError, ValueError):
            _fail("structure identity: STRU requires a valid cell and atomic positions")
        if len(lattice) != 3 or not math.isfinite(scale) or scale <= 0 or mode not in {"direct", "cartesian", "cartesian_angstrom"}:
            _fail("structure identity: unsupported STRU cell or coordinate mode")
        sites = []
        index = 1
        while index < len(positions):
            element = positions[index].split()[0]
            if not re.fullmatch(r"[A-Z][a-z]?", element) or index + 2 >= len(positions):
                _fail("structure identity: malformed STRU species block")
            try:
                count = int(positions[index + 2].split()[0])
            except ValueError:
                _fail("structure identity: invalid STRU atom count")
            if count <= 0 or index + 3 + count > len(positions):
                _fail("structure identity: incomplete STRU coordinates")
            for line in positions[index + 3:index + 3 + count]:
                coords = _finite_xyz(line.split())
                if mode == "direct":
                    coords = tuple(sum(coords[j] * lattice[j][i] for j in range(3)) for i in range(3))
                elif mode == "cartesian":
                    coords = tuple(value * scale for value in coords)
                sites.append((element, coords))
            index += 3 + count
        return lattice, sites
    lattice = []
    sites = []
    for raw in text.splitlines():
        fields = raw.split("#", 1)[0].split()
        if not fields:
            continue
        if fields[0] == "lattice_vector":
            lattice.append(_finite_xyz(fields[1:]))
        elif fields[0] in {"atom", "atom_frac"}:
            if len(fields) < 5 or not re.fullmatch(r"[A-Z][a-z]?", fields[4]):
                _fail("structure identity: malformed geometry.in atom")
            sites.append((fields[4], fields[0], _finite_xyz(fields[1:4])))
    if len(lattice) != 3:
        _fail("structure identity: geometry.in requires three lattice vectors")
    return lattice, [(element, tuple(sum(coords[j] * lattice[j][i] for j in range(3)) for i in range(3))
                       if mode == "atom_frac" else coords) for element, mode, coords in sites]


def _structure_fingerprint(text: str, kind: str, dimension: str) -> tuple[str, int]:
    lattice, sites = _cell_sites(text, kind)
    if not sites or any(not math.isfinite(value) for row in lattice for value in row):
        _fail("structure identity: empty or nonfinite cell/sites")
    quantize = lambda xyz: [round(value * 100000) for value in xyz]
    payload = {"algorithm": _STRUCTURE_ALGORITHM, "dimension": dimension,
               "lattice_angstrom_1e5": [quantize(row) for row in lattice],
               "sites_angstrom_1e5": sorted([element, *quantize(xyz)] for element, xyz in sites)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return digest, len(sites)


def _validate_structure_identity(root: Path, case: dict, declared_paths: set[str]) -> None:
    identity = case.get("structure_identity")
    if identity is None:
        return
    if not isinstance(identity, dict) or set(identity) != {"algorithm", "sha256", "evidence"} or identity.get("algorithm") != _STRUCTURE_ALGORITHM:
        _fail("structure_identity: unsupported canonicalization algorithm")
    digest = identity.get("sha256")
    evidence = identity.get("evidence")
    inputs = [item for item in case.get("files", {}).get("inputs", []) if item.get("path") == evidence]
    prefix = f"data/calculations/{case.get('dimension')}/{case.get('material')}/{case.get('id')}/inputs/"
    if (not isinstance(digest, str) or not SHA256.fullmatch(digest) or not isinstance(evidence, str)
            or not evidence.startswith(prefix) or evidence not in declared_paths or len(inputs) != 1
            or (root / evidence).is_symlink()):
        _fail("structure_identity: same-record, hash-verified structure input is required")
    item = inputs[0]
    kind = "STRU" if _input_name(item, "STRU") else "geometry.in" if PurePosixPath(evidence).name.split("__")[-1] == "geometry.in" else None
    if kind is None:
        _fail("structure_identity: evidence must be an archived STRU or geometry.in")
    actual, atom_count = _structure_fingerprint(_payload_bytes(root, item).decode("utf-8"), kind, case.get("dimension"))
    if digest != actual:
        _fail("structure_identity: canonical structure SHA-256 does not match the archived input")
    scale = case.get("computational_scale")
    if isinstance(scale, dict) and scale.get("atom_count") is not None and scale["atom_count"] != atom_count:
        _fail("structure_identity: atom count differs from the archived input")


def _basis_payload(data: bytes, item: dict, element: str, *, generic_auxiliary: bool = False) -> bool:
    text = data.decode("utf-8", errors="replace")
    suffix = PurePosixPath(item.get("path", "")).suffix.lower()
    if item.get("role") == "species_defaults":
        # FHI-aims 内联物种块必须是逐元素完整定义；角色即身份，扩展名不参与判断。
        return bool(re.search(r"(?m)^\s*species\s+" + re.escape(element) + r"\s*$", text)
                    and re.search(r"(?m)^\s*nucleus\s+\d+", text)
                    and re.search(r"(?m)^\s*(?:valence|ion_occ)\s+\d", text)
                    and re.search(r"(?m)^\s*(?:hydro|ionic|for_aux)\s", text)
                    and re.search(r"\d", text))
    if item.get("role") == "pp":
        # 同时支持 UPF v1 文本头和 v2 XML 属性；角色/扩展名自身不是payload证据。
        header = re.search(r"<PP_HEADER\b[^>]*>(.*?)</PP_HEADER>|<PP_HEADER\b[^>]*/?>", text, re.S)
        header_text = header.group(0) if header else ""
        declared_element = re.search(r'\belement\s*=\s*[\"\']\s*([A-Z][a-z]?)\s*[\"\']', header_text)
        if declared_element:
            matches_element = declared_element.group(1) == element
        else:
            matches_element = bool(re.search(r"(?m)^\s*" + re.escape(element) + r"\s+Element\b", header_text))
        return bool(suffix == ".upf" and header and matches_element and "<PP_" in text
                    and re.search(r"<PP_(?:LOCAL|R|NONLOCAL)\b", text)
                    and re.search(r"\d", text))
    declared = re.search(r"(?m)^\s*Element\s+([A-Z][a-z]?)\s*$", text)
    generic_abf = (item.get("role") == "abf" and generic_auxiliary
                   and declared is not None and declared.group(1) in ELEMENTS)
    return bool(suffix == {"nao": ".orb", "abf": ".abfs"}.get(item.get("role"))
                and (generic_abf or (declared is not None and declared.group(1) == element))
                and re.search(r"SUMMARY\s+END", text)
                and re.search(r"(?m)^\s*Mesh\s+[1-9]\d*", text)
                and re.search(r"\bType\s+L\s+N\b", text)
                and re.search(r"[-+]?\d+\.\d+(?:[Ee][-+]?\d+)?", text))


def _method(value: object) -> str | None:
    text = str(value or "").upper()
    if re.search(r"(?:G0W0|GW|QSGW|EVGW)", text):
        return "GW"
    if "EXX" in text or "EXACT EXCHANGE" in text:
        return "EXX"
    # "PBE" is the mean-field family bucket, not a claim that the run used PBE:
    # hybrid and meta-GGA starting points (HSE06, PBE0, SCAN, ...) belong here
    # too, so a KS gap declared under its real functional still satisfies the
    # archive's mean-field band-evidence requirement.
    if re.search(r"(?:\b|_)(?:KS|PBE(?:0|sol)?|DFT|LDA|GGA|SCAN|HSE(?:06)?)(?:\b|_)", text):
        return "PBE"
    return None


def _band_method(item: dict) -> str | None:
    identity = PurePosixPath(item.get("path", "")).name
    if (not re.search(r"band", identity, re.I)
            or re.search(r"eigenvector|self_energy|kpath_info", identity, re.I)
            or PurePosixPath(identity).suffix.lower() not in {".dat", ".txt", ".csv"}):
        return None
    return _method(identity) or _method(item.get("method")) or _method(item.get("label"))


def _numeric_bands(data: bytes) -> bool:
    width = None
    count = 0
    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            values = [float(value) for value in line.replace(",", " ").split()]
        except ValueError:
            return False
        # 原始科学病态（NaN/Inf）不等于文件缺失；归档门槛只核验完整可读等宽表。
        if len(values) < 2:
            return False
        if width is not None and len(values) != width:
            return False
        width = len(values)
        count += 1
    return count >= 2


def _band_figure(data: bytes, item: dict, band_paths: set[str], evidence_paths: set[str]) -> bool:
    suffix = PurePosixPath(item.get("path", "")).suffix.lower()
    sources = item.get("source_paths", [])
    linked = (isinstance(sources, list) and bool(sources)
              and all(isinstance(path, str) and path in evidence_paths for path in sources)
              and bool(band_paths.intersection(sources)))
    if not linked:
        return False
    text = data.decode("utf-8", errors="replace")
    semantics = bool(re.search(r"Energy|eV", text, re.I)
                     and re.search(r"k.path|k.point|path.coordinate|bands?", text, re.I))
    if suffix == ".svg":
        try:
            svg = ET.fromstring(data)
        except ET.ParseError:
            return False
        def visible_curve(node: ET.Element, inherited: dict | None = None) -> bool:
            if node.tag.rsplit("}", 1)[-1] in {"defs", "clipPath", "mask", "symbol", "marker", "pattern"}:
                return False  # 未直接绘制的定义不能冒充页面中的可见能带曲线。
            presentation = dict(inherited or {})
            for key in ("stroke", "stroke-width", "stroke-opacity", "opacity", "display", "visibility"):
                if node.get(key) is not None:
                    presentation[key] = node.get(key)
            for declaration in node.get("style", "").split(";"):
                if ":" in declaration:
                    key, value = declaration.split(":", 1)
                    presentation[key.strip()] = value.strip()
            if presentation.get("display") == "none" or presentation.get("visibility") == "hidden":
                return False
            try:
                if float(presentation.get("opacity", "1")) <= 0:
                    return False
                visible_stroke = (presentation.get("stroke", "none") not in {"none", "transparent"}
                                  and float(presentation.get("stroke-width", "1")) > 0
                                  and float(presentation.get("stroke-opacity", "1")) > 0)
            except ValueError:
                visible_stroke = False
            tag = node.tag.rsplit("}", 1)[-1]
            coordinates = node.get("d") if tag == "path" else node.get("points")
            numbers = re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", coordinates or "")
            drawable = (tag == "path" and bool(re.match(r"\s*[Mm]\s*[-+.0-9]", coordinates or ""))
                        and bool(re.search(r"[LlHhVvCcSsQqTtAa]", coordinates or "")))
            if tag == "polyline":
                drawable = (len(numbers) >= 4 and len(numbers) % 2 == 0
                            and not re.sub(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?|[\s,]", "", coordinates or ""))
            curve = (tag in {"path", "polyline"} and visible_stroke and drawable
                     and len(numbers) >= 4 and all(math.isfinite(float(value)) for value in numbers))
            return curve or any(visible_curve(child, presentation) for child in node)
        drawn = visible_curve(svg)
        return svg.tag.rsplit("}", 1)[-1] == "svg" and drawn and semantics
    if suffix == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return False
        offset, pixels, dimensions, ended = 8, bytearray(), None, False
        try:
            while offset + 12 <= len(data):
                size = struct.unpack(">I", data[offset:offset + 4])[0]
                tag = data[offset + 4:offset + 8]
                payload = data[offset + 8:offset + 8 + size]
                checksum = data[offset + 8 + size:offset + 12 + size]
                if len(checksum) != 4 or struct.unpack(">I", checksum)[0] != zlib.crc32(tag + payload):
                    return False
                if tag == b"IHDR":
                    dimensions = struct.unpack(">IIBBBBB", payload)
                elif tag == b"IDAT":
                    pixels.extend(payload)
                elif tag == b"IEND":
                    ended = True
                    break
                offset += 12 + size
            if not dimensions or not ended:
                return False
            width, height, depth, color, _, _, interlace = dimensions
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
            if not channels or width < 100 or height < 100 or interlace != 0:
                return False
            row_size = (width * channels * depth + 7) // 8
            expected = height * (row_size + 1)
            if expected > 128 * 1024 * 1024:
                return False
            unpacker = zlib.decompressobj()
            decoded = unpacker.decompress(bytes(pixels), expected + 1)
            return bool(unpacker.eof and len(decoded) == expected
                        and len(set(decoded)) > 4)
        except (struct.error, zlib.error):
            return False
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
            return False
        # 页面和实际绘制流均须存在，且上面已核验同record真实能带图源。
        streams = []
        for match in re.finditer(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\nendstream", data, re.S):
            stream = match.group(2)
            if b"/FlateDecode" in match.group(1):
                try:
                    stream = zlib.decompress(stream)
                except zlib.error:
                    continue
            streams.append(stream)
        drawing = any(re.search(rb"\d\s+(?:m|l)\b", stream) for stream in streams)
        return bool(re.search(rb"/Type\s*/Page\b", data) and drawing)
    return False


def _qp_table_summary(data: bytes, window: dict | None = None) -> dict | None:
    text = data.decode("utf-8", errors="replace")
    marker = text.find("Printing quasi-particle energy [unit: eV]")
    finished = text.find("libRPA finished successfully", marker + 1)
    if marker < 0 or finished < 0:
        return None
    body = text[marker:finished]
    if not re.search(r"spin\s+1,\s*k-point\s+1:\s*\(\s*0(?:\.0+)?\s*,\s*0(?:\.0+)?\s*,\s*0(?:\.0+)?\s*\)", body):
        return None
    rows = []
    for line in body.splitlines():
        parts = line.split()
        if len(parts) != 8 or not parts[0].isdigit():
            continue
        try:
            state = int(parts[0])
            values = [float(value) for value in parts[1:]]
        except ValueError:
            return None
        if not all(math.isfinite(value) for value in values):
            return None
        rows.append((state, *values))
    first, last = (1, len(rows)) if window is None else (window["first"], window["last"])
    if (not rows or len(rows) != last - first + 1
            or any(row[0] != index for index, row in enumerate(rows, first))):
        return None
    occupied = [row for row in rows if row[1] > 0]
    unoccupied = [row for row in rows if row[1] <= 0]
    if not occupied or not unoccupied:
        return None
    return {
        "state_count": len(rows),
        "occupied_states": len(occupied),
        "unoccupied_states": len(unoccupied),
        "pbe_gap_ev": min(row[2] for row in unoccupied) - max(row[2] for row in occupied),
        "gw_gap_ev": min(row[7] for row in unoccupied) - max(row[7] for row in occupied),
    }


def _finite_property(case: dict, *, key: str, methods: set[str], unit: str, evidence_path: str) -> list[dict]:
    matches = []
    for prop in case.get("properties", []):
        value = prop.get("value")
        evidence = prop.get("evidence")
        if (prop.get("key") == key and str(prop.get("method", "")).upper() in methods
                and prop.get("unit") == unit and prop.get("status") in {"reported", "validated", "provisional"}
                and not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
                and isinstance(evidence, list) and evidence_path in evidence):
            matches.append(prop)
    return matches


def _qsgw_convergence_issues(root: Path, case: dict, owned: dict,
                             declared_paths: set[str]) -> list[str]:
    """QSGW 记录必须像其他 QSGW 一样带可追溯的迭代收敛图。

    标准的 ``scripts/plot_qsgw_convergence.py`` 产物是
    ``qsgw_gap_convergence.svg`` 加同名 JSON 审计 sidecar：两者都要用
    ``source_paths`` 绑定到本记录的 ``qsgw_iterations.dat``，图的字节要能
    读出迭代收敛语义，sidecar 里的源哈希要与迭代数据一致。只放一张没有
    溯源的图片不算归档了收敛证据。
    """
    workflow = case.get("workflow") or {}
    iteration_items = [item for item in owned["results"]
                       if PurePosixPath(item.get("path", "")).name == "qsgw_iterations.dat"]
    if workflow.get("task") != "qsgw" and not iteration_items:
        return []
    issues = []
    if not iteration_items:
        return ["qsgw_convergence: QSGW records require results/qsgw_iterations.dat as iteration evidence"]
    iteration_paths = {item["path"] for item in iteration_items}
    iteration_sha = iteration_items[0].get("sha256")

    def traced(item: dict) -> bool:
        sources = item.get("source_paths")
        return (isinstance(sources, list) and bool(sources)
                and all(isinstance(path, str) and path in declared_paths for path in sources)
                and bool(iteration_paths.intersection(sources)))

    figures = owned["figures"]
    svg = next((item for item in figures
                if PurePosixPath(item.get("path", "")).name == "qsgw_gap_convergence.svg"), None)
    if svg is None:
        issues.append("qsgw_convergence: qsgw_gap_convergence.svg is required "
                      "(generate it with scripts/plot_qsgw_convergence.py)")
    else:
        if not traced(svg) or svg.get("display_priority") != "primary":
            issues.append("qsgw_convergence: qsgw_gap_convergence.svg needs same-record source_paths "
                          "including qsgw_iterations.dat and display_priority=primary")
        data = _payload_bytes(root, svg)
        text = data.decode("utf-8", errors="replace")
        readable = False
        if data:
            try:
                root_node = ET.fromstring(data)
                readable = root_node.tag.rsplit("}", 1)[-1] == "svg"
            except ET.ParseError:
                pass
        if not (readable and re.search(r"Iter", text, re.I)
                and re.search(r"convergence|residual|gap", text, re.I)):
            issues.append("qsgw_convergence: qsgw_gap_convergence.svg is empty, unreadable, "
                          "or does not show iteration convergence")

    sidecar = next((item for item in figures
                    if PurePosixPath(item.get("path", "")).name == "qsgw_gap_convergence.json"), None)
    if sidecar is None:
        issues.append("qsgw_convergence: qsgw_gap_convergence.json audit sidecar is required")
    elif not traced(sidecar):
        issues.append("qsgw_convergence: qsgw_gap_convergence.json needs same-record source_paths "
                      "including qsgw_iterations.dat")
    else:
        audit = None
        try:
            audit = json.loads(_payload_bytes(root, sidecar).decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            pass
        iterations = audit.get("iterations") if isinstance(audit, dict) else None
        if (not isinstance(audit, dict) or not isinstance(iterations, list) or not iterations
                or any(not isinstance(row, dict) or "iter" not in row for row in iterations)
                or (audit.get("calculation_id") is not None and audit["calculation_id"] != case.get("id"))
                or audit.get("iterations_sha256") != iteration_sha):
            issues.append("qsgw_convergence: qsgw_gap_convergence.json audit sidecar must declare "
                          "the iteration rows and the qsgw_iterations.dat SHA-256")
    return issues


def completeness_issues(root: Path, sets: list[dict], case: dict) -> list[str]:
    """完整上传门槛；历史记录、科学诊断状态和missing注释均不构成豁免。"""
    issues = []
    by_id = {item["id"]: item for item in sets}
    prefix = f"data/calculations/{case.get('dimension')}/{case.get('material')}/{case.get('id')}/"
    groups = case.get("files", {})
    owned = {}
    case_directory = root / prefix
    evidence_paths = set()
    referenced_paths = set()
    for group in sorted(GROUPS):
        owned[group] = []
        for item in groups.get(group, []):
            path = item.get("path", "")
            if (not path.startswith(prefix)
                    or not (root / path).resolve().is_relative_to(case_directory.resolve())):
                issues.append(f"files.{group}: {path} must belong to the same calculation directory")
                continue
            try:
                _file(root, item, f"files.{group}: {path}",
                      allow_referenced=True)
            except ValueError as exc:
                issues.append(str(exc))
                continue
            owned[group].append(item)
            if item.get("tier") == "referenced":
                # referenced 档字节经 _payload_bytes 回源读取并按声明
                # SHA-256 校验；因此能带图溯源与 performance/auxiliary/
                # 属性证据都允许引用外部档案，验收强度不变。
                referenced_paths.add(path)
            if _payload_bytes(root, item, 1):
                evidence_paths.add(path)

    record_type = case.get("record_type", "band")
    qp_window = None
    try:
        _validate_workflow_contract(case, "record", evidence_paths)
    except ValueError as exc:
        issues.append(str(exc))
    else:
        if record_type == "large_system_gw":
            qp_window = case["workflow"].get("qp_state_window")

    if record_type == "reader_conversion":
        receipts = [item for item in owned["results"] if item.get("scientific_role") == "reader_conversion_receipt"]
        if len(receipts) != 1:
            issues.append("results: reader conversion requires one declared conversion receipt")
        else:
            try:
                receipt = json.loads(_payload_bytes(root, receipts[0]))
            except (ValueError, UnicodeError):
                receipt = None
            conversion = case.get("conversion", {})
            if (not isinstance(receipt, dict) or receipt.get("record_id") != case.get("id")
                    or receipt.get("scope") != case.get("scientific_scope", {}).get("statement")
                    or receipt.get("conversion", {}).get("verified_header") != conversion.get("reader_header")
                    or receipt.get("scientific_result") != {
                        "rpa_completed": False, "gw_completed": False,
                        "qp_table_present": False, "observable": None,
                    }
                    or receipt.get("associated_gw_run") != case.get("associated_gw_run")):
                issues.append("results: conversion receipt does not match the record scope, reader-v1 header, and associated GW provenance")
        return issues

    inputs = {}
    workflow = case.get("workflow")
    frontend = workflow.get("frontend", "abacus") if isinstance(workflow, dict) else "abacus"
    if frontend == "fhi_aims":
        # FHI-aims 记录以 control.in/geometry.in 为生产输入；librpa.in 仅在
        # LibRPA 参与执行（task 不是纯 aims GW）时才是同记录生产输入。
        input_names = ("control.in", "geometry.in")
        if not (isinstance(workflow, dict) and workflow.get("task") == "gw"):
            input_names += ("librpa.in",)
    else:
        input_names = ("INPUT", "KPT", "STRU", "librpa.in")
        # 脚本评估记录没有 LibRPA 任务输入；其 EcRPA 由归档脚本后处理得出。
        if isinstance(workflow, dict) and workflow.get("rpa_evaluation") == "archived_campaign_script":
            input_names = ("INPUT", "KPT", "STRU")
    for name in input_names:
        valid = []
        for item in owned["inputs"]:
            if not _input_name(item, name):
                continue
            text = _payload_bytes(root, item).decode("utf-8", errors="replace")
            if name == "INPUT":
                readable = bool(re.search(r"(?m)^\s*INPUT_PARAMETERS\s*$", text)
                                and re.search(r"(?m)^\s*calculation\s+\S+", text))
            elif name == "KPT":
                readable = bool(re.search(r"(?m)^\s*K_POINTS\s*$", text)
                                and re.search(r"(?m)^\s*(?:Gamma|MP|Line|Direct|Cartesian)\s*$", text)
                                and re.search(r"\d", text))
            elif name == "STRU":
                sections = _stru_sections(text)
                readable = bool(sections.get("ATOMIC_SPECIES") and sections.get("ATOMIC_POSITIONS"))
            elif name == "control.in":
                readable = bool(re.search(r"(?m)^\s*xc\s+\S+", text)
                                and re.search(r"(?m)^\s*k_grid\s+\d", text)
                                and re.search(r"(?m)^\s*species\s+[A-Z][a-z]?\s*$", text))
            elif name == "geometry.in":
                readable = bool(len(re.findall(r"(?m)^\s*lattice_vector\b", text)) == 3
                                and re.search(r"(?m)^\s*atom(?:_frac)?\s", text))
            else:
                readable = bool(re.search(r"(?m)^\s*task\s*=\s*\S+", text))
            if readable:
                valid.append((item, text))
        if not valid:
            issues.append(f"input {name}: missing readable declared production input in this calculation")
        inputs[name] = valid

    if isinstance(workflow, dict) and workflow.get("rpa_evaluation") == "archived_campaign_script":
        if not any(item.get("scientific_role") == "rpa_trace_log_evaluation"
                   for item in owned["results"] + owned["logs"]):
            issues.append("results: script-evaluated RPA records must archive the campaign evaluation script (scientific_role rpa_trace_log_evaluation)")

    if isinstance(workflow, dict) and workflow.get("response") == "delta_sternheimer":
        # 表格总结不能代替程序输出：生产链的 ABACUS stdout 必须归档；
        # 由 LibRPA 可执行程序求值 RPA 能量时，LibRPA 输出同样必须归档。
        declared = owned["inputs"] + owned["results"] + owned["logs"]
        if not any(item.get("scientific_role") == "abacus_program_stdout" for item in declared):
            issues.append("files.logs.delta_st.abacus_program_stdout: the delta-Sternheimer production chain must archive the ABACUS program output (scientific_role abacus_program_stdout); summary tables are not a substitute")
        if workflow.get("rpa_evaluation") != "archived_campaign_script":
            if not any(item.get("scientific_role") in ("librpa_program_stdout", "librpa_program_output")
                       for item in declared):
                issues.append("files.logs.delta_st.librpa_program_output: records whose RPA energy was evaluated by the LibRPA executable must archive the LibRPA program output (scientific_role librpa_program_stdout or librpa_program_output); summary tables are not a substitute")

    species = case.get("species", [])
    actual = {entry.get("element") for entry in species}
    required = _formula_elements(case.get("formula") if case.get("formula") is not None else case.get("material"))
    if not required:
        issues.append("species: formula/material must identify chemical elements")
    if required and actual - required:
        issues.append("species: exact bindings contain elements absent from formula/material")
    for element in sorted(required - actual):
        issues.append(f"species: missing exact binding for formula element {element}")
    if not species:
        issues.append("species: exact production PP/physical NAO/ABF bindings are required; candidates and missing notes are not bindings")
    if len(actual) != len(species):
        issues.append("species: duplicate element bindings are ambiguous")
    auxiliary = case.get("auxiliary_basis", {})
    generated_auxiliary = (isinstance(auxiliary, dict)
                           and auxiliary.get("mode") == "pca_generated")
    otf_auxiliary = (isinstance(auxiliary, dict)
                     and auxiliary.get("mode") == "otf_2c_lri_generated")
    prebuilt_auxiliary = (isinstance(auxiliary, dict)
                          and auxiliary.get("mode") == "prebuilt_abfs_pca")
    if frontend == "fhi_aims":
        required_roles = ("species_defaults",)
    elif generated_auxiliary or otf_auxiliary or prebuilt_auxiliary:
        required_roles = ("pp", "nao")
    else:
        required_roles = ("pp", "nao", "abf")
    payloads = {}
    for entry in species:
        element, set_id = entry.get("element"), entry.get("set_id")
        basis = by_id.get(set_id)
        if not set_id or basis is None or basis.get("element") != element:
            issues.append(f"species {element}: set_id must identify an exact same-element basis set")
            continue
        if entry.get("missing_roles"):
            issues.append(f"species {element}: missing_roles is not empty: {entry['missing_roles']}")
        payloads[element] = {}
        for role in required_roles:
            files = [item for item in basis["files"] if item.get("role") == role]
            if len(files) != 1:
                issues.append(f"species {element}: expected one unambiguous {role} payload, found {len(files)}")
                continue
            item = files[0]
            try:
                _file(root, item, f"species {element}: {role}")
            except ValueError as exc:
                issues.append(str(exc))
                continue
            payloads[element][role] = item
            generic_auxiliary = False
            if role == "abf":
                alias = entry.get("asset_aliases", {}).get("abf")
                if isinstance(alias, str) and re.fullmatch(r"ORBITAL_[0-9]+U\.abfs", alias):
                    for _, text in inputs["STRU"]:
                        sections = _stru_sections(text)
                        order = [line.split()[0] for line in sections.get("ATOMIC_SPECIES", [])]
                        auxiliaries = [line.split()[0] for line in sections.get("ABFS_ORBITAL", [])]
                        if (len(order) == len(auxiliaries) and order.count(element) == 1
                                and auxiliaries[order.index(element)] == alias):
                            generic_auxiliary = True
                            break
            if not _basis_payload(_payload_bytes(root, item, 128 * 1024), item, element,
                                  generic_auxiliary=generic_auxiliary):
                issues.append(f"species {element}: {role} payload is empty, unreadable, or does not identify its format/element")

    if frontend == "fhi_aims":
        # FHI-aims 绑定证明：geometry.in 原子标签与精确物种一致，且 control.in
        # 内联物种块与注册 payload 逐字节同哈希；不以文件名或目录猜测。
        for geo_item, text in inputs["geometry.in"]:
            labels = set(re.findall(r"(?m)^\s*atom(?:_frac)?\s+\S+\s+\S+\s+\S+\s+([A-Z][a-z]?)\s*$", text))
            if labels != actual:
                issues.append(f"geometry.in {geo_item['path']}: atom species labels do not match exact species")
        for element in sorted(actual):
            item = payloads.get(element, {}).get("species_defaults")
            if not item:
                continue
            payload_digest = item.get("sha256")
            matched = False
            for control_item, text in inputs["control.in"]:
                blocks = _aims_species_blocks(text)
                if (element in blocks
                        and hashlib.sha256(blocks[element].encode("utf-8")).hexdigest() == payload_digest):
                    matched = True
                    break
            if not matched:
                issues.append(f"control.in: {element} species defaults block does not hash-match the bound species_defaults payload")
    else:
        declared_roles = set()
        for stru_item, text in inputs["STRU"]:
            sections = _stru_sections(text)
            rows = [line.split() for line in sections.get("ATOMIC_SPECIES", [])]
            order = [row[0] for row in rows if row]
            atom_reference = stru_item.get("scientific_role") == "abacus_stru_atom_reference"
            if atom_reference:
                if len(order) != 1 or set(order) - actual:
                    issues.append(f"STRU {stru_item['path']}: atom-reference species must be one element of the exact species")
            elif set(order) != actual:
                issues.append(f"STRU {stru_item['path']}: ATOMIC_SPECIES elements do not match exact species")
            declarations = {"pp": [row[2] if len(row) > 2 else "" for row in rows]}
            for role, section in (("nao", "NUMERICAL_ORBITAL"), ("abf", "ABFS_ORBITAL")):
                if section in sections:
                    declarations[role] = [line.split()[0] for line in sections[section]]
            declared_roles.update(declarations)
            if generated_auxiliary:
                threshold = auxiliary.get("threshold")
                evidence = set(auxiliary.get("evidence", []))
                values = []
                for input_item, input_text in inputs["INPUT"]:
                    if input_item["path"] not in evidence:
                        continue
                    values.extend(float(value) for value in re.findall(
                        r"(?im)^\s*exx_pca_threshold\s+(\S+)", input_text
                    ) if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", value))
                if len(values) != 1 or not math.isclose(values[0], threshold, rel_tol=1e-12, abs_tol=0.0):
                    issues.append("auxiliary_basis: exx_pca_threshold must be uniquely recorded in the evidence-targeted production INPUT and match provenance")
                if "ABFS_ORBITAL" in sections:
                    issues.append(f"STRU {stru_item['path']}: PCA-generated auxiliary provenance cannot also declare ABFS_ORBITAL")
            if otf_auxiliary:
                threshold = auxiliary.get("threshold")
                evidence = set(auxiliary.get("evidence", []))
                modes = []
                values = []
                for input_item, input_text in inputs["INPUT"]:
                    if input_item["path"] not in evidence:
                        continue
                    modes.extend(m.lower() for m in re.findall(r"(?im)^\s*exx_abfs_mode\s+(\S+)", input_text))
                    values.extend(float(value) for value in re.findall(
                        r"(?im)^\s*exx_otf_eps_cut\s+(\S+)", input_text
                    ) if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", value))
                if "otf_2c_lri" not in modes:
                    issues.append("auxiliary_basis: exx_abfs_mode otf_2c_lri must be recorded in the evidence-targeted production INPUT")
                if values and not math.isclose(values[-1], threshold, rel_tol=1e-12, abs_tol=0.0):
                    issues.append("auxiliary_basis: exx_otf_eps_cut in evidence-targeted production INPUT does not match provenance")
                if not values and not math.isclose(1e-6, threshold, rel_tol=1e-12, abs_tol=0.0):
                    issues.append("auxiliary_basis: default exx_otf_eps_cut (1e-6) does not match provenance")
                if "ABFS_ORBITAL" in sections:
                    issues.append(f"STRU {stru_item['path']}: OTF 2c-LRI auxiliary provenance cannot also declare ABFS_ORBITAL")
            if prebuilt_auxiliary:
                if "abf" not in declarations:
                    issues.append(f"STRU {stru_item['path']}: prebuilt ABFS auxiliary provenance requires ABFS_ORBITAL declarations")
            for role, names in declarations.items():
                if len(names) != len(order) or any(not name for name in names):
                    issues.append(f"STRU {stru_item['path']}: {role} declarations do not cover ATOMIC_SPECIES")
                for element, name in zip(order, names):
                    item = payloads.get(element, {}).get(role)
                    entry = next((entry for entry in species if entry.get("element") == element), {})
                    if not item:
                        continue
                    aliases = entry.get("asset_aliases", {})
                    proved = {aliases.get(role)} if isinstance(aliases, dict) else set()
                    # 仅原始记录的label/original_name能证明同哈希名称复用；描述性catalog别名不参与。
                    for basis in sets:
                        if basis.get("element") != element:
                            continue
                        for other in basis["files"]:
                            if other.get("role") == role and other.get("sha256") == item.get("sha256"):
                                proved.update(other.get(field) for field in ("label", "original_name"))
                    # 可移植相对路径也可直接指向已校验的精确资产；不以basename猜测。
                    reference = PurePosixPath(name)
                    exact_path = (not reference.is_absolute()
                                  and (root / stru_item["path"]).parent.joinpath(*reference.parts).resolve()
                                  == (root / item["path"]).resolve())
                    if name not in proved and not exact_path:
                        issues.append(f"STRU {stru_item['path']}: {element} {role} original name {name!r} is not proven for the bound payload hash")
        for role in required_roles:
            if role != "pp" and inputs["STRU"] and role not in declared_roles:
                issues.append(f"STRU: at least one production STRU must declare exact {role} payloads")

        if prebuilt_auxiliary:
            evidence = set(auxiliary.get("evidence", []))
            preorth_pinned = False
            for input_item, input_text in inputs["INPUT"]:
                if input_item["path"] not in evidence:
                    continue
                if re.search(r"(?m)^\s*rpa_abfs_preorth\s+\S+", input_text):
                    preorth_pinned = True
            if not preorth_pinned:
                issues.append("auxiliary_basis: prebuilt ABFS provenance requires the evidence-targeted production INPUT to pin rpa_abfs_preorth")

    workflow = case.get("workflow")
    frontend = workflow.get("frontend", "abacus") if isinstance(workflow, dict) else "abacus"
    # 纯 FHI-aims GW 记录没有运行 LibRPA；未参与的软件不做身份要求。
    # 脚本评估的分子 Delta-ST 记录同样没有 LibRPA 可执行文件身份。
    script_evaluated = (frontend == "abacus" and isinstance(workflow, dict)
                        and workflow.get("rpa_evaluation") == "archived_campaign_script")
    apps = [frontend]
    if not (frontend == "fhi_aims" and isinstance(workflow, dict) and workflow.get("task") == "gw") and not script_evaluated:
        apps.append("librpa")
    for name in apps:
        app = case.get("software", {}).get(name, {})
        if not _immutable_software_identity(app):
            issues.append(
                f"software.{name}.identity: full immutable commit or executable SHA-256 is required"
            )

    if record_type == "large_system_gw":
        qp_tables = []
        for item in owned["results"] + owned["logs"]:
            summary = _qp_table_summary(_payload_bytes(root, item), qp_window)
            if summary:
                qp_tables.append((item, summary))
        if len(qp_tables) != 1:
            issues.append("results: large-system GW requires one complete finite QP table followed by successful LibRPA completion")
        else:
            item, summary = qp_tables[0]
            scale = case.get("computational_scale", {})
            for field in ("state_count", "occupied_states", "unoccupied_states"):
                if scale.get(field) != summary[field]:
                    issues.append(f"computational_scale.{field}: does not match the complete QP table")
            for methods, expected, label in (({"PBE", "DFT", "KS"}, summary["pbe_gap_ev"], "PBE"),
                                             ({"G0W0", "GW"}, summary["gw_gap_ev"], "G0W0")):
                matches = _finite_property(case, key="sampled_grid_gap_ev", methods=methods,
                                           unit="eV", evidence_path=item["path"])
                if (len(matches) != 1 or not math.isclose(matches[0]["value"], expected,
                                                          rel_tol=0.0, abs_tol=5e-5)
                        or not re.search(r"(?:gamma|Γ).*regular.grid|regular.grid.*(?:gamma|Γ)",
                                         str(matches[0].get("definition", "")), re.I)):
                    issues.append(f"properties: {label} requires a finite sampled_grid_gap_ev matching the QP table and an explicit Γ regular-grid definition")
        if not owned["results"]:
            issues.append("results: large-system GW requires a declared final result file")
        if not owned["logs"]:
            issues.append("logs: large-system GW requires completion and resource logs")
    elif record_type == "rpa_energy":
        if not owned["results"]:
            issues.append("results: RPA energy requires a declared final result file")
        if not owned["logs"]:
            issues.append("logs: RPA energy requires completion and resource logs")
        rpa_matches = []
        for prop in case.get("properties", []):
            value = prop.get("value")
            evidence = prop.get("evidence", [])
            if (prop.get("key") == "rpa_correlation_energy"
                    and prop.get("status") in {"reported", "validated", "provisional"}
                    and prop.get("unit") == "Ha"
                    and not isinstance(value, bool) and isinstance(value, (int, float))
                    and math.isfinite(value)
                    and isinstance(evidence, list) and evidence
                    and all(isinstance(path, str) and path in evidence_paths for path in evidence)):
                rpa_matches.append(prop)
        if not rpa_matches:
            issues.append("properties: rpa_correlation_energy requires a finite Ha value with valid same-record evidence")
    else:
        methods = {}
        for item in owned["results"]:
            method = _band_method(item)
            if method:
                methods.setdefault(method, set())
                if _numeric_bands(_payload_bytes(root, item)):
                    methods[method].add(item["path"])
                else:
                    issues.append(f"results: {method} band data is empty, unreadable, or has inconsistent row widths: {item['path']}")
        if not methods:
            issues.append("results: at least one actual KS/PBE/DFT, EXX, or GW band result is required")
        band_paths = set().union(*methods.values()) if methods else set()
        if not any(_band_figure(_payload_bytes(root, item), item, band_paths,
                                evidence_paths | referenced_paths)
                   for item in owned["figures"]):
            issues.append("figures: a readable nonempty band figure (SVG/PNG/PDF) with valid same-record band provenance is required")

        for method, paths in sorted(methods.items()):
            valid = False
            for prop in case.get("properties", []):
                value = prop.get("value")
                evidence = prop.get("evidence", [])
                if (_method(prop.get("method")) != method or prop.get("status") not in {"reported", "validated", "provisional"}
                        or prop.get("unit") != "eV" or isinstance(value, bool)
                        or not isinstance(value, (int, float)) or not math.isfinite(value)
                        or not isinstance(evidence, list) or not paths.intersection(evidence)
                        or not all(isinstance(path, str) and path in evidence_paths for path in evidence)):
                    continue
                key = prop.get("key", "")
                definition = " ".join(str(prop.get(field, "")) for field in ("key", "label", "definition", "scope", "observable"))
                restricted = (re.search(r"gap", definition, re.I)
                              and re.search(r"restricted|raw.band|frontier", definition, re.I)
                              and re.search(r"path|selected", definition, re.I)
                              and isinstance(prop.get("definition") or prop.get("scope"), str)
                              and bool((prop.get("definition") or prop.get("scope")).strip()))
                sampled_path = (bool(re.search(r"gap", definition, re.I))
                                and bool(re.search(r"path|sampled", definition, re.I))
                                and (bool(re.fullmatch(r"(?:sampled_)?path_gap(?:_ev)?", key))
                                     or bool(re.search(r"(?:sampled|archived|restricted).*path.*gap|path.*band.*gap", definition, re.I))))
                metal_band = (case.get("material_class") == "metal" and key == METAL_BAND_PROPERTY
                              and bool(re.search(r"fermi", definition, re.I))
                              and bool(re.search(r"band", definition, re.I)))
                if key == "band_gap" or restricted or sampled_path or metal_band:
                    valid = True
                    break
            if not valid:
                issues.append(f"properties: {method} requires a nonfailed finite eV band_gap or explicitly restricted/path gap observable with valid same-method band evidence")
    issues.extend(_qsgw_convergence_issues(root, case, owned, evidence_paths | referenced_paths))
    return issues


def load_historical_software_exceptions(root: Path) -> set[tuple[str, str]]:
    """读取固定历史软件身份基线；缺失基线意味着不豁免任何记录。"""
    path = root / HISTORICAL_SOFTWARE_EXCEPTIONS
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"historical software exception baseline is unreadable: {exc}")
    records = data.get("records") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("schema_version") != 1
            or data.get("policy") != "grandfathered_missing_software_identity"
            or not isinstance(records, list)):
        _fail("historical software exception baseline has an invalid schema or policy")
    pairs = set()
    for index, entry in enumerate(records):
        case_id = entry.get("id") if isinstance(entry, dict) else None
        software = entry.get("software") if isinstance(entry, dict) else None
        if (not isinstance(case_id, str) or not case_id.strip()
                or not isinstance(software, list) or not software):
            _fail(f"historical software exception baseline records[{index}] is invalid")
        for name in software:
            if name not in SOFTWARE_NAMES:
                _fail(f"historical software exception baseline records[{index}] has unknown software {name!r}")
            pair = (case_id, name)
            if pair in pairs:
                _fail(f"historical software exception baseline duplicates {case_id}/{name}")
            pairs.add(pair)
    if data.get("frozen_issue_count") != len(pairs):
        _fail("historical software exception baseline frozen_issue_count does not match its exact entries")
    return pairs


def _issue_categories(issues: list[str]) -> dict[str, list[str]]:
    missing = {}
    for issue in issues:
        category = issue.split(":", 1)[0].split(" ", 1)[0].split(".", 1)[0].lower()
        category = {"input": "inputs", "stru": "basis_binding", "species": "basis_binding"}.get(category, category)
        missing.setdefault(category, []).append(issue)
    return missing


def load_historical_program_output_exceptions(root: Path) -> set[tuple[str, str]]:
    """读取固定历史程序输出基线；缺失基线意味着不豁免任何记录。

    与软件身份基线同构：条目冻结、精确到 (记录, 角色)；一旦真实输出归档、
    对应 issue 消失，残留条目即 stale 并阻断完整性，必须在同一变更中删除。"""
    path = root / HISTORICAL_PROGRAM_OUTPUT_EXCEPTIONS
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"historical program output exception baseline is unreadable: {exc}")
    records = data.get("records") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("schema_version") != 1
            or data.get("policy") != "grandfathered_missing_delta_st_program_output"
            or not isinstance(records, list)):
        _fail("historical program output exception baseline has an invalid schema or policy")
    pairs = set()
    for index, entry in enumerate(records):
        case_id = entry.get("id") if isinstance(entry, dict) else None
        roles = entry.get("missing_roles") if isinstance(entry, dict) else None
        if (not isinstance(case_id, str) or not case_id.strip()
                or not isinstance(roles, list) or not roles):
            _fail(f"historical program output exception baseline records[{index}] is invalid")
        for role in roles:
            if role not in DELTA_ST_OUTPUT_ROLES:
                _fail(f"historical program output exception baseline records[{index}] has unknown role {role!r}")
            pair = (case_id, role)
            if pair in pairs:
                _fail(f"historical program output exception baseline duplicates {case_id}/{role}")
            pairs.add(pair)
    if data.get("frozen_issue_count") != len(pairs):
        _fail("historical program output exception baseline frozen_issue_count does not match its exact entries")
    return pairs


def completeness_report(root: Path, sets: list[dict], cases: list[dict]) -> dict:
    """保留原始缺项，同时将固定历史软件身份基线与CI阻断结果分开。"""
    integrity_issues = []
    try:
        exceptions = load_historical_software_exceptions(root)
    except ValueError as exc:
        exceptions = set()
        integrity_issues.append(f"software exception baseline: {exc}")
    try:
        output_exceptions = load_historical_program_output_exceptions(root)
    except ValueError as exc:
        output_exceptions = set()
        integrity_issues.append(f"program output exception baseline: {exc}")
    try:
        validate(root, sets, cases)
    except ValueError as exc:
        integrity_issues.append(str(exc))
    raw_records = []
    raw_pairs = set()
    raw_output_pairs = set()
    case_ids = {case.get("id") for case in cases}
    for index, case in enumerate(cases):
        try:
            issues = completeness_issues(root, sets, case)
        except (KeyError, TypeError, AttributeError) as exc:
            if not integrity_issues:
                raise
            issues = [f"integrity: invalid schema prevents completeness audit: {exc}"]
        for issue in integrity_issues:
            if issue.startswith(f"cases[{index}]"):
                issues.insert(0, f"integrity: {issue}")
        for issue in issues:
            match = SOFTWARE_IDENTITY_ISSUE.fullmatch(issue)
            if match:
                raw_pairs.add((case.get("id"), match.group(1)))
            output_match = DELTA_ST_PROGRAM_OUTPUT_ISSUE.match(issue)
            if output_match:
                raw_output_pairs.add((case.get("id"), output_match.group(1)))
        raw_records.append((case, issues))
    if not integrity_issues:
        for case_id, name in sorted(exceptions):
            if case_id not in case_ids:
                integrity_issues.append(
                    f"software exception baseline: unknown calculation {case_id}/{name}"
                )
            elif (case_id, name) not in raw_pairs:
                integrity_issues.append(
                    f"software exception baseline: stale entry {case_id}/{name}"
                )
        for case_id, role in sorted(output_exceptions):
            if case_id not in case_ids:
                integrity_issues.append(
                    f"program output exception baseline: unknown calculation {case_id}/{role}"
                )
            elif (case_id, role) not in raw_output_pairs:
                integrity_issues.append(
                    f"program output exception baseline: stale entry {case_id}/{role}"
                )
    baseline_valid = not integrity_issues
    records = []
    categories = {}
    issue_count = 0
    accepted_count = 0
    blocking_count = 0
    for case, issues in raw_records:
        accepted, blocking = [], []
        for issue in issues:
            match = SOFTWARE_IDENTITY_ISSUE.fullmatch(issue)
            output_match = DELTA_ST_PROGRAM_OUTPUT_ISSUE.match(issue)
            if baseline_valid and match and (case.get("id"), match.group(1)) in exceptions:
                accepted.append(issue)
            elif (baseline_valid and output_match
                    and (case.get("id"), output_match.group(1)) in output_exceptions):
                accepted.append(issue)
            else:
                blocking.append(issue)
        missing = _issue_categories(issues)
        blocking_missing = _issue_categories(blocking)
        for category, values in missing.items():
            counts = categories.setdefault(category, {"cases": 0, "issues": 0})
            counts["cases"] += 1
            counts["issues"] += len(values)
        issue_count += len(issues)
        accepted_count += len(accepted)
        blocking_count += len(blocking)
        records.append({"id": case["id"], "material": case.get("material"),
                        "dimension": case.get("dimension"),
                        "status": "incomplete" if issues else "complete",
                        "gate_status": "blocked" if blocking else "accepted",
                        "issues": issues, "accepted_issues": accepted, "blocking_issues": blocking,
                        "missing_categories": missing, "blocking_categories": blocking_missing})
    incomplete = sum(record["status"] == "incomplete" for record in records)
    blocking_cases = sum(record["gate_status"] == "blocked" for record in records)
    gate_status = "blocked" if blocking_cases or integrity_issues else "complete"
    return {"schema_version": 2, "status": "blocked" if incomplete or integrity_issues else "complete",
            "gate_status": gate_status, "integrity_issues": integrity_issues,
            "software_exception_baseline": HISTORICAL_SOFTWARE_EXCEPTIONS.as_posix(),
            "program_output_exception_baseline": HISTORICAL_PROGRAM_OUTPUT_EXCEPTIONS.as_posix(),
            "stats": {"total": len(records), "complete": len(records) - incomplete,
                      "incomplete": incomplete, "issue_count": issue_count,
                      "accepted_exception_count": accepted_count,
                      "blocking_case_count": blocking_cases,
                      "blocking_issue_count": blocking_count,
                      "missing_categories": dict(sorted(categories.items()))},
            "cases": records}


def check_completeness(root: Path, sets: list[dict], cases: list[dict], report: dict | None = None) -> None:
    """仅固定历史基线（软件身份、delta-st 程序输出）可被接受；所有新缺项继续阻断。"""
    report = report if report is not None else completeness_report(root, sets, cases)
    if report["gate_status"] == "blocked":
        details = "\n".join(
            f"{case['id']}:\n" + "\n".join(f"  - {issue}" for issue in case["blocking_issues"])
            for case in report["cases"] if case["blocking_issues"]
        )
        integrity = "\n".join(report["integrity_issues"])
        raise ValueError(
            f"archive CI gate FAILED: {report['stats']['blocking_case_count']}/{len(cases)} calculations have blocking issues\n"
            + "\n".join(value for value in (integrity, details) if value)
        )


def load_records(root: Path) -> tuple[list[dict], list[dict]]:
    sets, cases = [], []
    for path in sorted((root / "data/elements").glob("*/sets/*/set.json")):
        sets.append(json.loads(path.read_text(encoding="utf-8")))
    for path in sorted((root / "data/calculations").glob("*/*/*/record.json")):
        cases.append(json.loads(path.read_text(encoding="utf-8")))
    return sets, cases


def _is_aims_species_defaults(item: dict) -> bool:
    """FHI-aims 物种默认基（species_defaults 角色）是 aims 自身的分级体系
    （如 intermediate_gw）；注册表与哈希绑定校验照旧使用它们，但它们不进入
    公共基组库目录——公共目录只收录 ABACUS 的赝势/物理轨道/辅助基记录。"""
    return any(file_item.get("role") == "species_defaults" for file_item in item.get("files", []))


def _public_entry(item: dict) -> dict:
    """publication 字段随可发布性概念一并从公共目录移除；归档注册表原样保留。"""
    return {key: value for key, value in item.items() if key != "publication"}


RECORD_GLOB = "data/calculations/*/*/*/record.json"
SET_GLOB = "data/elements/*/sets/*/set.json"
# 上传来源只认 git 历史里“首次加入该 record.json / set.json 的提交”。它由 scripts/build_upload_index.py
# 在发布站点时生成到 database/upload-index.json，不进入提交的目录：一条记录的提交号只有在
# 该记录提交之后才存在，写进提交的目录文件会让每条新记录的目录永远过期。
UPLOAD_LOG_FIELDS = ("commit", "authored_at", "committed_at", "author", "author_email")
UPLOAD_LOG_FORMAT = "%x00" + "%x01".join(["%H", "%aI", "%cI", "%an", "%ae"])
UPLOAD_AUTHOR_ALIASES = Path("data/upload-author-aliases.json")
UPLOAD_GITHUB_ACCOUNTS = Path("data/upload-github-accounts.json")
# GitHub 的登录名：字母、数字、连字符，最长 39 个字符。
GITHUB_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
# GitHub 为账号提供的匿名提交邮箱；登录名直接写在地址里，无需对照表。
GITHUB_NOREPLY_EMAIL = re.compile(r"^(?:\d+\+)?([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)@users\.noreply\.github\.com$")
GITHUB_REMOTE = re.compile(r"^(?:git@github\.com:|https?://github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def parse_upload_log(text: str) -> dict[str, dict]:
    """把 ``git log --diff-filter=A --name-only`` 的输出整理成
    ``{记录路径: {commit, authored_at, committed_at, author, author_email}}``。

    git 从新到旧输出；同一路径被删除后再次加入时保留最新的一次加入，
    因为那就是当前这份记录进入数据库的时刻。"""
    added: dict[str, dict] = {}
    for chunk in text.split("\x00"):
        if not chunk.strip("\n"):
            continue
        header, _, names = chunk.partition("\n")
        fields = header.strip("\n").split("\x01")
        if len(fields) != len(UPLOAD_LOG_FIELDS):
            raise ValueError("unexpected git log record while reading upload provenance")
        entry = dict(zip(UPLOAD_LOG_FIELDS, fields))
        # Git prints a UTC offset of zero as "Z" (typical for commits made in a
        # UTC environment); store every instant with a numeric offset instead.
        for field in ("authored_at", "committed_at"):
            if entry[field].endswith("Z"):
                entry[field] = entry[field][:-1] + "+00:00"
        for name in names.splitlines():
            name = name.strip()
            if name and name not in added:
                added[name] = entry
    return added


def load_upload_author_aliases(root: Path) -> dict[str, str]:
    """读取 ``data/upload-author-aliases.json``：git 历史里的作者名 → 展示名。

    已公开提交的作者名无法改写；对照表只改变目录里的展示名，
    原始的 git 作者名仍以 ``git_author`` 保留在每条记录旁。"""
    path = root / UPLOAD_AUTHOR_ALIASES
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    authors = data.get("authors") if isinstance(data, dict) else None
    if not isinstance(authors, dict) or not all(
            isinstance(key, str) and key and isinstance(value, str) and value for key, value in authors.items()):
        raise ValueError(f"{UPLOAD_AUTHOR_ALIASES}: expected a non-empty string mapping under 'authors'")
    return dict(authors)


def load_upload_github_accounts(root: Path) -> dict[str, str]:
    """读取 ``data/upload-github-accounts.json``：git 作者邮箱 → GitHub 账号。

    条目页展示的贡献者是该条目加入仓库时那次提交对应的 GitHub 账号。
    提交里只记录作者名和邮箱；使用 GitHub 匿名邮箱的提交可以直接从邮箱
    得到账号，其余邮箱在这里登记。"""
    path = root / UPLOAD_GITHUB_ACCOUNTS
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    accounts = data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(accounts, dict) or not all(
            isinstance(key, str) and key and isinstance(value, str) and GITHUB_LOGIN.fullmatch(value)
            for key, value in accounts.items()):
        raise ValueError(f"{UPLOAD_GITHUB_ACCOUNTS}: expected a mapping of author emails to GitHub logins under 'accounts'")
    return dict(accounts)


def github_account(name: str, email: str, accounts: dict[str, str]) -> str | None:
    """返回提交作者对应的 GitHub 账号；无法确定时返回 None。"""
    noreply = GITHUB_NOREPLY_EMAIL.fullmatch(email.strip())
    if noreply:
        return noreply.group(1)
    account = accounts.get(email.strip())
    return account if account and GITHUB_LOGIN.fullmatch(account) else None


def upload_provenance(root: Path, cases: list[dict], *, skip_uncommitted: bool = False) -> tuple[dict[str, dict], str | None]:
    """返回 ``({记录 id: 上传来源}, 仓库的 GitHub 地址或 None)``。

    计算记录（``record.json``）和基组记录（``set.json``）都按首次加入它的
    提交登记：提交号、作者与提交时间、作者名，以及作者对应的 GitHub 账号
    ``github``。只有仓库根目录带 ``.git`` 时才查询历史，并且要求每条记录
    都能找到来源提交；测试用的临时目录没有 git，此时返回空结果，不当作错误。
    历史不完整（浅克隆）时旧记录会查不到来源，这同样是错误而不是
    “暂无信息”——CI 与推送前的本地检查都必须使用完整历史。
    ``cases`` 列出应当有上传来源的记录 id（计算记录与基组记录）。
    ``skip_uncommitted=True`` 时，尚未进入 HEAD 的新记录不查询来源
    （本地预览用）；已提交却查不到来源的记录仍然报错。"""
    if not (root / ".git").exists():
        return {}, None
    record_paths = {}
    for pattern, key in (("data/calculations/*/*/*/record.json", "id"), ("data/elements/*/sets/*/set.json", "id")):
        for path in sorted(root.glob(pattern)):
            record_paths[path.relative_to(root).as_posix()] = json.loads(path.read_text(encoding="utf-8")).get(key)
    globs = [f":(glob){RECORD_GLOB}", f":(glob){SET_GLOB}"]
    result = subprocess.run(
        ["git", "-C", str(root), "log", "--diff-filter=A", "--no-renames", f"--format={UPLOAD_LOG_FORMAT}",
         "--name-only", "--", *globs],
        capture_output=True, encoding="utf-8", check=False,
    )
    if result.returncode != 0:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                              capture_output=True, encoding="utf-8", check=False)
        if head.returncode == 0:
            raise ValueError(f"could not read the git history for upload provenance: {result.stderr.strip()}")
        # A repository without any commit has an empty history, which the
        # missing-provenance check below reports for every record.
        result.stdout = ""
    added = parse_upload_log(result.stdout)
    tracked = set()
    if skip_uncommitted:
        tree = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", "HEAD", "--", *globs],
                              capture_output=True, encoding="utf-8", check=False)
        tracked = set(tree.stdout.split()) if tree.returncode == 0 else set()
    accounts = load_upload_github_accounts(root)
    aliases = load_upload_author_aliases(root)
    provenance = {}
    unattributed = []
    for path, record_id in sorted(record_paths.items()):
        entry = added.get(path)
        if entry is None and skip_uncommitted and path not in tracked:
            continue
        if entry is None:
            shallow = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
                                     capture_output=True, encoding="utf-8", check=False)
            hint = " The history is a shallow clone; fetch the full history first." if shallow.stdout.strip() == "true" else ""
            raise ValueError(f"{record_id or path}: upload provenance is missing because no commit that added {path} was found in the git history.{hint}")
        if record_id in provenance:
            raise ValueError(f"{record_id}: two records share this id, so their upload provenance cannot be told apart")
        email = entry["author_email"]
        account = github_account(entry["author"], email, accounts)
        if account is None:
            unattributed.append(f"{record_id} (commit author {entry['author']} <{email}>)")
        # The author email is only looked up here; the published index carries names and accounts.
        provenance[record_id] = {
            **{key: entry[key] for key in ("commit", "authored_at", "committed_at")},
            "git_author": entry["author"], "author": aliases.get(entry["author"], entry["author"]), "github": account,
        }
    if unattributed:
        raise ValueError(
            "the GitHub account of the commit author is unknown for: " + ", ".join(sorted(unattributed))
            + f". Add the author's email and GitHub login to {UPLOAD_GITHUB_ACCOUNTS} so every record page can name its contributor.")
    remote = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"],
                            capture_output=True, encoding="utf-8", check=False)
    match = GITHUB_REMOTE.match(remote.stdout.strip()) if remote.returncode == 0 else None
    repository = f"https://github.com/{match.group(1)}" if match else None
    missing = [case.get("id") for case in cases if case.get("id") not in provenance]
    if missing and not skip_uncommitted:
        raise ValueError(f"upload provenance is missing for: {', '.join(sorted(map(str, missing)))}")
    return provenance, repository


SPIN_ORBIT_INPUT = re.compile(r"(?im)^[ \t]*lspinorb[ \t]+1\b")
SPIN_POLARIZED_INPUT = re.compile(r"(?im)^[ \t]*nspin[ \t]+2\b")
AIMS_COLLINEAR_SPIN = re.compile(r"(?im)^[ \t]*spin[ \t]+collinear\b")
ABACUS_FUNCTIONAL_INPUT = re.compile(r"(?im)^[ \t]*(?:xc|dft_functional)[ \t]+([A-Za-z0-9_.-]+)")
AIMS_FUNCTIONAL_INPUT = re.compile(r"(?im)^[ \t]*xc[ \t]+([A-Za-z0-9_.-]+)")
FUNCTIONAL_NAMES = {"pbe": "PBE", "lda": "LDA", "gga": "GGA", "pbesol": "PBEsol", "scan": "SCAN", "hse": "HSE"}
ABACUS_CONTROL_NAMES = re.compile(r"INPUT(?:_(?:scf|nscf|band|band_path|path|df))?")


def _mean_field_functional(root: Path, case: dict) -> str | None:
    """目录级泛函标注只认归档控制文件里的显式声明：
    ABACUS INPUT 系列的 xc/dft_functional 行，或 FHI-aims control.in 的 xc 行。
    多个控制文件声明一致才返回规范名；未知 token 或相互冲突返回 None，
    前端回退到属性 method 或泛型 DFT，绝不猜。"""
    found = set()
    for entry in (case.get("files") or {}).get("inputs", []):
        name = PurePosixPath(str(entry.get("path", ""))).name.split("__")[-1]
        if not (ABACUS_CONTROL_NAMES.fullmatch(name) or name == "control.in"):
            continue
        try:
            text = _payload_bytes(root, entry).decode("utf-8", errors="replace")
        except OSError:
            continue
        pattern = AIMS_FUNCTIONAL_INPUT if name == "control.in" else ABACUS_FUNCTIONAL_INPUT
        found.update(match.group(1).lower() for match in pattern.finditer(text))
    canonical = {FUNCTIONAL_NAMES.get(value) for value in found} - {None}
    return canonical.pop() if len(canonical) == 1 else None


def _declared_input_texts(root: Path, case: dict) -> list[str]:
    texts = []
    for entry in (case.get("files") or {}).get("inputs", []):
        try:
            texts.append(_payload_bytes(root, entry).decode("utf-8", errors="replace"))
        except OSError:
            continue
    return texts


def _spin_orbit_enabled(root: Path, case: dict) -> bool:
    """目录级 SOC 标注只认归档输入文件里的显式开关：
    ABACUS INPUT 的 lspinorb 1，或 FHI-aims control.in 的 include_spin_orbit。
    noncolin/nspin 只描述磁性通道设置，不等于 SOC，不触发标注。"""
    return any(SPIN_ORBIT_INPUT.search(text) or "include_spin_orbit" in text
               for text in _declared_input_texts(root, case))


def _spin_polarized_enabled(root: Path, case: dict) -> bool:
    """目录级自旋极化标注只认共线双通道的显式开关：
    ABACUS INPUT 的 nspin 2，或 FHI-aims control.in 的 spin collinear。
    非共线/spinor 设置（noncolin、nspin 4、spin noncollinear）不触发本标注；
    开了 SOC 的 spinor 记录由 spin_orbit 标注覆盖。"""
    return any(SPIN_POLARIZED_INPUT.search(text) or AIMS_COLLINEAR_SPIN.search(text)
               for text in _declared_input_texts(root, case))


# Several independently uploaded calculations can share one material and even
# one structure yet disagree because of their settings. Publish the settings
# that the archived control files actually declare, so the frontend can diff
# them instead of making the reader open several INPUT files.
# Only whitelisted physical/numerical keys are kept: paths, filenames and
# parallelization flags are not calculation differences and would bloat the
# public catalog. When several control files declare one key differently, all
# distinct values are kept rather than guessing which one took effect.
SETUP_PARAMETERS = frozenset({
    # Mean-field starting point and SCF
    "dft_functional", "xc", "ecutwfc", "nbands", "nspin", "lspinorb",
    "basis_type", "ks_solver", "scf_thr",
    # Exact exchange / auxiliary basis
    "exx_abfs_mode", "exx_otf_eps_cut", "exx_hybrid_step",
    # LibRPA GW / QSGW controls
    "task", "nfreq", "n_params_anacon", "option_dielect_func",
    "use_soc", "use_2d_dielectric", "use_shrink_abfs", "use_fullcoul_eps",
    "qsgw_update_hartree", "qsgw_max_iter", "qsgw_min_iter",
    "qsgw_vxc_basis", "qsgw_mixing_beta", "qsgw_convergence_tolerance_ev",
    "qsgw_output_qp",
})
SETUP_CONTROL_NAMES = re.compile(r"INPUT(?:_(?:scf|nscf|band|band_path|path|df))?")
SETUP_KEY_VALUE = re.compile(r"(?m)^[ \t]*([A-Za-z_][A-Za-z0-9_.]*)[ \t]*(?:=[ \t]*|[ \t]+)([^\s#]+)")


def _declared_setup(root: Path, case: dict) -> dict:
    """Physical settings explicitly declared in archived control files."""
    found: dict[str, list[str]] = {}
    for entry in (case.get("files") or {}).get("inputs", []):
        name = PurePosixPath(str(entry.get("path", ""))).name.split("__")[-1]
        if not (SETUP_CONTROL_NAMES.fullmatch(name) or name.endswith(".in")):
            continue
        try:
            text = _payload_bytes(root, entry).decode("utf-8", errors="replace")
        except OSError:
            continue
        for match in SETUP_KEY_VALUE.finditer(text):
            key, value = match.group(1), match.group(2)
            if key not in SETUP_PARAMETERS or value.startswith("<"):
                continue
            values = found.setdefault(key, [])
            if value not in values:
                values.append(value)
    return {key: values[0] if len(values) == 1 else values
            for key, values in sorted(found.items())}


# A control file is not the only place a setting survives. Structured catalog
# fields, provenance receipts and small stdout logs carry the same physics for
# historical imports whose full inputs were not retained. Recover those here,
# deterministically and separately from declarations, so the UI can say where
# a value came from and never has to guess one.
SETUP_NOTE_PAIRS = re.compile(r"\b(exx_abfs_mode|exx_otf_eps_cut|exx_otf_lcap|n_aux)\s*=\s*([A-Za-z0-9_.+-]+)")
SETUP_LIBRPA_HASH = re.compile(r"Source code Git hash\s*:\s*([0-9a-f]{7,40})")
SETUP_ABACUS_COMMIT = re.compile(r"Commit:\s*([0-9a-f]{7,40})")
SETUP_SMALL_LOG_BYTES = 262144
SETUP_DERIVED_KEYS = frozenset({
    "k_mesh", "nfreq", "nspin", "use_soc", "aux_basis_mode",
    "exx_abfs_mode", "exx_otf_eps_cut", "qsgw_iterations_completed",
    "qsgw_max_iter", "pseudopotentials", "librpa_git_hash", "abacus_commit",
})


def _json_payload(root: Path, entry: dict):
    try:
        return json.loads(_payload_bytes(root, entry).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None


def _mesh_label(value) -> str | None:
    if isinstance(value, list) and len(value) == 3 and all(isinstance(v, int) for v in value):
        return "×".join(str(v) for v in value)
    return None


def _derived_setup(root: Path, case: dict, declared: dict) -> dict:
    """Settings recovered from published metadata, receipts and small logs."""
    found: dict[str, str] = {}
    scale = case.get("computational_scale") or {}
    mesh = _mesh_label(scale.get("k_grid"))
    if mesh:
        found["k_mesh"] = mesh
    if isinstance(scale.get("nfreq"), int):
        found["nfreq"] = str(scale["nfreq"])
    if case.get("spin_polarized") is True:
        found["nspin"] = "2"
    elif case.get("spin_polarized") is False:
        found["nspin"] = "1"
    if case.get("spin_orbit") is True:
        found["use_soc"] = "t"
    elif case.get("spin_orbit") is False:
        found["use_soc"] = "f"
    aux = case.get("auxiliary_basis") or {}
    if isinstance(aux.get("mode"), str):
        found["aux_basis_mode"] = aux["mode"]
    if isinstance(aux.get("note"), str):
        for key, value in SETUP_NOTE_PAIRS.findall(aux["note"]):
            found.setdefault(key, value)
    workflow = case.get("workflow") or {}
    if isinstance(workflow.get("qsgw_iterations_completed"), int):
        found["qsgw_iterations_completed"] = str(workflow["qsgw_iterations_completed"])
    if isinstance(workflow.get("qsgw_max_iter_requested"), int):
        found.setdefault("qsgw_max_iter", str(workflow["qsgw_max_iter_requested"]))

    files = case.get("files") or {}
    for entry in files.get("results", []):
        name = PurePosixPath(str(entry.get("path", ""))).name
        if name not in {"band_window_and_provenance.json", "producer_assets_receipt.json"}:
            continue
        data = _json_payload(root, entry)
        if not isinstance(data, dict):
            continue
        if name == "band_window_and_provenance.json":
            recovered = _mesh_label(data.get("scf_mesh"))
            if recovered:
                found.setdefault("k_mesh", recovered)
        else:
            names = set()
            for ref in data.get("references") or []:
                if isinstance(ref, dict) and ref.get("role") == "pp" and ref.get("declared_name"):
                    names.add(PurePosixPath(str(ref["declared_name"])).name)
            if names:
                found.setdefault("pseudopotentials", ", ".join(sorted(names)))
    for entry in files.get("logs", []):
        if (entry.get("size_bytes") or 0) > SETUP_SMALL_LOG_BYTES:
            continue
        name = PurePosixPath(str(entry.get("path", ""))).name
        if not name.endswith((".log", ".out", ".txt")):
            continue
        try:
            text = _payload_bytes(root, entry).decode("utf-8", "replace")
        except OSError:
            continue
        hash_match = SETUP_LIBRPA_HASH.search(text)
        if hash_match:
            found.setdefault("librpa_git_hash", hash_match.group(1)[:8])
        commit_match = SETUP_ABACUS_COMMIT.search(text)
        if commit_match:
            found.setdefault("abacus_commit", commit_match.group(1)[:8])
    # An explicit control-file declaration always wins over a derived value.
    return {key: value for key, value in sorted(found.items())
            if key in SETUP_DERIVED_KEYS and key not in declared}


def build_catalog(root: Path) -> dict:
    sets, cases = load_records(root)
    validate(root, sets, cases)
    catalog_cases = []
    for case in cases:
        issues = completeness_issues(root, sets, case)
        entry = {**case,
                 "experimental_gap": case.get("experimental_gap"),
                 "spin_orbit": _spin_orbit_enabled(root, case),
                 "spin_polarized": _spin_polarized_enabled(root, case),
                 "functional": _mean_field_functional(root, case)}
        entry["calculation_setup"] = _declared_setup(root, case)
        entry["calculation_setup_derived"] = _derived_setup(root, entry, entry["calculation_setup"])
        entry["archive_completeness"] = {
            "status": "incomplete" if issues else "complete",
            "issues": issues,
        }
        catalog_cases.append(entry)
    catalog = {
        "schema_version": 1,
        "basis_sets": [_public_entry(item) for item in sets if not _is_aims_species_defaults(item)],
        "calculations": [_public_entry(case) for case in catalog_cases],
    }
    # The size/usage label is derived from the archived payload bytes and the
    # calculation records, so it is computed here rather than stored: a stored
    # copy would drift from the files it describes.
    return enrich_catalog(apply_basis_labels(catalog, root))


def sync_catalog(root: Path, catalog: dict, write: bool = False) -> None:
    target = root / "database/data.json"
    expected = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(expected)
        return
    if not target.is_file() or target.read_bytes() != expected:
        raise ValueError("database/data.json is missing or stale; run with --write-catalog")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--write-catalog", action="store_true")
    parser.add_argument("--check-catalog", action="store_true")
    parser.add_argument("--check-completeness", action="store_true")
    parser.add_argument("--completeness-report", type=Path, help="将全部case、统计和缺证分类写入JSON；缺证仍非零退出")
    args = parser.parse_args()
    if args.check_catalog and args.write_catalog:
        parser.error("--write-catalog and --check-catalog are mutually exclusive")
    if args.check_completeness or args.completeness_report:
        sets, cases = load_records(args.root)
        report = completeness_report(args.root, sets, cases)
        if args.completeness_report:
            args.completeness_report.parent.mkdir(parents=True, exist_ok=True)
            args.completeness_report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                                encoding="utf-8")
        try:
            check_completeness(args.root, sets, cases, report)
        except ValueError as exc:
            print(str(exc))
            return 1
        print(
            f"archive CI gate OK: {len(cases)} calculations; "
            f"{report['stats']['accepted_exception_count']} grandfathered historical exception issues "
            "(software identity, delta-Sternheimer program output) retained in raw report"
        )
    catalog = build_catalog(args.root)
    if args.check_catalog:
        sync_catalog(args.root, catalog, write=False)
    if args.write_catalog:
        sync_catalog(args.root, catalog, write=True)
    print(f"library OK: {len(catalog['basis_sets'])} basis sets, {len(catalog['calculations'])} calculations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
