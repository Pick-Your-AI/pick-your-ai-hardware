#!/usr/bin/env python3
"""Validate the proposed (not yet contract v1) records under catalog/proposed/.

Checks record shape, ids, dates, fact provenance, numeric values and prices,
references between records, file placement and file sizes. It does not fetch sources or judge whether a fact is right.
Standard library only; run from the repository root:

    python scripts/validate_proposed.py
"""
from __future__ import annotations

import datetime
import json
import math
import pathlib
import re
import sys
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROPOSED = ROOT / "catalog" / "proposed"
KINDS = ("cpu", "motherboard", "system", "gpu", "psu", "memory_module", "chassis", "cooler", "storage", "offer", "build")
MAX_FILE_BYTES = 256 * 1024  # large or raw material belongs in external storage, not git
ALLOWED_SUFFIXES = {".json", ".md"}

ENVELOPE_KEYS = {
    "schema_version", "contract_status", "id", "kind", "tier", "name",
    "version", "spec", "provenance", "updated_at",
}
FACT_KEYS = {"value", "unit", "source_uri", "locator", "checked_at", "basis", "note"}
BASES = {"published", "inferred", "unknown"}
# contracts/v1 common.schema.json $defs
ID_RE = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")
VERIFICATION_STATUSES = {"verified", "user_supplied", "estimated", "unverified"}
PRICE_TYPES = {"offer", "launch_msrp", "reference_1ku"}
PROVENANCE_KEYS = {"source_uri", "checked_at", "verification_status", "notes"}
# A numeric fact value is never negative. In these units (physical quantities and prices) it
# must also be above 0; counts such as cores, lanes or slots may be 0.
POSITIVE_UNITS = {"W", "mm", "GB", "TB", "MB", "GB/s", "GHz", "MT/s", "bit", "USD"}
CURRENCIES = {"USD"}  # check_builds.py sums price amounts and labels the total USD

errors: list[str] = []


def err(path: pathlib.Path, msg: str) -> None:
    errors.append(f"{path.relative_to(ROOT).as_posix()}: {msg}")


def reject_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def reject_constant(name):
    raise ValueError(f"non-finite number {name}")


def is_date(s) -> bool:
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def url_problem(u) -> str | None:
    if not isinstance(u, str) or not u:
        return "empty"
    if re.search(r"[\s\x00-\x1f\x7f]", u):
        return "whitespace or control character"
    parts = urllib.parse.urlsplit(u)
    if parts.scheme not in ("http", "https"):
        return "not http(s)"
    if not parts.hostname or "@" in parts.netloc:
        return "missing host or has user info"
    try:
        parts.port
    except ValueError:
        return "invalid port"
    return None


def check_facts(path: pathlib.Path, node, where: str, cited: set[str], updated_at: str) -> None:
    if isinstance(node, dict) and "basis" in node:
        extra = set(node) - FACT_KEYS
        if extra:
            err(path, f"{where}: unknown fact keys {sorted(extra)}")
        if "value" not in node or "checked_at" not in node:
            err(path, f"{where}: fact needs value and checked_at")
        if node.get("basis") not in BASES:
            err(path, f"{where}: basis {node.get('basis')!r} not in {sorted(BASES)}")
        if not is_date(node.get("checked_at")):
            err(path, f"{where}: checked_at {node.get('checked_at')!r} is not YYYY-MM-DD")
        elif is_date(updated_at) and node["checked_at"] > updated_at:
            err(path, f"{where}: checked_at is after updated_at")
        uri = node.get("source_uri")
        if uri is None:
            if node.get("basis") != "unknown":
                err(path, f"{where}: {node.get('basis')} fact has no source_uri")
            if "locator" in node:
                err(path, f"{where}: locator without source_uri")
        else:
            problem = url_problem(uri)
            if problem:
                err(path, f"{where}: source_uri {problem}")
            cited.add(uri)
        for key in ("unit", "locator", "note"):
            if key in node and (not isinstance(node[key], str) or not node[key].strip()):
                err(path, f"{where}: {key} must be nonempty text when present")
        value = node.get("value")
        unit = node.get("unit")
        unit_is_positive = isinstance(unit, str) and unit in POSITIVE_UNITS
        if isinstance(value, bool):
            if isinstance(unit, str) and unit != "bool":  # a flag has unit "bool" or none
                err(path, f"{where}: boolean value is not a quantity in {unit!r}")
        elif isinstance(value, (int, float)):
            if not math.isfinite(value):
                err(path, f"{where}: value {value} must be a finite number")
            elif value < 0 or (value == 0 and unit_is_positive):
                bound = "above 0" if unit_is_positive else "0 or more"
                err(path, f"{where}: value {value} must be {bound}")
        elif isinstance(value, dict) and "amount" in value:
            amount = value["amount"]
            if (
                isinstance(amount, bool)
                or not isinstance(amount, (int, float))
                or not math.isfinite(amount)
                or amount <= 0
            ):
                err(path, f"{where}: amount {amount!r} must be a finite number above 0")
            currency = value.get("currency")
            if not isinstance(currency, str) or currency not in CURRENCIES:
                err(path, f"{where}: currency {currency!r} not in {sorted(CURRENCIES)}")
        return
    if isinstance(node, dict):
        for k, v in node.items():
            check_facts(path, v, f"{where}.{k}", cited, updated_at)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            check_facts(path, v, f"{where}[{i}]", cited, updated_at)


def cpu_refs(spec: dict):
    for holder in (spec, spec.get("configuration") or {}):
        if "cpu_ref" in holder:
            yield holder["cpu_ref"]


def main() -> int:
    if not PROPOSED.is_dir():
        print(f"missing {PROPOSED}", file=sys.stderr)
        return 1

    for path in sorted(PROPOSED.rglob("*")):
        if path.is_file():
            if path.suffix not in ALLOWED_SUFFIXES:
                err(path, f"only {sorted(ALLOWED_SUFFIXES)} files belong under catalog/proposed")
            if path.stat().st_size > MAX_FILE_BYTES:
                err(path, f"{path.stat().st_size} bytes exceeds {MAX_FILE_BYTES}; split it or keep it out of git")
            if path.suffix == ".json" and (path.parent.parent != PROPOSED or path.parent.name not in KINDS):
                # check_builds.py loads every catalog/proposed/*/*.json, but only kind directories are checked here.
                err(path, f"JSON outside a kind directory; records belong in catalog/proposed/<kind>/ for kind in {list(KINDS)}")

    records: dict[str, tuple[str, pathlib.Path, dict]] = {}
    for kind in KINDS:
        kind_dir = PROPOSED / kind
        if not kind_dir.is_dir():
            err(kind_dir, "missing kind directory")
            continue
        for path in sorted(kind_dir.glob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"),
                                 object_pairs_hook=reject_duplicates, parse_constant=reject_constant)
            except (ValueError, UnicodeDecodeError) as exc:
                err(path, f"unreadable JSON: {exc}")
                continue
            if not isinstance(doc, dict):
                err(path, "top level must be an object")
                continue
            missing, extra = ENVELOPE_KEYS - set(doc), set(doc) - ENVELOPE_KEYS
            if missing or extra:
                err(path, f"envelope keys: missing {sorted(missing)}, unexpected {sorted(extra)}")
            if doc.get("schema_version") != "proposed-0.1":
                err(path, "schema_version must be 'proposed-0.1'")
            if doc.get("contract_status") != "proposed":
                err(path, "contract_status must be 'proposed' (these kinds are not in contracts/v1)")
            rid = doc.get("id")
            if not isinstance(rid, str) or not ID_RE.match(rid):
                err(path, f"id {rid!r} does not match {ID_RE.pattern}")
                continue
            if path.stem != rid:
                err(path, f"file name must be {rid}.json")
            if doc.get("kind") != kind:
                err(path, f"kind {doc.get('kind')!r} does not match directory {kind!r}")
            if doc.get("tier") != "T2":
                err(path, "tier must be 'T2'")
            if not isinstance(doc.get("name"), str) or not doc["name"].strip():
                err(path, "name must be nonempty text")
            for key in ("version", "updated_at"):
                if not is_date(doc.get(key)):
                    err(path, f"{key} {doc.get(key)!r} is not YYYY-MM-DD")
            if rid in records:
                err(path, f"duplicate id, also in {records[rid][1].relative_to(ROOT).as_posix()}")
                continue
            spec = doc.get("spec")
            if not isinstance(spec, dict) or not spec:
                err(path, "spec must be a nonempty object")
                continue
            records[rid] = (kind, path, doc)

            cited: set[str] = set()
            check_facts(path, spec, "spec", cited, doc.get("updated_at"))

            prov = doc.get("provenance")
            if not isinstance(prov, list) or not prov:
                err(path, "provenance must be a nonempty list")
                continue
            listed: set[str] = set()
            for i, entry in enumerate(prov):
                where = f"provenance[{i}]"
                if not isinstance(entry, dict) or set(entry) - PROVENANCE_KEYS:
                    err(path, f"{where}: keys must be within {sorted(PROVENANCE_KEYS)}")
                    continue
                if entry.get("verification_status") not in VERIFICATION_STATUSES:
                    err(path, f"{where}: verification_status not in {sorted(VERIFICATION_STATUSES)}")
                if not is_date(entry.get("checked_at")):
                    err(path, f"{where}: checked_at is not YYYY-MM-DD")
                problem = url_problem(entry.get("source_uri"))
                if problem:
                    err(path, f"{where}: source_uri {problem}")
                elif entry["source_uri"] in listed:
                    err(path, f"{where}: repeated source_uri")
                else:
                    listed.add(entry["source_uri"])
            for uri in sorted(cited - listed):
                err(path, f"fact source not listed in provenance: {uri}")

    cpu_ids = {rid for rid, (kind, _, _) in records.items() if kind == "cpu"}
    for rid, (kind, path, doc) in records.items():
        if kind != "system":
            continue
        for ref in cpu_refs(doc["spec"]):
            if ref is not None and ref not in cpu_ids:
                err(path, f"cpu_ref {ref!r} does not resolve to catalog/proposed/cpu/")

    for rid, (kind, path, doc) in records.items():
        if kind != "offer":
            continue
        target = doc["spec"].get("item_ref")
        if target not in records or records[target][0] in ("offer", "build"):
            err(path, f"item_ref {target!r} does not resolve to a component or system record")
        price = doc["spec"].get("price")
        if not isinstance(price, dict) or "basis" not in price:
            err(path, "offer needs a price fact")
        elif price.get("value") is not None and not (isinstance(price["value"], dict)
                                                     and isinstance(price["value"].get("amount"), (int, float))
                                                     and price["value"].get("price_type") in PRICE_TYPES):
            err(path, f"price value must be {{amount, currency, price_type in {sorted(PRICE_TYPES)}, availability}}")

    counts = {k: sum(1 for v in records.values() if v[0] == k) for k in KINDS}
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print(f"FAILED: {len(errors)} problem(s) in {sum(counts.values())} records {counts}", file=sys.stderr)
        return 1
    print(f"OK: {sum(counts.values())} proposed records {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
