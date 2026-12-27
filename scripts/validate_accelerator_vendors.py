#!/usr/bin/env python3
"""Validate the non-NVIDIA accelerator vendor records under catalog/accelerator-vendors/.

Standard library only (Python 3.11+). Run from anywhere:

    python scripts/validate_accelerator_vendors.py            # check records, crosswalk, projections
    python scripts/validate_accelerator_vendors.py --write    # regenerate every record's v1_projection
    python scripts/validate_accelerator_vendors.py --emit-v1 OUT_DIR
                                                             # write v1 CatalogItems for eligible records

What it checks:

* envelope, ids, dates, the fact shape shared with catalog/proposed (PR #2), and that every
  cited source is listed in `provenance`;
* every `published` fact cites the vendor's own domain (official manufacturer sources only);
* memory-kind rules: dedicated devices state their own memory; unified-memory accelerators never
  carry a device-memory value and point at the record that owns the shared pool, so the pool is
  counted once;
* the precision assessment covers all seven v1 precision values;
* `v1_projection` equals a recomputation from the facts (CI fails on drift), and any projected
  spec satisfies the frozen contracts/v1 `spec_accelerator` definition;
* crosswalk.json lists every record exactly once and never maps one external identity to two
  records (no double counting across repositories).

It does not fetch sources or judge whether a fact is right.
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import sys
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = ROOT / "catalog" / "accelerator-vendors"
RECORDS = BASE / "records"
CROSSWALK = BASE / "crosswalk.json"
MAX_FILE_BYTES = 256 * 1024

SCHEMA_VERSION = "proposed-0.1"
ENVELOPE_KEYS = {
    "schema_version", "contract_status", "id", "kind", "tier", "name",
    "version", "spec", "provenance", "updated_at",
}
OPTIONAL_ENVELOPE_KEYS = {"description"}
FACT_KEYS = {"value", "unit", "source_uri", "locator", "checked_at", "basis", "note"}
BASES = {"published", "inferred", "unknown"}
ID_RE = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")  # contracts/v1 common.schema.json $defs/id
VERIFICATION_STATUSES = {"verified", "user_supplied", "estimated", "unverified"}
PROVENANCE_KEYS = {"source_uri", "checked_at", "verification_status", "notes"}

# Frozen contracts/v1 catalog-item.schema.json $defs/spec_accelerator
# (pick-your-ai-research main 01608126652bd67bafd61763039a2e2d9ffaf8e1). Copied, never edited here.
V1_ACCELERATOR_TYPES = ("gpu", "tpu", "npu", "cpu")
V1_BACKENDS = ("cuda", "rocm", "oneapi", "metal", "tpu", "cpu", "other")
V1_PRECISIONS = ("fp32", "tf32", "bf16", "fp16", "fp8", "int8", "int4")
V1_INTERCONNECTS = ("pcie", "nvlink", "ethernet", "proprietary", "none")
V1_SPEC_REQUIRED = ("accelerator_type", "vendor", "model_name", "vram_gb", "backends", "precisions")
V1_SPEC_KEYS = set(V1_SPEC_REQUIRED) | {"rated_power_w", "interconnect"}

# Field vocabulary used by the proposed accelerator records.
MEMORY_KINDS = ("dedicated", "unified", "on_chip_only")
PHYSICAL_FORMS = ("pcie_card", "oam_module", "m2_module", "usb_device", "soc_integrated", "som_module")
# Native software stacks named by vendors. Mapping to v1 is lossy where v1 has no value.
BACKEND_TO_V1 = {
    "cuda": "cuda", "rocm": "rocm", "oneapi": "oneapi", "metal": "metal",
    "vulkan": "other", "openvino": "other", "intel_gaudi": "other",
    "hailort": "other", "edgetpu": "other", "tensorrt": "other",
}
PRECISION_STATES = {"supported", "excluded", "unstated"}
FORM_TO_V1_INTERCONNECT = {"pcie_card": "pcie", "m2_module": "pcie"}
LIFECYCLE_TO_V1_STATUS = {"active": "active", "announced": "preview", "discontinued": "retired"}

# Official manufacturer domains per vendor. A published fact must cite one of these.
OFFICIAL_DOMAINS = {
    "AMD": ("amd.com",),
    "Intel": ("intel.com", "habana.ai", "intel.github.io"),
    "Apple": ("apple.com",),
    # NVIDIA's "View Datasheet" links on nvidia.com product pages point to its asset CDN host.
    "NVIDIA": ("nvidia.com", "dam-cdn.nvd.orangelogic.com"),
    "Hailo": ("hailo.ai",),
    "ASUS": ("asus.com", "hailo.ai"),  # ASUS UGen300 uses Hailo's silicon; chip facts may cite Hailo
    # coral.ai product and docs pages redirect to Google's own archive host of the coral.ai site.
    "Google": ("coral.ai", "google.com", "gweb-coral-full.uc.r.appspot.com"),
}
CROSSWALK_SOURCES = {"hardware_pr2", "website_pr365", "research_main", "research_pr533"}

errors: list[str] = []


def err(where: str, msg: str) -> None:
    errors.append(f"{where}: {msg}")


def rel(p: pathlib.Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def load_json(path: pathlib.Path):
    def no_dupes(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"duplicate key {k!r}")
            out[k] = v
        return out

    def no_const(name):
        raise ValueError(f"non-finite number {name}")

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_dupes, parse_constant=no_const)


def is_date(s) -> bool:
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def url_host(u) -> str | None:
    if not isinstance(u, str) or not u or re.search(r"[\s\x00-\x1f\x7f]", u):
        return None
    parts = urllib.parse.urlsplit(u)
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return None
    return parts.hostname.lower()


def host_is_official(host: str, vendor: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS.get(vendor, ()))


def is_fact(node) -> bool:
    return isinstance(node, dict) and "basis" in node


def check_fact(where: str, node: dict, cited: set[str], updated_at: str, vendor: str) -> None:
    extra = set(node) - FACT_KEYS
    if extra:
        err(where, f"unknown fact keys {sorted(extra)}")
    if "value" not in node or "checked_at" not in node:
        err(where, "fact needs value and checked_at")
    basis = node.get("basis")
    if basis not in BASES:
        err(where, f"basis {basis!r} not in {sorted(BASES)}")
    if not is_date(node.get("checked_at")):
        err(where, f"checked_at {node.get('checked_at')!r} is not YYYY-MM-DD")
    elif is_date(updated_at) and node["checked_at"] > updated_at:
        err(where, "checked_at is after updated_at")
    if basis == "unknown" and node.get("value") is not None and node.get("value") != "unstated":
        err(where, "unknown fact must have value null")
    uri = node.get("source_uri")
    if uri is None:
        if basis != "unknown":
            err(where, f"{basis} fact has no source_uri")
        if "locator" in node:
            err(where, "locator without source_uri")
    else:
        host = url_host(uri)
        if host is None:
            err(where, f"source_uri {uri!r} is not a valid http(s) URL")
        else:
            cited.add(uri)
            if basis == "published" and not host_is_official(host, vendor):
                err(where, f"published fact cites {host}, not an official {vendor} domain")
    if basis in ("published", "inferred") and not node.get("locator"):
        err(where, f"{basis} fact needs a locator")
    for key in ("unit", "locator", "note"):
        if key in node and (not isinstance(node[key], str) or not node[key].strip()):
            err(where, f"{key} must be nonempty text when present")


def walk_facts(where: str, node, cited: set[str], updated_at: str, vendor: str) -> None:
    if is_fact(node):
        check_fact(where, node, cited, updated_at, vendor)
    elif isinstance(node, dict):
        for k, v in node.items():
            if k == "v1_projection":
                continue
            walk_facts(f"{where}.{k}", v, cited, updated_at, vendor)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk_facts(f"{where}[{i}]", v, cited, updated_at, vendor)


def fact_value(spec: dict, key: str):
    node = spec.get(key)
    return node.get("value") if is_fact(node) else None


def fact_basis(spec: dict, key: str):
    node = spec.get(key)
    return node.get("basis") if is_fact(node) else None


def fact_has_official_source(node, vendor) -> bool:
    if not is_fact(node) or not isinstance(vendor, str):
        return False
    host = url_host(node.get("source_uri"))
    return host is not None and host_is_official(host, vendor)


def compute_projection(spec: dict) -> dict:
    """Derive the v1 accelerator spec, or the reasons it cannot be one yet. Deterministic."""
    blockers: list[str] = []
    mk = spec.get("memory_kind")
    if mk == "unified":
        blockers.append("unified memory: v1 vram_gb means dedicated device memory and has no shared-pool field (#46)")
    elif mk == "on_chip_only":
        blockers.append("no device DRAM: v1 vram_gb would read 0 GB as a memory capacity (#46)")
    vram = fact_value(spec, "memory_gb")
    if mk == "dedicated" and not (isinstance(vram, (int, float)) and not isinstance(vram, bool) and vram > 0
                                  and fact_basis(spec, "memory_gb") == "published"):
        blockers.append("dedicated memory size is not a single published number")
    atype = spec.get("accelerator_type")
    if atype not in V1_ACCELERATOR_TYPES:
        blockers.append(f"accelerator_type {atype!r} not in v1")
    raw_backends = fact_value(spec, "backends") if fact_basis(spec, "backends") == "published" else []
    native = raw_backends if isinstance(raw_backends, list) else []
    v1_backends: list[str] = []
    for b in native:
        mapped = BACKEND_TO_V1.get(b)
        if mapped and mapped not in v1_backends:
            v1_backends.append(mapped)
    if not v1_backends:
        blockers.append("no vendor-stated backend")
    pa = spec.get("precision_assessment") or {}
    # Only a vendor statement settles a value; an inferred (e.g. same-architecture) reading does not.
    settled = {p: (pa.get(p) or {}).get("value") for p in V1_PRECISIONS
               if (pa.get(p) or {}).get("value") in ("supported", "excluded")
               and (pa.get(p) or {}).get("basis") == "published"}
    unstated = [p for p in V1_PRECISIONS if p not in settled]
    if unstated:
        blockers.append("precision list not settled by a published source: " + ", ".join(unstated)
                        + " (frozen evaluator treats omission as unsupported)")
    supported = [p for p in V1_PRECISIONS if settled.get(p) == "supported"]
    if not supported:
        blockers.append("no positively sourced precision")
    lifecycle_node = spec.get("lifecycle")
    lifecycle = fact_value(spec, "lifecycle")
    lifecycle_basis = fact_basis(spec, "lifecycle")
    lifecycle_uri = lifecycle_node.get("source_uri") if is_fact(lifecycle_node) else None
    vendor = spec.get("vendor")
    # Vendors rarely publish a lifecycle field; an inferred state is accepted for v1 status
    # only when cited to an official vendor domain (see catalog/accelerator-vendors/README.md).
    lifecycle_ok = (
        lifecycle in LIFECYCLE_TO_V1_STATUS
        and (
            (lifecycle_basis == "published" and (lifecycle_uri is None or fact_has_official_source(lifecycle_node, vendor)))
            or (lifecycle_basis == "inferred" and fact_has_official_source(lifecycle_node, vendor))
        )
    )
    if not lifecycle_ok:
        blockers.append("no official vendor lifecycle state for v1 status")
    if blockers:
        return {"eligible": False, "blockers": blockers, "spec": None}
    out = {
        "accelerator_type": atype,
        "vendor": spec["vendor"],
        "model_name": spec["model_name"],
        "vram_gb": vram,
        "backends": v1_backends,
        "precisions": supported,
    }
    power = fact_value(spec, "board_power_w")
    if isinstance(power, (int, float)) and not isinstance(power, bool) and fact_basis(spec, "board_power_w") == "published":
        out["rated_power_w"] = power
    ic = FORM_TO_V1_INTERCONNECT.get(spec.get("physical_form"))
    if ic:
        out["interconnect"] = ic
    return {"eligible": True, "blockers": [], "spec": out, "status": LIFECYCLE_TO_V1_STATUS[lifecycle]}


def check_v1_spec(where: str, s: dict) -> None:
    """Stdlib re-statement of contracts/v1 spec_accelerator (additionalProperties false)."""
    for k in V1_SPEC_REQUIRED:
        if k not in s:
            err(where, f"v1 spec missing required {k}")
    extra = set(s) - V1_SPEC_KEYS
    if extra:
        err(where, f"v1 spec has keys outside v1: {sorted(extra)}")
    if s.get("accelerator_type") not in V1_ACCELERATOR_TYPES:
        err(where, "v1 accelerator_type out of enum")
    for k in ("vendor", "model_name"):
        if not isinstance(s.get(k), str) or not s.get(k):
            err(where, f"v1 {k} must be nonempty text")
    v = s.get("vram_gb")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
        err(where, "v1 vram_gb must be a number >= 0")
    for key, enum in (("backends", V1_BACKENDS), ("precisions", V1_PRECISIONS)):
        arr = s.get(key)
        if not isinstance(arr, list) or not arr or len(set(arr)) != len(arr) or any(x not in enum for x in arr):
            err(where, f"v1 {key} must be a nonempty unique list from {enum}")
    if "rated_power_w" in s and (not isinstance(s["rated_power_w"], (int, float)) or s["rated_power_w"] < 0):
        err(where, "v1 rated_power_w must be a number >= 0")
    if "interconnect" in s and s["interconnect"] not in V1_INTERCONNECTS:
        err(where, "v1 interconnect out of enum")


def check_record(path: pathlib.Path, rec, ids: dict[str, pathlib.Path]) -> None:
    where = rel(path)
    if not isinstance(rec, dict):
        err(where, "record must be an object")
        return
    missing = ENVELOPE_KEYS - set(rec)
    extra = set(rec) - ENVELOPE_KEYS - OPTIONAL_ENVELOPE_KEYS
    if missing:
        err(where, f"missing envelope keys {sorted(missing)}")
    if extra:
        err(where, f"unknown envelope keys {sorted(extra)}")
    if rec.get("schema_version") != SCHEMA_VERSION:
        err(where, f"schema_version must be {SCHEMA_VERSION}")
    if rec.get("contract_status") != "proposed":
        err(where, "contract_status must be proposed")
    if rec.get("kind") != "accelerator":
        err(where, "kind must be accelerator (one physical compute device per record)")
    if rec.get("tier") != "T2":
        err(where, "tier must be T2")
    rid = rec.get("id")
    if not isinstance(rid, str) or not ID_RE.fullmatch(rid):
        err(where, f"id {rid!r} does not match the v1 id pattern")
    else:
        if path.name != f"{rid}.json":
            err(where, f"file name must be {rid}.json")
        if rid in ids:
            err(where, f"duplicate id {rid} (also {rel(ids[rid])})")
        ids[rid] = path
    for k in ("version", "updated_at"):
        if not is_date(rec.get(k)):
            err(where, f"{k} must be YYYY-MM-DD")
    if not isinstance(rec.get("name"), str) or not rec.get("name"):
        err(where, "name must be nonempty")
    spec = rec.get("spec")
    if not isinstance(spec, dict):
        err(where, "spec must be an object")
        return
    vendor = spec.get("vendor")
    if vendor not in OFFICIAL_DOMAINS:
        err(where, f"vendor {vendor!r} has no official-domain list")
    for k in ("model_name",):
        if not isinstance(spec.get(k), str) or not spec.get(k):
            err(where, f"spec.{k} must be nonempty text")
    if spec.get("memory_kind") not in MEMORY_KINDS:
        err(where, f"spec.memory_kind must be one of {MEMORY_KINDS}")
    if spec.get("physical_form") not in PHYSICAL_FORMS:
        err(where, f"spec.physical_form must be one of {PHYSICAL_FORMS}")

    cited: set[str] = set()
    walk_facts(f"{where}:spec", spec, cited, rec.get("updated_at"), vendor)

    # memory-kind rules (no double counting of a shared pool)
    mk = spec.get("memory_kind")
    mem = spec.get("memory_gb")
    pool = spec.get("shared_pool")
    if mk == "dedicated":
        if not is_fact(mem):
            err(where, "dedicated device needs a memory_gb fact")
        if pool is not None:
            err(where, "dedicated device must not declare shared_pool")
    elif mk == "unified":
        if mem is not None:
            err(where, "unified-memory accelerator must not carry memory_gb (the pool is not VRAM)")
        if not isinstance(pool, dict):
            err(where, "unified-memory accelerator needs shared_pool")
        else:
            owner = pool.get("owner")
            if not isinstance(owner, dict) or not owner.get("id") or not owner.get("repo") or not owner.get("kind"):
                err(where, "shared_pool.owner needs repo, kind and id of the record that owns the memory")
            elif owner.get("id") == rid and "capacity_gb_options" not in pool:
                err(where, "a self-owned pool must state capacity_gb_options")
            if pool.get("counted_in_owner") is not True and not (isinstance(owner, dict) and owner.get("id") == rid):
                err(where, "shared_pool.counted_in_owner must be true when another record owns the pool")
    elif mk == "on_chip_only":
        if is_fact(mem) and mem.get("value") not in (None, 0):
            err(where, "on_chip_only device must not claim DRAM capacity")
    if spec.get("physical_form") == "soc_integrated" and mk != "unified":
        err(where, "an SoC-integrated accelerator shares the SoC memory: memory_kind must be unified")

    # backends vocabulary
    b = spec.get("backends")
    if not is_fact(b) or not isinstance(b.get("value"), list) or not b["value"]:
        err(where, "spec.backends must be a fact with a nonempty list")
    else:
        unknown = [x for x in b["value"] if x not in BACKEND_TO_V1]
        if unknown:
            err(where, f"backends {unknown} not in the proposed vocabulary {sorted(BACKEND_TO_V1)}")

    # precision assessment covers every v1 value
    pa = spec.get("precision_assessment")
    if not isinstance(pa, dict):
        err(where, "spec.precision_assessment must be an object")
    else:
        if set(pa) != set(V1_PRECISIONS):
            err(where, f"precision_assessment keys must be exactly {V1_PRECISIONS}")
        for p, f in pa.items():
            if not is_fact(f) or f.get("value") not in PRECISION_STATES:
                err(where, f"precision_assessment.{p} must be a fact with value in {sorted(PRECISION_STATES)}")
            elif (f["value"] == "unstated") != (f.get("basis") == "unknown"):
                err(where, f"precision_assessment.{p}: unstated <=> basis unknown")

    # provenance
    prov = rec.get("provenance")
    listed: set[str] = set()
    if not isinstance(prov, list) or not prov:
        err(where, "provenance must be a nonempty list")
    else:
        for i, p in enumerate(prov):
            if not isinstance(p, dict) or set(p) - PROVENANCE_KEYS:
                err(where, f"provenance[{i}] has unknown keys")
                continue
            if p.get("verification_status") not in VERIFICATION_STATUSES:
                err(where, f"provenance[{i}].verification_status invalid")
            if not is_date(p.get("checked_at")):
                err(where, f"provenance[{i}].checked_at must be YYYY-MM-DD")
            if url_host(p.get("source_uri")) is None:
                err(where, f"provenance[{i}].source_uri invalid")
            else:
                listed.add(p["source_uri"])
    for u in sorted(cited - listed):
        err(where, f"cited source not in provenance: {u}")
    for u in sorted(listed - cited):
        err(where, f"provenance source never cited by a fact: {u}")

    # projection drift
    stored = spec.get("v1_projection")
    expected = compute_projection(spec)
    if stored != expected:
        err(where, "v1_projection differs from recomputation; run with --write")
    if expected.get("spec"):
        check_v1_spec(f"{where}:v1_projection", expected["spec"])


def check_crosswalk(ids: dict[str, pathlib.Path], records: dict[str, dict]) -> None:
    where = rel(CROSSWALK)
    if not CROSSWALK.exists():
        err(where, "missing")
        return
    cw = load_json(CROSSWALK)
    rows = cw.get("records")
    if not isinstance(rows, list):
        err(where, "records must be a list")
        return
    seen_ids: set[str] = set()
    seen_external: dict[tuple[str, str], str] = {}
    for i, row in enumerate(rows):
        rid = row.get("id")
        if rid not in ids:
            err(where, f"records[{i}].id {rid!r} is not a record")
            continue
        if rid in seen_ids:
            err(where, f"record {rid} listed twice")
        seen_ids.add(rid)
        links = row.get("links", [])
        for j, link in enumerate(links):
            src, ext, rel_ = link.get("source"), link.get("external_id"), link.get("relation")
            if src not in CROSSWALK_SOURCES:
                err(where, f"{rid} links[{j}].source {src!r} not in {sorted(CROSSWALK_SOURCES)}")
            if not ext or rel_ not in ("same_device", "contains_device", "owns_shared_pool", "related_note"):
                err(where, f"{rid} links[{j}] needs external_id and a known relation")
            if rel_ in ("same_device", "contains_device"):
                key = (src, ext)
                if key in seen_external and seen_external[key] != rid:
                    err(where, f"{src}:{ext} maps to both {seen_external[key]} and {rid} (double count)")
                seen_external[key] = rid
        mk = records[rid]["spec"].get("memory_kind")
        if mk == "unified":
            owner = records[rid]["spec"].get("shared_pool", {}).get("owner", {})
            if owner.get("id") != rid and not any(l.get("relation") == "owns_shared_pool" and l.get("external_id") == f"{owner.get('kind')}/{owner.get('id')}" for l in links):
                err(where, f"{rid}: shared_pool owner {owner.get('id')!r} needs an owns_shared_pool link")
    for rid in sorted(set(ids) - seen_ids):
        err(where, f"record {rid} missing from crosswalk")


def iter_record_paths():
    if not RECORDS.is_dir():
        return []
    return sorted(RECORDS.iterdir())


def run(write: bool = False, emit_dir: pathlib.Path | None = None) -> int:
    errors.clear()
    ids: dict[str, pathlib.Path] = {}
    records: dict[str, dict] = {}
    for p in sorted(BASE.rglob("*")):
        if p.is_file():
            if p.suffix not in (".json", ".md"):
                err(rel(p), "only .json and .md files belong here")
            if p.stat().st_size > MAX_FILE_BYTES:
                err(rel(p), "file over 256 KiB")
    for path in iter_record_paths():
        if path.suffix != ".json":
            err(rel(path), "records/ holds only .json")
            continue
        try:
            rec = load_json(path)
        except ValueError as e:
            err(rel(path), f"invalid JSON: {e}")
            continue
        if write and isinstance(rec, dict) and isinstance(rec.get("spec"), dict):
            rec["spec"]["v1_projection"] = compute_projection(rec["spec"])
            path.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        check_record(path, rec, ids)
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            records[rec["id"]] = rec
    if not ids:
        err(rel(RECORDS), "no records found")
    check_crosswalk(ids, records)
    if errors:
        for e in errors:
            print(f"ERROR {e}")
        print(f"{len(errors)} error(s)")
        return 1
    eligible = [r for r in records.values() if r["spec"]["v1_projection"]["eligible"]]
    if emit_dir is not None:
        emit_dir.mkdir(parents=True, exist_ok=True)
        for r in eligible:
            item = to_v1_item(r)
            (emit_dir / f"{r['id']}.json").write_text(json.dumps(item, indent=2) + "\n", encoding="utf-8")
    kinds: dict[str, int] = {}
    for r in records.values():
        kinds[r["spec"]["memory_kind"]] = kinds.get(r["spec"]["memory_kind"], 0) + 1
    print(f"OK {len(records)} records ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))}); "
          f"{len(eligible)} v1-eligible")
    return 0


def to_v1_item(rec: dict) -> dict:
    """A v1 CatalogItem for an eligible record. checked_at gets T00:00:00Z only because v1 needs a
    date-time; the time of day was not recorded."""
    proj = rec["spec"]["v1_projection"]
    return {
        "schema_version": "1.0.0",
        "id": rec["id"],
        "kind": "accelerator",
        "tier": "T2",
        "name": rec["name"],
        "version": rec["version"],
        "status": proj["status"],
        "billing_class": "unknown",
        "description": "Projected from catalog/accelerator-vendors in pick-your-ai-hardware. Vendor specifications only; "
                       "precision coverage does not establish engine or checkpoint support.",
        "spec": proj["spec"],
        "provenance": [
            {"source_uri": p["source_uri"], "checked_at": p["checked_at"] + "T00:00:00Z",
             "verification_status": p["verification_status"], "notes": p.get("notes", "")}
            for p in rec["provenance"]
        ],
        "updated_at": rec["updated_at"] + "T00:00:00Z",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="regenerate v1_projection blocks")
    ap.add_argument("--emit-v1", type=pathlib.Path, metavar="OUT_DIR", help="write v1 CatalogItems for eligible records")
    a = ap.parse_args(argv)
    return run(write=a.write, emit_dir=a.emit_v1)


if __name__ == "__main__":
    sys.exit(main())
