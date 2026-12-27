#!/usr/bin/env python3
"""Hardware price observations: validate, report coverage, export, cross-check.

Standard library only (Python 3.11+). Run from the repository root:

    python scripts/pricing.py validate
    python scripts/pricing.py coverage [--json]
    python scripts/pricing.py export --out pricebook.json [--id ID] [--revision N]
    python scripts/pricing.py crosscheck PRICEBOOK.json [...]

Inputs: pricing/observations/*.json (proposed observation ledgers) and
pricing/coverage.json (targets pinned to research catalog versions plus
references to pricebooks and board records at their pinned revisions).

`export` writes a contracts/v1 Pricebook. v1 cannot express everything the
ledger records, so it loses information on purpose and says so in each rate's
conditions: `unavailable` observations are never exported (a missing price is
not zero), `instance_hour` has no v1 meter and is exported only as a derived
`gpu_hour` rate, and `launch_msrp` and observed retail prices both become
`price_type: list`, told apart only by their conditions text.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.parse
from decimal import Decimal, InvalidOperation

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEDGER_DIR = ROOT / "pricing" / "observations"
COVERAGE = ROOT / "pricing" / "coverage.json"

# contracts/v1 common.schema.json $defs
ID_RE = re.compile(r"^[a-z][a-z0-9._:-]{2,119}$")
DECIMAL_RE = re.compile(r"^(0|[1-9][0-9]*)(\.[0-9]{1,12})?$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
REPO_RELATIVE_PATH_ERROR = "file must be a repository-relative pricebook path"
V1_METERS = {
    "input_tokens_1m", "output_tokens_1m", "cached_input_tokens_1m", "embedding_tokens_1m",
    "request", "gpu_hour", "cpu_hour", "storage_gb_month", "vector_gb_month", "agent_run",
    "seat_month", "license_month", "one_time",
}
V1_PRICE_TYPES = {"list", "contract", "estimate"}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

# kind -> (unit, price required)
KINDS = {
    "retail_offer": ("card", True),
    "launch_msrp": ("card", True),
    "unavailable": ("card", False),
    "instance_hour": ("instance_hour", True),
}
AVAILABILITY = {
    "retail_offer": {"in_stock", "out_of_stock", "special_order", "limited", "lead_time", "unknown"},
    "launch_msrp": {"announced"},
    "unavailable": {"not_listed", "call_for_price", "discontinued"},
    "instance_hour": {"on_demand_published"},
}
OBS_KEYS = {
    "id", "catalog_item_id", "catalog_item_version", "kind", "price", "unit", "region", "seller",
    "product_observed", "availability", "observed_at", "source_uri", "locator", "conditions",
    "announced_on", "gpus_per_instance", "vendor_effective_date", "seller_type", "seller_sku", "condition",
}
OBS_REQUIRED = OBS_KEYS - {"announced_on", "gpus_per_instance", "vendor_effective_date", "product_observed",
                           "seller_type", "seller_sku", "condition"}
# retail_offer only: who is selling, and the condition the page states
SELLER_TYPES = {"retailer_first_party", "marketplace_third_party"}
CONDITIONS = {"new", "not_stated", "open_box", "refurbished", "used"}
LEAD_KEYS = {"catalog_item_id", "reported_by", "source_uri", "reported", "why_unverified"}
EXTERNAL_KINDS = {"retail_offer", "launch_msrp", "unavailable", "derived_gpu_hour"}
PER_GPU_PLACES = Decimal("1e-12")  # v1 decimal allows 12 fractional digits


class Problems(list):
    def add(self, where: str, msg: str) -> None:
        self.append(f"{where}: {msg}")


def _reject_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def load_json(path: pathlib.Path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicates,
                      parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"non-finite {c}")))


def is_public_https(uri) -> bool:
    if not isinstance(uri, str) or re.search(r"\s", uri):
        return False
    p = urllib.parse.urlsplit(uri)
    return p.scheme == "https" and bool(p.hostname) and p.username is None and "." in p.hostname


def _is_repo_relative_path(name) -> bool:
    """True for a plain repository-relative path: a string, non-empty parts, no traversal."""
    return isinstance(name, str) and all(part not in ("", ".", "..") for part in name.split("/"))


def parse_amount(price, where: str, probs: Problems) -> Decimal | None:
    if not isinstance(price, dict) or set(price) != {"amount", "currency"}:
        probs.add(where, "price must be {amount, currency}")
        return None
    amt, cur = price["amount"], price["currency"]
    if not isinstance(amt, str) or not DECIMAL_RE.match(amt):
        probs.add(where, f"amount {amt!r} is not a v1 decimal string")
        return None
    if not isinstance(cur, str) or not CURRENCY_RE.match(cur):
        probs.add(where, f"currency {cur!r} is not ISO 4217 shaped")
    value = Decimal(amt)
    if value <= 0:
        probs.add(where, "amount must be positive; record a missing price as kind 'unavailable', never zero")
        return None
    return value


def load_coverage(path: pathlib.Path, probs: Problems) -> dict:
    cov = load_json(path)
    targets = {}
    for i, t in enumerate(cov.get("targets", [])):
        where = f"{path.name} targets[{i}]"
        cid = t.get("catalog_item_id")
        if not isinstance(cid, str) or not ID_RE.match(cid):
            probs.add(where, f"bad catalog_item_id {cid!r}")
            continue
        if cid in targets:
            probs.add(where, f"duplicate target {cid}")
        if t.get("kind") not in {"accelerator", "compute_profile"}:
            probs.add(where, f"bad kind {t.get('kind')!r}")
        if not t.get("catalog_item_version"):
            probs.add(where, "catalog_item_version required")
        if t.get("kind") == "compute_profile":
            n = t.get("accelerator_count")
            if not isinstance(n, int) or isinstance(n, bool) or n < 1:
                probs.add(where, "compute_profile needs a positive integer accelerator_count")
        targets[cid] = t
    sources = cov.get("external_sources", {})
    seen = set()
    for i, e in enumerate(cov.get("external_observations", [])):
        where = f"{path.name} external_observations[{i}]"
        if e.get("source") not in sources:
            probs.add(where, f"unknown source {e.get('source')!r}")
        if e.get("source") == "research-pr-532":
            name = e.get("file")
            if not _is_repo_relative_path(name):
                probs.add(where, REPO_RELATIVE_PATH_ERROR)
        if e.get("catalog_item_id") not in targets:
            probs.add(where, f"catalog_item_id {e.get('catalog_item_id')!r} is not a target")
        if e.get("kind") not in EXTERNAL_KINDS:
            probs.add(where, f"bad kind {e.get('kind')!r}")
        key = (e.get("source"), e.get("rate_id"))
        if key in seen:
            probs.add(where, f"duplicate external reference {key}")
        seen.add(key)
        if e.get("kind") != "unavailable":
            parse_amount({"amount": e.get("amount"), "currency": e.get("currency")}, where, probs)
    for i, lead in enumerate(cov.get("unverified_leads", [])):
        where = f"{path.name} unverified_leads[{i}]"
        if set(lead) != LEAD_KEYS:
            probs.add(where, f"keys must be {sorted(LEAD_KEYS)}")
        if lead.get("catalog_item_id") not in targets:
            probs.add(where, f"catalog_item_id {lead.get('catalog_item_id')!r} is not a target")
        if not is_public_https(lead.get("source_uri")):
            probs.add(where, "source_uri must be a public https URL")
        if not lead.get("why_unverified"):
            probs.add(where, "why_unverified required")
    cov["_targets"] = targets
    return cov


def load_ledgers(paths, targets: dict, probs: Problems) -> list[dict]:
    observations, ids = [], set()
    for path in paths:
        doc = load_json(path)
        if doc.get("schema_version") != "proposed-0.1" or doc.get("contract_status") != "proposed":
            probs.add(path.name, "ledger must be schema_version proposed-0.1, contract_status proposed")
        if not UTC_RE.match(str(doc.get("captured_at", ""))):
            probs.add(path.name, "captured_at must be UTC YYYY-MM-DDTHH:MM:SSZ")
        for i, o in enumerate(doc.get("observations", [])):
            where = f"{path.name} observations[{i}] {o.get('id', '?')}"
            check_observation(o, where, targets, probs)
            if o.get("id") in ids:
                probs.add(where, "duplicate observation id")
            ids.add(o.get("id"))
            if str(o.get("observed_at", "")) > str(doc.get("captured_at", "")):
                probs.add(where, "observed_at is after the ledger's captured_at")
            observations.append(o)
    return observations


def check_observation(o: dict, where: str, targets: dict, probs: Problems) -> None:
    extra, missing = set(o) - OBS_KEYS, OBS_REQUIRED - set(o)
    if extra:
        probs.add(where, f"unknown keys {sorted(extra)}")
    if missing:
        probs.add(where, f"missing keys {sorted(missing)}")
        return
    if not ID_RE.match(str(o["id"])):
        probs.add(where, "id does not match the v1 id pattern")
    kind = o["kind"]
    if kind not in KINDS:
        probs.add(where, f"unknown kind {kind!r}")
        return
    unit, priced = KINDS[kind]
    if o["unit"] != unit:
        probs.add(where, f"{kind} unit must be {unit!r}, not {o['unit']!r}")
    amount = None
    if priced:
        amount = parse_amount(o["price"], where, probs)
    elif o["price"] is not None:
        probs.add(where, "unavailable observations carry price null; a hidden or markup-only price is a condition, not a price")
    if o["availability"] not in AVAILABILITY[kind]:
        probs.add(where, f"availability {o['availability']!r} not allowed for {kind}")
    target = targets.get(o["catalog_item_id"])
    if target is None:
        probs.add(where, f"catalog_item_id {o['catalog_item_id']!r} is not a coverage target")
    else:
        if target["catalog_item_version"] != o["catalog_item_version"]:
            probs.add(where, f"catalog_item_version {o['catalog_item_version']} != target {target['catalog_item_version']}")
        expected = "compute_profile" if kind == "instance_hour" else "accelerator"
        if target["kind"] != expected:
            probs.add(where, f"{kind} must price a {expected}, not a {target['kind']}")
        if kind == "instance_hour":
            count = o.get("gpus_per_instance")
            if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                probs.add(where, "gpus_per_instance must be a positive integer")
            elif count != target.get("accelerator_count"):
                probs.add(where, f"gpus_per_instance {count} != profile accelerator_count {target.get('accelerator_count')!r}")
            elif amount is not None:
                # Coverage and export both need an exact v1 rate.
                try:
                    per_gpu_hour(o)
                except ValueError as exc:
                    probs.add(where, str(exc))
                except InvalidOperation:
                    probs.add(where, "per-GPU-hour rate exceeds decimal precision")
    if kind == "launch_msrp" and not DATE_RE.match(str(o.get("announced_on", ""))):
        probs.add(where, "launch_msrp needs announced_on YYYY-MM-DD")
    if kind == "retail_offer":
        if o.get("seller_type") not in SELLER_TYPES:
            probs.add(where, f"retail_offer needs seller_type in {sorted(SELLER_TYPES)}")
        if o.get("condition") not in CONDITIONS:
            probs.add(where, f"retail_offer needs condition in {sorted(CONDITIONS)} (not_stated when the page says nothing)")
        if o.get("condition") in {"used", "refurbished", "open_box"}:
            probs.add(where, "only new or unstated-condition offers are in scope")
    else:
        for k in ("seller_type", "seller_sku", "condition"):
            if k in o:
                probs.add(where, f"{k} applies to retail_offer only")
    if kind != "instance_hour" and "gpus_per_instance" in o:
        probs.add(where, "gpus_per_instance applies to instance_hour only")
    if not UTC_RE.match(str(o["observed_at"])):
        probs.add(where, "observed_at must be UTC YYYY-MM-DDTHH:MM:SSZ")
    if not is_public_https(o["source_uri"]):
        probs.add(where, "source_uri must be a public https URL")
    if not o["region"]:
        probs.add(where, "region required")
    seller = o["seller"]
    if not isinstance(seller, dict) or not seller.get("name") or not seller.get("domain"):
        probs.add(where, "seller needs name and domain")
    if not o["locator"]:
        probs.add(where, "locator required: say where on the page the value or absence was read")
    if not isinstance(o["conditions"], list) or not all(isinstance(c, str) and c for c in o["conditions"]):
        probs.add(where, "conditions must be a list of non-empty strings")


def per_gpu_hour(o: dict) -> Decimal:
    value = Decimal(o["price"]["amount"]) / Decimal(o["gpus_per_instance"])
    exact = value.quantize(PER_GPU_PLACES)
    if exact != value:
        raise ValueError(f"{o['id']}: per-GPU-hour {value} needs more than 12 decimal places")
    return value


def matches_gpu_hour(price: dict, observation: dict) -> bool:
    return (price["currency"] == observation["price"]["currency"]
            and Decimal(price["amount"]) == per_gpu_hour(observation))


def fmt(d: Decimal) -> str:
    return format(d.normalize(), "f")


def coverage_report(cov: dict, observations: list[dict]) -> list[dict]:
    rows = []
    for cid, t in cov["_targets"].items():
        local = [o for o in observations if o["catalog_item_id"] == cid]
        ext = [e for e in cov.get("external_observations", []) if e["catalog_item_id"] == cid]
        # unverified leads are listed for follow-up and never count as coverage
        leads = [lead["source_uri"] for lead in cov.get("unverified_leads", []) if lead["catalog_item_id"] == cid]
        row = {"catalog_item_id": cid, "kind": t["kind"], "gaps": [], "unverified_leads": leads}
        if t["kind"] == "accelerator":
            retail = [f"{e['source']}:{e['rate_id']} {e['amount']} {e['currency']}" for e in ext if e["kind"] == "retail_offer"]
            retail += [f"local:{o['id']} {o['price']['amount']} {o['price']['currency']}" for o in local if o["kind"] == "retail_offer"]
            unavailable = [f"local:{o['id']} ({o['availability']})" for o in local if o["kind"] == "unavailable"]
            unavailable += [f"{e['source']}:{e.get('rate_id')} ({e.get('availability', 'unavailable')})"
                            for e in ext if e["kind"] == "unavailable"]
            msrp = [f"{e['source']}:{e['rate_id']} {e['amount']} {e['currency']}" for e in ext if e["kind"] == "launch_msrp"]
            msrp += [f"local:{o['id']} {o['price']['amount']} {o['price']['currency']}" for o in local if o["kind"] == "launch_msrp"]
            row.update(retail=retail, unavailable=unavailable, msrp=msrp, msrp_gap=t.get("msrp_gap"))
            if not retail and not unavailable:
                row["gaps"].append("no retail observation and no recorded unavailability")
            if not msrp and not t.get("msrp_gap"):
                row["gaps"].append("no launch MSRP and no msrp_gap reason")
        else:
            inst = [o for o in local if o["kind"] == "instance_hour"]
            row["instance_hour"] = [f"local:{o['id']} {o['price']['amount']} {o['price']['currency']}/instance-hour" for o in inst]
            row["derived_gpu_hour"] = [f"{fmt(per_gpu_hour(o))} {o['price']['currency']}/GPU-hour (= {o['price']['amount']} / {o['gpus_per_instance']})" for o in inst]
            row["external_gpu_hour"] = [f"{e['source']}:{e['rate_id']} {e['amount']}" for e in ext if e["kind"] == "derived_gpu_hour"]
            if not inst:
                row["gaps"].append("no instance_hour observation")
            for e in ext:
                if e["kind"] != "derived_gpu_hour":
                    continue
                if not any(matches_gpu_hour(e, o) for o in inst):
                    row["gaps"].append(f"external {e['rate_id']} {e['amount']} does not match any derived per-GPU-hour")
        rows.append(row)
    return rows


def to_v1_rates(observations: list[dict]) -> tuple[list[dict], list[str]]:
    rates, skipped = [], []
    for o in observations:
        kind = o["kind"]
        base_conditions = [f"Seller: {o['seller']['name']} ({o['seller']['domain']}); region: {o['region']}."]
        if o.get("product_observed"):
            base_conditions.append(f"Product observed: {o['product_observed']}.")
        base_conditions.append(f"Source locator: {o['locator']}.")
        if kind == "unavailable":
            skipped.append(f"{o['id']}: unavailable, no price (never exported as zero)")
            continue
        provenance = {"source_uri": o["source_uri"], "checked_at": o["observed_at"], "verification_status": "unverified"}
        if kind == "instance_hour":
            n = o["gpus_per_instance"]
            amount = per_gpu_hour(o)
            provenance["notes"] = (f"Derived from ledger observation {o['id']}: instance price {o['price']['amount']} "
                                   f"{o['price']['currency']} per instance-hour / {n} GPU(s). AWS effective date "
                                   f"{o.get('vendor_effective_date', 'unknown')}; valid_from is the observation time.")
            conditions = base_conditions + [
                f"Price observation kind: published on-demand instance-hour list rate ({o['price']['amount']} {o['price']['currency']} per instance-hour, {n} GPU(s) per instance).",
                ("gpu_hour equals the instance-hour rate (1 GPU per instance)." if n == 1 else
                 f"gpu_hour is DERIVED: instance-hour rate / {n}. GPUs are not rentable singly; v1 has no instance_hour meter."),
            ] + o["conditions"]
            rates.append({"id": f"{o['id']}.per-gpu", "catalog_item_id": o["catalog_item_id"],
                          "catalog_item_version": o["catalog_item_version"], "meter": "gpu_hour", "region": o["region"],
                          "unit_price": {"amount": fmt(amount), "currency": o["price"]["currency"]},
                          "valid_from": o["observed_at"], "provenance": provenance,
                          "conditions": conditions, "price_type": "list"})
            skipped.append(f"{o['id']}: instance_hour kept only as derived gpu_hour (no v1 instance_hour meter)")
            continue
        if kind == "launch_msrp":
            label = (f"Price observation kind: manufacturer launch MSRP announced {o['announced_on']}; "
                     "NOT an observed retail price and not a current price.")
            provenance["notes"] = "Manufacturer announcement; valid_from is when the announcement was read, not a vendor effective date."
        else:
            seller_type = "marketplace third-party seller (not the site operator)" if o["seller_type"] == "marketplace_third_party" else "retailer selling directly"
            label = (f"Price observation kind: advertised retail offer as displayed (not MSRP, not a completed sale); "
                     f"seller: {seller_type}; seller SKU: {o.get('seller_sku') or 'not recorded'}; "
                     f"condition: {o['condition'].replace('_', ' ')}; availability at capture: {o['availability']}.")
            provenance["notes"] = "Observed on the retailer page; valid_from is observation time, not a vendor effective date."
        rates.append({"id": o["id"], "catalog_item_id": o["catalog_item_id"],
                      "catalog_item_version": o["catalog_item_version"], "meter": "one_time", "region": o["region"],
                      "unit_price": {"amount": o["price"]["amount"], "currency": o["price"]["currency"]},
                      "valid_from": o["observed_at"], "provenance": provenance,
                      "conditions": base_conditions + [label] + o["conditions"], "price_type": "list"})
    return rates, skipped


def check_v1_pricebook(pb: dict) -> list[str]:
    """Structural subset of contracts/v1 pricebook.schema.json (no jsonschema dependency)."""
    out = []
    if set(pb) - {"schema_version", "id", "revision", "captured_at", "rates"}:
        out.append("pricebook: unknown top-level keys")
    if pb.get("schema_version") != "1.0.0":
        out.append("pricebook: schema_version must be 1.0.0")
    if not ID_RE.match(str(pb.get("id", ""))):
        out.append("pricebook: bad id")
    if not isinstance(pb.get("revision"), int) or pb["revision"] < 1:
        out.append("pricebook: revision must be an integer >= 1")
    if not pb.get("rates"):
        out.append("pricebook: rates must be non-empty")
    allowed = {"id", "catalog_item_id", "catalog_item_version", "meter", "region", "unit_price", "valid_from",
               "valid_until", "provenance", "conditions", "price_type"}
    required = {"id", "catalog_item_id", "catalog_item_version", "meter", "unit_price", "valid_from", "provenance", "price_type"}
    ids = set()
    for r in pb.get("rates", []):
        rid = r.get("id")
        if set(r) - allowed or required - set(r):
            out.append(f"rate {rid}: keys {sorted(set(r))} do not fit the v1 rate shape")
            continue
        if rid in ids:
            out.append(f"rate {rid}: duplicate id")
        ids.add(rid)
        for k in ("id", "catalog_item_id"):
            if not ID_RE.match(str(r[k])):
                out.append(f"rate {rid}: bad {k}")
        if r["meter"] not in V1_METERS:
            out.append(f"rate {rid}: meter {r['meter']!r} not in v1")
        if r["price_type"] not in V1_PRICE_TYPES:
            out.append(f"rate {rid}: price_type {r['price_type']!r} not in v1")
        up = r["unit_price"]
        if set(up) != {"amount", "currency"} or not DECIMAL_RE.match(str(up.get("amount"))) or not CURRENCY_RE.match(str(up.get("currency"))):
            out.append(f"rate {rid}: unit_price is not v1 money")
        prov = r["provenance"]
        if set(prov) - {"source_uri", "checked_at", "verification_status", "notes"} or "checked_at" not in prov:
            out.append(f"rate {rid}: provenance is not v1 provenance")
        if prov.get("verification_status") not in {"verified", "user_supplied", "estimated", "unverified"}:
            out.append(f"rate {rid}: bad verification_status")
    return out


def _load_pricebook_rates(names: set[str], pricebooks: list[pathlib.Path], problems: list[str]) -> dict:
    """Index rates by their declared file; retain duplicate rows for the caller to report."""
    inputs = {name: [] for name in names}
    for path in pricebooks:
        path = path.resolve()
        # Match the longest complete relative path first. One input can supply only one book.
        for parent in reversed(path.parents):
            name = path.relative_to(parent).as_posix()
            if name in inputs:
                inputs[name].append(path)
                break
    by_file = {}
    for name, matches in sorted(inputs.items()):
        if not matches:
            problems.append(f"{name}: named pricebook not supplied")
            continue
        if len(matches) != 1:
            problems.append(f"{name}: multiple inputs match the named pricebook")
            continue
        try:
            book = load_json(matches[0])
        except (OSError, ValueError) as exc:
            problems.append(f"{name}: cannot read named pricebook: {exc}")
            continue
        rates = {}
        for r in book.get("rates", []):
            rates.setdefault(r["id"], []).append(r)
        by_file[name] = rates
    return by_file


def crosscheck(cov: dict, observations: list[dict], pricebooks: list[pathlib.Path]) -> list[str]:
    """Compare Research pricebook references with their named files and local derivations."""
    out = []
    refs = [e for e in cov.get("external_observations", []) if e.get("source") == "research-pr-532"]
    # load_coverage reports other sources and malformed paths; here each Research
    # reference must still name a file and a rate ID to compare.
    names = set()
    for e in refs:
        name = e.get("file")
        if not _is_repo_relative_path(name):
            out.append(f"{e.get('rate_id', 'reference')}: {REPO_RELATIVE_PATH_ERROR}")
            continue
        rid = e.get("rate_id")
        if not isinstance(rid, str) or not rid:
            out.append(f"{name}: reference has no rate_id")
            continue
        names.add(name)
    by_file = _load_pricebook_rates(names, pricebooks, out)
    inst = {}
    for o in observations:
        if o["kind"] == "instance_hour":
            inst.setdefault(o["catalog_item_id"], []).append(o)
    for e in refs:
        if e.get("file") not in by_file or not e.get("rate_id"):
            continue  # The reference error was already reported.
        rows = by_file[e["file"]].get(e["rate_id"], [])
        if not rows:
            out.append(f"{e['rate_id']}: absent from named pricebook {e['file']}")
            continue
        if len(rows) != 1:
            out.append(f"{e['rate_id']}: duplicate rate ID in named pricebook {e['file']}")
            continue
        r = rows[0]
        if r["catalog_item_id"] != e["catalog_item_id"]:
            out.append(f"{e['rate_id']}: catalog_item_id {r['catalog_item_id']} != {e['catalog_item_id']}")
        if r["meter"] != e["meter"]:
            out.append(f"{e['rate_id']}: meter {r['meter']} != {e['meter']}")
        if Decimal(r["unit_price"]["amount"]) != Decimal(e["amount"]) or r["unit_price"]["currency"] != e["currency"]:
            out.append(f"{e['rate_id']}: amount {r['unit_price']} != coverage.json {e['amount']} {e['currency']}")
        target = cov["_targets"].get(e["catalog_item_id"], {})
        if r.get("catalog_item_version") != target.get("catalog_item_version"):
            out.append(f"{e['rate_id']}: catalog_item_version {r.get('catalog_item_version')} != target {target.get('catalog_item_version')}")
        if e["kind"] == "derived_gpu_hour":
            candidates = inst.get(e["catalog_item_id"], [])
            price = r["unit_price"]
            if not candidates:
                out.append(f"{e['rate_id']}: no local instance_hour observation to derive from")
            elif not any(matches_gpu_hour(price, o) for o in candidates):
                derivations = sorted(
                    f"{o['price']['amount']} / {o['gpus_per_instance']} {o['price']['currency']}"
                    for o in candidates
                )
                out.append(f"{e['rate_id']}: {price['amount']} {price['currency']} != {', '.join(derivations)}")
    return out


def load_all(ledger_paths=None, coverage_path=COVERAGE):
    probs = Problems()
    cov = load_coverage(coverage_path, probs)
    paths = ledger_paths if ledger_paths is not None else sorted(LEDGER_DIR.glob("*.json"))
    obs = load_ledgers(paths, cov["_targets"], probs)
    return cov, obs, probs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("validate")
    c = sub.add_parser("coverage")
    c.add_argument("--json", action="store_true")
    e = sub.add_parser("export")
    e.add_argument("--out", type=pathlib.Path, required=True)
    e.add_argument("--id", default="hw-accelerator-compute-observations-2026-12-04")
    e.add_argument("--revision", type=int, default=1)
    x = sub.add_parser("crosscheck")
    x.add_argument("pricebooks", nargs="+", type=pathlib.Path)
    args = ap.parse_args(argv)
    cmd = args.cmd or "validate"

    cov, obs, probs = load_all()
    if probs:
        for p in probs:
            print(f"ERROR {p}", file=sys.stderr)
        return 1
    if cmd == "validate":
        print(f"OK {len(obs)} observations, {len(cov['_targets'])} targets, "
              f"{len(cov.get('external_observations', []))} external references")
        return 0
    if cmd == "coverage":
        rows = coverage_report(cov, obs)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                status = "GAP " if r["gaps"] else "ok  "
                if r["kind"] == "accelerator":
                    print(f"{status}{r['catalog_item_id']:44} retail={len(r['retail'])} unavailable={len(r['unavailable'])} "
                          f"msrp={'yes' if r['msrp'] else 'gap: ' + (r['msrp_gap'] or 'none')[:40]}"
                          + (f" unverified_leads={len(r['unverified_leads'])}" if r["unverified_leads"] else ""))
                else:
                    print(f"{status}{r['catalog_item_id']:44} {'; '.join(r['instance_hour'])} -> {'; '.join(r['derived_gpu_hour'])}")
                for g in r["gaps"]:
                    print(f"      gap: {g}")
        return 1 if any(r["gaps"] for r in rows) else 0
    if cmd == "export":
        rates, skipped = to_v1_rates(obs)
        captured = max(o["observed_at"] for o in obs)
        pb = {"schema_version": "1.0.0", "id": args.id, "revision": args.revision, "captured_at": captured, "rates": rates}
        problems = check_v1_pricebook(pb)
        if problems:
            for p in problems:
                print(f"ERROR {p}", file=sys.stderr)
            return 1
        args.out.write_text(json.dumps(pb, indent=2) + "\n", encoding="utf-8")
        for s in skipped:
            print(f"note {s}", file=sys.stderr)
        print(f"wrote {args.out} with {len(rates)} rates")
        return 0
    if cmd == "crosscheck":
        problems = crosscheck(cov, obs, args.pricebooks)
        for p in problems:
            print(f"MISMATCH {p}", file=sys.stderr)
        if not problems:
            print("OK research-pr-532 references match their named pricebooks and local derivations")
        return 1 if problems else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
