#!/usr/bin/env python3
"""Validate the proposed accelerator spec extension records.

Standard library only. The output depends only on the files read, so two runs
over the same tree print the same thing.

    python3 accelerator-specs/tools/validate.py
    python3 accelerator-specs/tools/validate.py --summary
    python3 accelerator-specs/tools/validate.py --research-root ../pick-your-ai-research
    python3 accelerator-specs/tools/validate.py --evidence-dir /path/to/downloads

Checks: record shape, enums, units, evidence rules (published / inferred /
unknown), throughput qualifiers, cross-field consistency (bandwidth equals
bus width x data rate when all three are published; advertised memory and
rated power agree with the pinned v1 record), source manifest integrity and
coverage of every accelerator record at the pinned research commit.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)

RECORD_SCHEMA_VERSION = "accelerator-specs-proposed-0.1"
SOURCES_SCHEMA_VERSION = "accelerator-specs-sources-0.1"
COVERAGE_SCHEMA_VERSION = "accelerator-specs-coverage-0.1"

BASES = ("published", "inferred", "unknown")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")  # v1 CatalogItem id pattern

# Field dictionary. kind: string | enum | number | integer.
# units: allowed units (a unit key is then required, also on unknown facts).
# qualifiers: extra keys with allowed values; "required" ones must be present.
FIELDS = {
    "architecture": {"kind": "string"},
    "compute_capability": {"kind": "string", "pattern": r"^\d+\.\d+$"},
    "memory_kind": {"kind": "enum", "enum": ["dedicated", "unified", "system"]},
    "memory_installed_gb": {"kind": "number", "units": ["GB"]},
    "memory_addressable_gb": {
        "kind": "number", "units": ["GB"],
        "qualifiers": {"addressable_basis": {"values": ["default", "configured", "measured"], "required_with_value": True}},
    },
    "memory_technology": {"kind": "string"},
    "memory_bus_width_bits": {"kind": "integer", "units": ["bit"]},
    "memory_data_rate_gbps": {"kind": "number", "units": ["Gbps"]},
    "memory_bandwidth_gb_s": {
        "kind": "number", "units": ["GB/s"],
        "qualifiers": {"rate_basis": {"values": ["vendor_peak", "measured"], "required_with_value": True}},
    },
    "pcie_generation": {"kind": "integer", "min": 1, "max": 7},
    "pcie_link_lanes": {"kind": "integer", "allowed": [1, 2, 4, 8, 16]},
    "physical_form": {"kind": "enum", "enum": ["pcie_card", "sxm_module", "oam_module", "mxm_module", "integrated", "other"]},
    "slot_width": {"kind": "number", "units": ["slot"]},
    "height_class": {"kind": "enum", "enum": ["full_height", "half_height", "low_profile", "extended_height"]},
    "card_length": {"kind": "number", "units": ["mm", "in"]},
    "card_height": {"kind": "number", "units": ["mm", "in"]},
    "thermal_solution": {"kind": "string"},
    "rated_power": {
        "kind": "number", "units": ["W"],
        "qualifiers": {"power_scope": {"values": ["chip", "package", "board", "module", "wall"], "required_with_value": True}},
    },
}
REQUIRED_FACTS = [k for k in FIELDS if k != "memory_addressable_gb"]  # addressable memory: unified/system only
COMMON_FACT_KEYS = {"value", "unit", "basis", "source_id", "locator", "note", "variant_scope", "variant_values"}
VARIANT_SCOPES = ("product", "nvidia_built_card", "partner_cards_vary")

PRECISIONS = ("fp64", "fp32", "tf32", "bf16", "fp16", "fp8", "fp6", "fp4", "int8", "int4", "unspecified")
INT_PRECISIONS = ("int8", "int4")
PIPELINES = ("tensor", "non_tensor", "unspecified")
ACCUMULATE = ("fp16", "fp32", "int32", "unspecified")
SPARSITY = ("dense", "sparse", "unspecified")
THROUGHPUT_UNITS = ("TFLOPS", "TOPS")
RATE_BASES = ("vendor_peak", "measured")
CLOCK_BASES = ("boost", "base", "unspecified")
THROUGHPUT_KEYS = {"precision", "pipeline", "accumulate", "sparsity", "value", "unit", "rate_basis", "clock_basis",
                   "label", "basis", "source_id", "locator", "note"}
V1_SPEC_KEYS = ("vram_gb", "rated_power_w", "interconnect")


def _reject_json_constant(token: str):
    raise ValueError(f"non-standard JSON constant {token!r} is not allowed")


def _parse_finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"non-finite JSON number {token!r} is not allowed")
    return value


def _loads_json(text: str):
    return json.loads(
        text,
        parse_constant=_reject_json_constant,
        parse_float=_parse_finite_float,
    )


def canonical(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def is_date(s) -> bool:
    """A real calendar date written YYYY-MM-DD (the regex alone accepts 2026-02-30)."""
    if not isinstance(s, str) or not DATE_RE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _is_number(v) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:
        return False


def _check_value(field: str, spec: dict, value, where: str, errors: list) -> None:
    kind = spec["kind"]
    if kind == "string":
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{where}: value must be a non-empty string")
        elif "pattern" in spec and not re.match(spec["pattern"], value):
            errors.append(f"{where}: value {value!r} does not match {spec['pattern']}")
    elif kind == "enum":
        if value not in spec["enum"]:
            errors.append(f"{where}: value {value!r} not in {spec['enum']}")
    elif kind == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append(f"{where}: value must be an integer")
            return
        if "allowed" in spec and value not in spec["allowed"]:
            errors.append(f"{where}: value {value} not in {spec['allowed']}")
        if value < spec.get("min", 1) or value > spec.get("max", 10**9):
            errors.append(f"{where}: value {value} out of range")
    elif kind == "number":
        if not _is_number(value) or value <= 0:
            errors.append(f"{where}: value must be a finite number > 0")


def check_fact(field: str, fact, where: str, source_ids: set, errors: list) -> None:
    spec = FIELDS[field]
    if not isinstance(fact, dict):
        errors.append(f"{where}: fact must be an object")
        return
    qualifiers = spec.get("qualifiers", {})
    extra = set(fact) - COMMON_FACT_KEYS - set(qualifiers)
    if extra:
        errors.append(f"{where}: unexpected keys {sorted(extra)}")
    basis = fact.get("basis")
    if basis not in BASES:
        errors.append(f"{where}: basis must be one of {BASES}")
        return
    value = fact.get("value", "<missing>")
    if value == "<missing>":
        errors.append(f"{where}: value key is required (null when unknown)")
        return
    units = spec.get("units")
    if units:
        if fact.get("unit") not in units:
            errors.append(f"{where}: unit {fact.get('unit')!r} not in {units}")
    elif "unit" in fact:
        errors.append(f"{where}: field takes no unit")
    sid = fact.get("source_id")
    if not isinstance(sid, str) or sid not in source_ids:
        errors.append(f"{where}: source_id {sid!r} is not in sources.json")
    note = fact.get("note")
    if note is not None and (not isinstance(note, str) or not note.strip()):
        errors.append(f"{where}: note must be a non-empty string when present")
    if "locator" in fact and (not isinstance(fact["locator"], str) or not fact["locator"].strip()):
        errors.append(f"{where}: locator must be a non-empty string when present")

    if basis == "unknown":
        if value is not None:
            errors.append(f"{where}: unknown fact must have value null")
        if not note:
            errors.append(f"{where}: unknown fact needs a note saying what was checked")
    else:
        if value is None:
            errors.append(f"{where}: {basis} fact must have a value (use basis unknown for null)")
        else:
            _check_value(field, spec, value, where, errors)
        if not fact.get("locator"):
            errors.append(f"{where}: {basis} fact needs a locator")
        if basis == "inferred" and not note:
            errors.append(f"{where}: inferred fact needs a note explaining the inference")
        if "variant_values" in fact:
            errors.append(f"{where}: variant_values is only allowed on unknown facts")

    for q, qspec in qualifiers.items():
        if q in fact:
            if fact[q] not in qspec["values"]:
                errors.append(f"{where}: {q} {fact[q]!r} not in {qspec['values']}")
        elif qspec.get("required_with_value") and value is not None:
            errors.append(f"{where}: {q} is required when a value is given")

    if "variant_scope" in fact and fact["variant_scope"] not in VARIANT_SCOPES:
        errors.append(f"{where}: variant_scope {fact['variant_scope']!r} not in {VARIANT_SCOPES}")
    if "variant_values" in fact:
        vv = fact["variant_values"]
        if not isinstance(vv, list) or len(vv) < 2:
            errors.append(f"{where}: variant_values needs at least two entries")
        else:
            names = []
            for i, ent in enumerate(vv):
                w = f"{where}.variant_values[{i}]"
                if not isinstance(ent, dict) or set(ent) != {"variant", "value"}:
                    errors.append(f"{w}: entry must be {{variant, value}}")
                    continue
                names.append(ent["variant"])
                _check_value(field, spec, ent["value"], w, errors)
            if len(set(names)) != len(names):
                errors.append(f"{where}: variant_values variants must be distinct")


def check_throughput(entries, where: str, source_ids: set, errors: list) -> None:
    if not isinstance(entries, list):
        errors.append(f"{where}: throughput must be a list")
        return
    seen = {}
    for i, e in enumerate(entries):
        w = f"{where}[{i}]"
        if not isinstance(e, dict):
            errors.append(f"{w}: entry must be an object")
            continue
        missing = (THROUGHPUT_KEYS - {"label", "note"}) - set(e)
        if missing:
            errors.append(f"{w}: missing keys {sorted(missing)}")
            continue
        extra = set(e) - THROUGHPUT_KEYS
        if extra:
            errors.append(f"{w}: unexpected keys {sorted(extra)}")
        p, pipe, acc, sp = e["precision"], e["pipeline"], e["accumulate"], e["sparsity"]
        if p not in PRECISIONS:
            errors.append(f"{w}: precision {p!r} not in {PRECISIONS}")
        if pipe not in PIPELINES:
            errors.append(f"{w}: pipeline {pipe!r} not in {PIPELINES}")
        if pipe == "non_tensor":
            if acc is not None:
                errors.append(f"{w}: accumulate must be null for non_tensor rates")
            if sp != "dense":
                errors.append(f"{w}: non_tensor rates are dense")
        elif acc not in ACCUMULATE:
            errors.append(f"{w}: accumulate {acc!r} not in {ACCUMULATE}")
        if sp not in SPARSITY:
            errors.append(f"{w}: sparsity {sp!r} not in {SPARSITY}")
        label = e.get("label")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            errors.append(f"{w}: label must be a non-empty string when present")
        if (p == "unspecified" or sp == "unspecified") and not label:
            errors.append(f"{w}: a rate with unspecified precision or sparsity must keep the vendor's label (e.g. 'AI TOPS')")
        if p == "unspecified" and not e.get("note"):
            errors.append(f"{w}: a rate with unspecified precision needs a note")
        if e["unit"] not in THROUGHPUT_UNITS:
            errors.append(f"{w}: unit {e['unit']!r} not in {THROUGHPUT_UNITS}")
        elif p in INT_PRECISIONS and e["unit"] != "TOPS":
            errors.append(f"{w}: integer precision rates are in TOPS")
        elif p not in INT_PRECISIONS and p != "unspecified" and e["unit"] != "TFLOPS" and not label:
            errors.append(f"{w}: floating-point rates are in TFLOPS unless the vendor label is kept")
        if not _is_number(e["value"]) or e["value"] <= 0:
            errors.append(f"{w}: value must be a finite number > 0")
        if e["rate_basis"] not in RATE_BASES:
            errors.append(f"{w}: rate_basis {e['rate_basis']!r} not in {RATE_BASES}")
        if e["clock_basis"] not in CLOCK_BASES:
            errors.append(f"{w}: clock_basis {e['clock_basis']!r} not in {CLOCK_BASES}")
        if e["basis"] not in ("published", "inferred"):
            errors.append(f"{w}: throughput basis must be published or inferred (omit unknown rates)")
        if e["basis"] == "inferred" and not e.get("note"):
            errors.append(f"{w}: inferred rate needs a note")
        if e["source_id"] not in source_ids:
            errors.append(f"{w}: source_id {e['source_id']!r} is not in sources.json")
        if not isinstance(e["locator"], str) or not e["locator"].strip():
            errors.append(f"{w}: locator must be a non-empty string")
        key = (p, pipe, acc, sp, label)
        if key in seen:
            errors.append(f"{w}: duplicate of throughput[{seen[key]}] for {key}")
        else:
            seen[key] = i
    for (p, pipe, acc, sp, label), i in seen.items():
        if sp != "sparse":
            continue
        j = seen.get((p, pipe, acc, "dense", label))
        if j is None:
            continue
        dense, sparse = entries[j], entries[i]
        if _is_number(dense["value"]) and _is_number(sparse["value"]) and sparse["value"] < dense["value"]:
            errors.append(f"{where}[{i}]: sparse rate {sparse['value']} is below the dense rate {dense['value']}")
        if dense["unit"] != sparse["unit"]:
            errors.append(f"{where}[{i}]: sparse and dense rates use different units")


def _known(facts: dict, name: str):
    f = facts.get(name)
    if isinstance(f, dict) and f.get("basis") in ("published", "inferred"):
        return f.get("value")
    return None


def check_record(rec, filename: str, source_ids: set, coverage: dict, errors: list) -> None:
    where = f"records/{filename}"
    if not isinstance(rec, dict):
        errors.append(f"{where}: record must be an object")
        return
    allowed = {"schema_version", "contract_status", "catalog_id", "target", "checked_at", "facts", "throughput", "throughput_unknown"}
    extra = set(rec) - allowed
    if extra:
        errors.append(f"{where}: unexpected keys {sorted(extra)}")
    if rec.get("schema_version") != RECORD_SCHEMA_VERSION:
        errors.append(f"{where}: schema_version must be {RECORD_SCHEMA_VERSION}")
    if rec.get("contract_status") != "proposed":
        errors.append(f"{where}: contract_status must be 'proposed'")
    cid = rec.get("catalog_id")
    if not isinstance(cid, str) or not ID_RE.match(cid):
        errors.append(f"{where}: catalog_id must match the v1 id pattern")
    elif filename != cid + ".json":
        errors.append(f"{where}: file name must be <catalog_id>.json")
    if not is_date(rec.get("checked_at")):
        errors.append(f"{where}: checked_at must be YYYY-MM-DD")

    target = rec.get("target")
    v1 = {}
    if not isinstance(target, dict):
        errors.append(f"{where}: target must be an object")
    else:
        need = {"repository", "commit", "path", "blob", "catalog_version", "v1_spec"}
        if set(target) != need:
            errors.append(f"{where}: target keys must be {sorted(need)}")
        if target.get("repository") != coverage.get("repository"):
            errors.append(f"{where}: target.repository must be {coverage.get('repository')}")
        if target.get("commit") != coverage.get("commit"):
            errors.append(f"{where}: target.commit must equal the pinned coverage commit")
        path = target.get("path", "")
        if not isinstance(path, str) or not path.startswith(coverage.get("directory", "") + "/") or not path.endswith(".json"):
            errors.append(f"{where}: target.path must be a JSON file under {coverage.get('directory')}/")
        if not isinstance(target.get("blob"), str) or not SHA1_RE.match(target["blob"]):
            errors.append(f"{where}: target.blob must be a 40-hex git blob id")
        if not isinstance(target.get("catalog_version"), str) or not target["catalog_version"]:
            errors.append(f"{where}: target.catalog_version is required")
        v1 = target.get("v1_spec") if isinstance(target.get("v1_spec"), dict) else {}
        if set(v1) - set(V1_SPEC_KEYS):
            errors.append(f"{where}: target.v1_spec may only hold {V1_SPEC_KEYS}")
        for key in ("vram_gb", "rated_power_w"):
            if key in v1 and not _is_number(v1[key]):
                errors.append(f"{where}: target.v1_spec.{key} must be a finite number")

    facts = rec.get("facts")
    if not isinstance(facts, dict):
        errors.append(f"{where}: facts must be an object")
        return
    for name in facts:
        if name not in FIELDS:
            errors.append(f"{where}: unknown fact {name!r}")
    for name in REQUIRED_FACTS:
        if name not in facts:
            errors.append(f"{where}: required fact {name!r} is missing (record it with basis unknown if no source states it)")
    for name, fact in facts.items():
        if name in FIELDS:
            check_fact(name, fact, f"{where}: facts.{name}", source_ids, errors)

    if "throughput" not in rec:
        errors.append(f"{where}: throughput is required")
    else:
        check_throughput(rec["throughput"], f"{where}: throughput", source_ids, errors)
        if rec["throughput"] == []:
            tu = rec.get("throughput_unknown")
            if not isinstance(tu, dict) or tu.get("source_id") not in source_ids or not tu.get("note"):
                errors.append(f"{where}: empty throughput needs throughput_unknown {{source_id, note}}")
        elif "throughput_unknown" in rec:
            errors.append(f"{where}: throughput_unknown is only allowed with an empty throughput list")

    # Cross-field rules.
    kind = _known(facts, "memory_kind")
    installed = _known(facts, "memory_installed_gb")
    if kind == "unified":
        if "memory_addressable_gb" not in facts:
            errors.append(f"{where}: unified memory needs memory_addressable_gb (unknown is allowed) so one pool is not counted twice")
    elif "memory_addressable_gb" in facts and kind == "dedicated":
        errors.append(f"{where}: memory_addressable_gb is for unified/system memory; dedicated devices use memory_installed_gb")
    if kind == "dedicated" and _is_number(installed) and "vram_gb" in v1 and _is_number(v1["vram_gb"]) and installed != v1["vram_gb"]:
        errors.append(f"{where}: memory_installed_gb {installed} disagrees with v1 vram_gb {v1['vram_gb']}")
    addressable = _known(facts, "memory_addressable_gb")
    if _is_number(addressable) and _is_number(installed) and addressable > installed:
        errors.append(f"{where}: memory_addressable_gb {addressable} exceeds memory_installed_gb {installed}")

    bus, rate, bw = (_known(facts, k) for k in ("memory_bus_width_bits", "memory_data_rate_gbps", "memory_bandwidth_gb_s"))
    if isinstance(bus, int) and _is_number(bus) and _is_number(rate) and _is_number(bw) and bus > 0 and rate > 0 and bw > 0:
        derived = bus / 8 * rate
        if not math.isfinite(derived) or abs(derived - bw) > 0.005 * bw:
            errors.append(f"{where}: memory_bandwidth_gb_s {bw} != bus {bus} bit / 8 x {rate} Gbps = {derived:g}")

    power = facts.get("rated_power", {})
    if "rated_power_w" in v1:
        pv = _known(facts, "rated_power")
        if pv is None:
            errors.append(f"{where}: v1 has rated_power_w {v1['rated_power_w']} but rated_power is unknown here")
        elif _is_number(pv) and _is_number(v1["rated_power_w"]) and pv != v1["rated_power_w"]:
            errors.append(f"{where}: rated_power {pv} disagrees with v1 rated_power_w {v1['rated_power_w']}")
    elif isinstance(power, dict) and power.get("basis") != "unknown" and v1:
        pass  # v1 left power out; a sourced value here is new information.

    if v1.get("interconnect") == "pcie":
        if _known(facts, "physical_form") not in (None, "pcie_card"):
            errors.append(f"{where}: v1 interconnect pcie conflicts with physical_form {_known(facts, 'physical_form')}")
    lanes = _known(facts, "pcie_link_lanes")
    if lanes is not None and _known(facts, "pcie_generation") is None:
        errors.append(f"{where}: pcie_link_lanes is known but pcie_generation is not")


def load_json(path: str, errors: list, canonical_check: bool = True):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        obj = _loads_json(text)
    except (OSError, ValueError) as exc:
        errors.append(f"{os.path.basename(path)}: cannot read JSON ({exc})")
        return None
    if canonical_check and text != canonical(obj):
        errors.append(f"{os.path.basename(path)}: not in canonical form (2-space indent, key order kept, UTF-8, trailing newline)")
    return obj


def check_sources(doc, errors: list) -> dict:
    out = {}
    if not isinstance(doc, dict) or doc.get("schema_version") != SOURCES_SCHEMA_VERSION or not isinstance(doc.get("sources"), list):
        errors.append(f"sources.json: expected {{schema_version: {SOURCES_SCHEMA_VERSION}, sources: [...]}}")
        return out
    ids = []
    need = {"id", "publisher", "title", "kind", "url", "document_ref", "retrieved_at", "sha256", "notes"}
    for i, s in enumerate(doc["sources"]):
        w = f"sources.json[{i}]"
        if not isinstance(s, dict) or set(s) != need:
            errors.append(f"{w}: keys must be {sorted(need)}")
            continue
        ids.append(s["id"])
        if not ID_RE.match(str(s["id"])):
            errors.append(f"{w}: id must match {ID_RE.pattern}")
        if s["kind"] not in ("pdf", "html"):
            errors.append(f"{w}: kind must be pdf or html")
        if not str(s["url"]).startswith("https://"):
            errors.append(f"{w}: url must be https")
        if not SHA256_RE.match(str(s["sha256"])):
            errors.append(f"{w}: sha256 must be 64 lowercase hex characters")
        if not is_date(s["retrieved_at"]):
            errors.append(f"{w}: retrieved_at must be YYYY-MM-DD")
        for k in ("publisher", "title", "notes"):
            if not isinstance(s[k], str) or not s[k].strip():
                errors.append(f"{w}: {k} must be a non-empty string")
        out[s["id"]] = s
    if len(set(ids)) != len(ids):
        errors.append("sources.json: duplicate source ids")
    if ids != sorted(ids):
        errors.append("sources.json: sources must be sorted by id")
    return out


def _git(root: str, *args: str) -> str:
    return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True, text=True).stdout


def check_research(root: str, coverage: dict, records: dict, errors: list) -> None:
    commit, directory = coverage["commit"], coverage["directory"]
    try:
        names = _git(root, "ls-tree", "--name-only", f"{commit}:{directory}").split()
    except (OSError, subprocess.CalledProcessError) as exc:
        errors.append(f"research: cannot list {directory} at {commit} in {root} ({exc})")
        return
    accel = {}
    for name in sorted(names):
        if not name.endswith(".json"):
            continue
        try:
            item = _loads_json(_git(root, "show", f"{commit}:{directory}/{name}"))
        except (subprocess.CalledProcessError, ValueError):
            errors.append(f"research: cannot parse {directory}/{name}")
            continue
        if isinstance(item, dict) and item.get("kind") == "accelerator":
            accel[item.get("id")] = (f"{directory}/{name}", item)
    if sorted(accel) != sorted(coverage["catalog_ids"]):
        errors.append(f"research: accelerator ids at {commit[:12]} {sorted(accel)} differ from coverage.json")
    for cid, rec in sorted(records.items()):
        if cid not in accel:
            continue
        path, item = accel[cid]
        t = rec.get("target", {})
        if t.get("path") != path:
            errors.append(f"records/{cid}.json: target.path {t.get('path')} but research has {path}")
            continue
        blob = _git(root, "rev-parse", f"{commit}:{path}").strip()
        if t.get("blob") != blob:
            errors.append(f"records/{cid}.json: target.blob {t.get('blob')} != {blob}")
        if t.get("catalog_version") != item.get("version"):
            errors.append(f"records/{cid}.json: catalog_version {t.get('catalog_version')} != research version {item.get('version')}")
        spec = item.get("spec", {})
        expect = {k: spec[k] for k in V1_SPEC_KEYS if k in spec}
        if t.get("v1_spec") != expect:
            errors.append(f"records/{cid}.json: v1_spec {t.get('v1_spec')} != research spec subset {expect}")


def check_evidence(evidence_dir: str, sources: dict, errors: list, warnings: list) -> None:
    for sid, s in sorted(sources.items()):
        path = os.path.join(evidence_dir, f"{sid}.{s['kind']}")
        if not os.path.exists(path):
            warnings.append(f"evidence: {sid}: no local copy at {path}")
            continue
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        if digest != s["sha256"]:
            msg = f"evidence: {sid}: sha256 {digest} != pinned {s['sha256']}"
            # HTML pages are regenerated by the publisher; only PDFs are byte-stable.
            (errors if s["kind"] == "pdf" else warnings).append(msg)


def validate(root: str = DEFAULT_ROOT, research_root: str | None = None, evidence_dir: str | None = None):
    errors, warnings = [], []
    sources_doc = load_json(os.path.join(root, "sources.json"), errors)
    sources = check_sources(sources_doc, errors) if sources_doc is not None else {}
    coverage = load_json(os.path.join(root, "coverage.json"), errors) or {}
    if coverage.get("schema_version") != COVERAGE_SCHEMA_VERSION:
        errors.append(f"coverage.json: schema_version must be {COVERAGE_SCHEMA_VERSION}")
    ids = coverage.get("catalog_ids", [])
    if ids != sorted(set(ids)):
        errors.append("coverage.json: catalog_ids must be sorted and unique")

    rec_dir = os.path.join(root, "records")
    records = {}
    for name in sorted(os.listdir(rec_dir)):
        if not name.endswith(".json"):
            errors.append(f"records/{name}: only .json files belong here")
            continue
        rec = load_json(os.path.join(rec_dir, name), errors)
        if rec is None:
            continue
        check_record(rec, name, set(sources), coverage, errors)
        records[name[:-5]] = rec

    missing = sorted(set(ids) - set(records))
    extra = sorted(set(records) - set(ids))
    if missing:
        errors.append(f"coverage: no record for {missing}")
    if extra:
        errors.append(f"coverage: records not in coverage.json {extra}")

    used, notes = set(), []
    for rec in records.values():
        items = list((rec.get("facts") or {}).values()) + list(rec.get("throughput") or [])
        for f in items:
            if isinstance(f, dict):
                used.add(f.get("source_id"))
                if isinstance(f.get("note"), str):
                    notes.append(f["note"])
    # A source cited only for a conflict is named by id in a note.
    used |= {sid for sid in sources if any(sid in n for n in notes)}
    unused = sorted(set(sources) - used)
    if unused:
        errors.append(f"sources.json: sources not cited by any record {unused}")

    if research_root:
        check_research(research_root, coverage, records, errors)
    if evidence_dir:
        check_evidence(evidence_dir, sources, errors, warnings)
    return sorted(set(errors)), sorted(set(warnings)), records


def summarize(records: dict) -> str:
    per_field = {k: Counter() for k in FIELDS}
    thr = Counter()
    for rec in records.values():
        for k, f in (rec.get("facts") or {}).items():
            if k in per_field and isinstance(f, dict):
                per_field[k][f.get("basis")] += 1
        for e in rec.get("throughput") or []:
            thr["entries"] += 1
            thr["precision_specified" if e.get("precision") != "unspecified" else "precision_unspecified"] += 1
            thr[f"sparsity_{e.get('sparsity')}"] += 1
    lines = ["| Field | Published | Inferred | Unknown | Absent |", "|---|---:|---:|---:|---:|"]
    n = len(records)
    for k in FIELDS:
        c = per_field[k]
        absent = n - sum(c.values())
        lines.append(f"| `{k}` | {c['published']} | {c['inferred']} | {c['unknown']} | {absent} |")
    lines.append("")
    lines.append("Throughput entries: " + ", ".join(f"{k} {thr[k]}" for k in sorted(thr)))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=DEFAULT_ROOT, help="accelerator-specs directory")
    ap.add_argument("--research-root", help="checkout of pick-your-ai-research containing the pinned commit")
    ap.add_argument("--evidence-dir", help="directory with downloaded sources named <source_id>.<kind>")
    ap.add_argument("--summary", action="store_true", help="print the per-field coverage table")
    args = ap.parse_args(argv)
    errors, warnings, records = validate(args.root, args.research_root, args.evidence_dir)
    for w in warnings:
        print(f"WARNING {w}")
    for e in errors:
        print(f"ERROR {e}")
    if args.summary:
        print(summarize(records))
    facts = sum(len(r.get("facts") or {}) for r in records.values())
    rates = sum(len(r.get("throughput") or []) for r in records.values())
    status = "FAILED" if errors else "OK"
    print(f"{status}: {len(records)} records, {facts} facts, {rates} throughput entries, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
