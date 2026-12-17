"""Tests for scripts/pricing.py. Standard library only: python -m unittest discover -s tests -v

Per the Testing rules in AGENTS.md: behavior tests build their inputs inline and
assert on the method under test, never pinning committed catalog/observation ids
or values as expectations. Tests that read the committed pricing/ data assert
invariants only and skipTest gracefully when the records they need are renamed.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
import tempfile
import unittest
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("pricing", ROOT / "scripts" / "pricing.py")
pricing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pricing)

# Synthetic fixture vocabulary (built inline below, not read from the repo).
CAPTURED_AT = "2026-12-02T00:00:00Z"
OBSERVED_AT = "2026-12-01T00:00:00Z"
ACCEL = "accel.test"
PROFILE = "profile.test"
ACCEL_VERSION = "2026-01-01"
PROFILE_VERSION = "2026-01-02"
PROFILE_GPUS = 2
INSTANCE_PRICE = "16.00"  # 16.00 / 2 GPUs = 8.00 per GPU-hour
RETAIL_PRICE = "100.00"


def make_obs(**over):
    """A valid retail_offer observation; override any field per test."""
    o = {
        "id": "retail.accel.test.2026-12-01",
        "catalog_item_id": ACCEL,
        "catalog_item_version": ACCEL_VERSION,
        "kind": "retail_offer",
        "price": {"amount": RETAIL_PRICE, "currency": "USD"},
        "unit": "card",
        "region": "US",
        "seller": {"name": "Test Shop", "domain": "shop.example"},
        "availability": "in_stock",
        "observed_at": OBSERVED_AT,
        "source_uri": "https://shop.example/cards/accel-test",
        "locator": "price box on the product page",
        "conditions": ["synthetic fixture"],
        "seller_type": "retailer_first_party",
        "condition": "new",
    }
    o.update(over)
    if o["kind"] != "retail_offer":
        for k in ("seller_type", "seller_sku", "condition"):
            o.pop(k, None)
    if o["kind"] != "instance_hour":
        o.pop("gpus_per_instance", None)
    if o["kind"] != "launch_msrp":
        o.pop("announced_on", None)
    return o


def make_external_ref(**over):
    """A valid research-pr-532 external reference."""
    ref = {
        "source": "research-pr-532",
        "file": "pricing/proposals/compute.json",
        "rate_id": "rate.profile.test.gpu-hour",
        "catalog_item_id": PROFILE,
        "kind": "derived_gpu_hour",
        "meter": "gpu_hour",
        "amount": "8.00",
        "currency": "USD",
    }
    ref.update(over)
    return ref


def make_coverage(external=(), leads=()):
    return {
        "schema_version": "proposed-0.1",
        "contract_status": "proposed",
        "targets": [
            {"catalog_item_id": ACCEL, "kind": "accelerator", "catalog_item_version": ACCEL_VERSION},
            {"catalog_item_id": PROFILE, "kind": "compute_profile", "catalog_item_version": PROFILE_VERSION,
             "accelerator_count": PROFILE_GPUS},
        ],
        "external_sources": {"research-pr-532": {"url": "https://example.com/research/pull/532"}},
        "external_observations": list(external),
        "unverified_leads": list(leads),
    }


def default_observations():
    return [
        make_obs(),
        make_obs(id="msrp.accel.test.2026-12-01", kind="launch_msrp", availability="announced",
                 announced_on="2026-01-15"),
        make_obs(id="unavailable.accel.test.alt.2026-12-01", kind="unavailable", price=None,
                 availability="call_for_price"),
        make_obs(id="instance-hour.profile.test.2026-12-01", catalog_item_id=PROFILE,
                 catalog_item_version=PROFILE_VERSION, kind="instance_hour", unit="instance_hour",
                 price={"amount": INSTANCE_PRICE, "currency": "USD"}, gpus_per_instance=PROFILE_GPUS,
                 availability="on_demand_published"),
    ]


def make_ledger(observations):
    return {"schema_version": "proposed-0.1", "contract_status": "proposed",
            "captured_at": CAPTURED_AT, "observations": observations}


class Scratch:
    """Writes synthetic ledger and coverage docs to a temp dir and loads them."""

    def __init__(self, observations=None, coverage=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.ledger = make_ledger(default_observations() if observations is None else observations)
        self.coverage = make_coverage() if coverage is None else coverage

    def load(self, extra_ledgers=()):
        lp = self.dir / "ledger.json"
        lp.write_text(json.dumps(self.ledger))
        cp = self.dir / "coverage.json"
        cp.write_text(json.dumps(self.coverage))
        paths = [lp]
        for i, doc in enumerate(extra_ledgers):
            p = self.dir / f"extra{i}.json"
            p.write_text(json.dumps(doc))
            paths.append(p)
        return pricing.load_all(paths, cp)

    def close(self):
        self.tmp.cleanup()


class RepositoryData(unittest.TestCase):
    """Invariant tests over the committed pricing/ data (AGENTS.md: never pin record ids)."""

    def setUp(self):
        self.cov, self.obs, self.probs = pricing.load_all()

    def test_committed_data_validates(self):
        self.assertEqual(list(self.probs), [])

    def test_every_target_is_covered(self):
        rows = pricing.coverage_report(self.cov, self.obs)
        self.assertEqual(len(rows), len(self.cov["_targets"]))
        self.assertEqual([r for r in rows if r["gaps"]], [])

    def test_export_is_v1_shaped_and_drops_unavailable(self):
        rates, skipped = pricing.to_v1_rates(self.obs)
        pb = {"schema_version": "1.0.0", "id": "test-export", "revision": 1,
              "captured_at": "2026-12-04T00:34:00Z", "rates": rates}
        self.assertEqual(pricing.check_v1_pricebook(pb), [])
        ids = {r["id"] for r in rates}
        self.assertFalse(any(i.startswith("unavailable.") for i in ids))
        unavailable_skips = [s for s in skipped if s.endswith("(never exported as zero)")]
        self.assertEqual(len(unavailable_skips), sum(1 for o in self.obs if o["kind"] == "unavailable"))
        self.assertTrue(all(r["unit_price"]["amount"] != "0" for r in rates))

    def test_multi_gpu_instance_hour_is_derived_and_labelled(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        multi = [o for o in self.obs if o["kind"] == "instance_hour" and o["gpus_per_instance"] > 1]
        if not multi:
            self.skipTest("no multi-GPU instance_hour observation in the committed ledger")
        for o in multi:
            with self.subTest(observation=o["id"]):
                r = next(r for r in rates if r["id"] == f"{o['id']}.per-gpu")
                self.assertEqual(r["meter"], "gpu_hour")
                self.assertEqual(r["unit_price"]["amount"], pricing.fmt(pricing.per_gpu_hour(o)))
                self.assertEqual(r["unit_price"]["currency"], o["price"]["currency"])
                self.assertTrue(any("DERIVED" in c and f"/ {o['gpus_per_instance']}" in c for c in r["conditions"]),
                                r["conditions"])

    def test_single_gpu_instance_hour_is_not_labelled_derived(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        single = [o for o in self.obs if o["kind"] == "instance_hour" and o["gpus_per_instance"] == 1]
        if not single:
            self.skipTest("no single-GPU instance_hour observation in the committed ledger")
        for o in single:
            with self.subTest(observation=o["id"]):
                r = next(r for r in rates if r["id"] == f"{o['id']}.per-gpu")
                self.assertEqual(r["unit_price"]["amount"], o["price"]["amount"])
                self.assertFalse(any("DERIVED" in c for c in r["conditions"]), r["conditions"])

    def test_msrp_rates_are_never_labelled_as_observed_retail(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        for o in self.obs:
            if o["kind"] != "launch_msrp":
                continue
            with self.subTest(observation=o["id"]):
                r = next(r for r in rates if r["id"] == o["id"])
                self.assertTrue(any("NOT an observed retail price" in c for c in r["conditions"]), r["id"])

    def test_retail_offer_rates_carry_basis_seller_and_condition(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        retail = [o for o in self.obs if o["kind"] == "retail_offer"]
        if not retail:
            self.skipTest("no retail_offer observation in the committed ledger")
        for o in retail:
            with self.subTest(observation=o["id"]):
                r = next(r for r in rates if r["id"] == o["id"])
                label = next(c for c in r["conditions"] if c.startswith("Price observation kind"))
                self.assertIn("not a completed sale", label)
                expected_seller = ("marketplace third-party seller (not the site operator)"
                                   if o["seller_type"] == "marketplace_third_party" else "retailer selling directly")
                self.assertIn(expected_seller, label)
                self.assertIn(f"condition: {o['condition'].replace('_', ' ')}", label)
                self.assertIn(f"availability at capture: {o['availability']}", label)
                self.assertIn(o["seller"]["domain"], r["conditions"][0])
                self.assertEqual(r["unit_price"], {"amount": o["price"]["amount"], "currency": o["price"]["currency"]})

    def test_export_preserves_each_observations_currency_and_region(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        priced = [o for o in self.obs if o["kind"] != "unavailable"]
        if not priced:
            self.skipTest("no priced observation in the committed ledger")
        for o in priced:
            rid = f"{o['id']}.per-gpu" if o["kind"] == "instance_hour" else o["id"]
            with self.subTest(observation=o["id"]):
                r = next(r for r in rates if r["id"] == rid)
                self.assertEqual(r["region"], o["region"])
                self.assertEqual(r["unit_price"]["currency"], o["price"]["currency"])

    def test_unverified_leads_never_count_as_coverage(self):
        rows = pricing.coverage_report(self.cov, self.obs)
        for row in rows:
            covered = [entry for key in ("retail", "unavailable", "msrp", "instance_hour",
                                         "derived_gpu_hour", "external_gpu_hour") for entry in row.get(key, [])]
            for uri in row["unverified_leads"]:
                self.assertFalse(any(uri in entry for entry in covered),
                                 f"lead {uri} counted as coverage in {row['catalog_item_id']}")
            if row["kind"] == "accelerator" and not row["retail"] and not row["unavailable"]:
                self.assertTrue(any("no retail observation" in g for g in row["gaps"]), row)

    def test_instance_hour_sources_are_public_https_and_not_current(self):
        inst = [o for o in self.obs if o["kind"] == "instance_hour"]
        if not inst:
            self.skipTest("no instance_hour observation in the committed ledger")
        for o in inst:
            self.assertTrue(pricing.is_public_https(o["source_uri"]), o["source_uri"])
            self.assertNotIn("/current/", o["source_uri"])

    def test_external_gpu_hour_references_match_derivation(self):
        for ref in self.cov["external_observations"]:
            if ref["kind"] != "derived_gpu_hour":
                continue
            with self.subTest(rate_id=ref["rate_id"]):
                derived = {
                    (pricing.per_gpu_hour(obs), obs["price"]["currency"])
                    for obs in self.obs
                    if obs["kind"] == "instance_hour" and obs["catalog_item_id"] == ref["catalog_item_id"]
                }
                self.assertIn((Decimal(ref["amount"]), ref["currency"]), derived)


class Rejections(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()

    def tearDown(self):
        self.s.close()

    def assertProblem(self, fragment, extra_ledgers=()):
        _, _, probs = self.s.load(extra_ledgers)
        self.assertTrue(any(fragment in p for p in probs), f"{fragment!r} not in {list(probs)}")

    def mutate(self, obs_id, **changes):
        o = next(o for o in self.s.ledger["observations"] if o["id"] == obs_id)
        o.update(changes)
        return o

    def test_unavailable_with_price_rejected(self):
        self.mutate("unavailable.accel.test.alt.2026-12-01", price={"amount": "13999.95", "currency": "USD"})
        self.assertProblem("unavailable observations carry price null")

    def test_zero_price_rejected(self):
        self.mutate("retail.accel.test.2026-12-01", price={"amount": "0", "currency": "USD"})
        self.assertProblem("never zero")

    def test_float_amount_rejected(self):
        self.mutate("retail.accel.test.2026-12-01", price={"amount": 299.0, "currency": "USD"})
        self.assertProblem("not a v1 decimal string")

    def test_gpu_count_must_match_profile(self):
        self.mutate("instance-hour.profile.test.2026-12-01", gpus_per_instance=PROFILE_GPUS + 2)
        self.assertProblem(f"!= profile accelerator_count {PROFILE_GPUS}")

    def test_catalog_version_must_match_target(self):
        self.mutate("msrp.accel.test.2026-12-01", catalog_item_version="2020-01-01")
        self.assertProblem(f"!= target {ACCEL_VERSION}")

    def test_instance_hour_cannot_price_an_accelerator(self):
        self.mutate("instance-hour.profile.test.2026-12-01", catalog_item_id=ACCEL,
                    catalog_item_version=ACCEL_VERSION)
        self.assertProblem("instance_hour must price a compute_profile")

    def test_non_https_source_rejected(self):
        self.mutate("msrp.accel.test.2026-12-01", source_uri="http://example.com/x")
        self.assertProblem("public https URL")

    def test_unknown_target_rejected(self):
        self.mutate("msrp.accel.test.2026-12-01", catalog_item_id="accel.unknown")
        self.assertProblem("is not a coverage target")

    def test_research_reference_requires_a_repo_relative_file(self):
        self.s.coverage["external_observations"] = [make_external_ref()]
        ref = self.s.coverage["external_observations"][0]
        del ref["file"]
        self.assertProblem(pricing.REPO_RELATIVE_PATH_ERROR)
        for value in (None, 12, "", "/rates.json", "../rates.json", "pricing/./rates.json"):
            with self.subTest(value=value):
                ref["file"] = value
                self.assertProblem(pricing.REPO_RELATIVE_PATH_ERROR)

    def test_duplicate_id_across_ledgers_rejected(self):
        extra = copy.deepcopy(self.s.ledger)
        extra["observations"] = extra["observations"][:1]
        self.assertProblem("duplicate observation id", [extra])

    def test_observed_after_capture_rejected(self):
        self.mutate("msrp.accel.test.2026-12-01", observed_at="2026-12-05T00:00:00Z")
        self.assertProblem("after the ledger's captured_at")

    def test_retail_offer_needs_seller_type_and_condition(self):
        o = self.mutate("retail.accel.test.2026-12-01")
        del o["seller_type"], o["condition"]
        _, _, probs = self.s.load()
        self.assertTrue(any("needs seller_type" in p for p in probs), list(probs))
        self.assertTrue(any("needs condition" in p for p in probs), list(probs))

    def test_used_offer_rejected(self):
        self.mutate("retail.accel.test.2026-12-01", condition="used")
        self.assertProblem("only new or unstated-condition offers are in scope")

    def test_retail_only_fields_rejected_elsewhere(self):
        o = next(o for o in self.s.ledger["observations"] if o["kind"] == "launch_msrp")
        o["condition"] = "new"
        self.assertProblem("condition applies to retail_offer only")

    def test_lead_needs_reason_and_known_target(self):
        self.s.coverage["unverified_leads"] = [{
            "catalog_item_id": "accel.unknown", "reported_by": "test", "reported": "test",
            "source_uri": "https://example.com/lead", "why_unverified": "",
        }]
        _, _, probs = self.s.load()
        self.assertTrue(any("why_unverified required" in p for p in probs), list(probs))
        self.assertTrue(any("unverified_leads[0]: catalog_item_id" in p for p in probs), list(probs))

    def test_duplicate_json_keys_rejected(self):
        p = self.s.dir / "dup.json"
        p.write_text('{"a": 1, "a": 2}')
        with self.assertRaises(ValueError):
            pricing.load_json(p)

    def test_missing_coverage_is_reported(self):
        self.s.ledger["observations"] = [o for o in self.s.ledger["observations"] if o["catalog_item_id"] != ACCEL]
        cov, obs, probs = self.s.load()
        self.assertEqual(list(probs), [])
        gaps = {r["catalog_item_id"]: r["gaps"] for r in pricing.coverage_report(cov, obs)}
        self.assertIn("no retail observation and no recorded unavailability", gaps[ACCEL])
        self.assertIn("no launch MSRP and no msrp_gap reason", gaps[ACCEL])

    def test_missing_instance_hour_is_reported(self):
        self.s.coverage["external_observations"] = [make_external_ref()]
        self.s.ledger["observations"] = [o for o in self.s.ledger["observations"] if o["catalog_item_id"] != PROFILE]
        cov, obs, probs = self.s.load()
        self.assertEqual(list(probs), [])
        gaps = {r["catalog_item_id"]: r["gaps"] for r in pricing.coverage_report(cov, obs)}
        self.assertIn("no instance_hour observation", gaps[PROFILE])
        self.assertTrue(any("does not match any derived" in g for g in gaps[PROFILE]), gaps[PROFILE])

    def test_non_terminating_per_gpu_rate_rejected(self):
        o = make_obs(id="instance-hour.profile.test.alt.2026-12-01", catalog_item_id=PROFILE,
                      catalog_item_version=PROFILE_VERSION, kind="instance_hour", unit="instance_hour",
                      price={"amount": "1", "currency": "USD"}, gpus_per_instance=3,
                      availability="on_demand_published")
        with self.assertRaises(ValueError):
            pricing.per_gpu_hour(o)

    def test_v1_check_rejects_instance_hour_meter(self):
        pb = {"schema_version": "1.0.0", "id": "x-pricebook", "revision": 1, "captured_at": CAPTURED_AT,
              "rates": [{"id": "r-one", "catalog_item_id": PROFILE, "catalog_item_version": PROFILE_VERSION,
                         "meter": "instance_hour", "unit_price": {"amount": INSTANCE_PRICE, "currency": "USD"},
                         "valid_from": OBSERVED_AT, "price_type": "list",
                         "provenance": {"source_uri": "https://example.com/x", "checked_at": OBSERVED_AT,
                                        "verification_status": "unverified"}}]}
        self.assertTrue(any("meter 'instance_hour' not in v1" in p for p in pricing.check_v1_pricebook(pb)))


class CoverageReport(unittest.TestCase):
    def test_external_unavailable_reference_counts_toward_coverage(self):
        ref = make_external_ref(file="pricing/proposals/t2.json", rate_id="rate.unavail.accel.test",
                                catalog_item_id=ACCEL, kind="unavailable", meter="one_time",
                                availability="not_listed")
        ref.pop("amount", None)
        ref.pop("currency", None)
        s = Scratch(coverage=make_coverage(external=[ref]),
                    observations=[o for o in default_observations() if o["catalog_item_id"] != ACCEL])
        try:
            cov, obs, probs = s.load()
            self.assertEqual(list(probs), [])
            row = next(r for r in pricing.coverage_report(cov, obs) if r["catalog_item_id"] == ACCEL)
            self.assertNotIn("no retail observation and no recorded unavailability", row["gaps"])
            self.assertTrue(any("research-pr-532" in u for u in row["unavailable"]), row["unavailable"])
        finally:
            s.close()


class DerivedRateCrosscheck(unittest.TestCase):
    def check_rates(self, prices):
        ref = {"source": "research-pr-532", "file": "compute.json", "rate_id": "rate.test",
               "catalog_item_id": "profile.test", "meter": "gpu_hour", "kind": "derived_gpu_hour",
               "amount": "2.50", "currency": "USD"}
        cov = {"external_observations": [ref], "_targets": {"profile.test": {"catalog_item_version": "v1"}}}
        rate = {"id": "rate.test", "catalog_item_id": "profile.test", "catalog_item_version": "v1",
                "meter": "gpu_hour", "unit_price": {"amount": "2.50", "currency": "USD"}}
        obs = [{"kind": "instance_hour", "catalog_item_id": "profile.test", "gpus_per_instance": 2,
                "price": {"amount": amount, "currency": currency}} for amount, currency in prices]
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / ref["file"]
            path.write_text(json.dumps({"rates": [rate]}), encoding="utf-8")
            return pricing.crosscheck(cov, obs, [path])

    def test_amount_and_currency_must_match_the_same_observation(self):
        prices = [("6.00", "USD"), ("5.00", "CAD")]
        problems = self.check_rates(prices)
        self.assertTrue(any("rate.test" in p and "CAD" in p and "USD" in p for p in problems), problems)
        self.assertEqual(problems, self.check_rates(reversed(prices)))

    def test_matching_observation_is_independent_of_ledger_order(self):
        prices = [("5.00", "USD"), ("6.00", "USD")]
        self.assertEqual(self.check_rates(prices), [])
        self.assertEqual(self.check_rates(reversed(prices)), [])


class Crosscheck(unittest.TestCase):
    compute = "pricing/proposals/compute.json"
    retail_book = "pricing/proposals/retail.json"

    def setUp(self):
        self.ref_gpu = make_external_ref(file=self.compute, rate_id="rate.profile.test.gpu-hour",
                                        catalog_item_id=PROFILE, kind="derived_gpu_hour",
                                        meter="gpu_hour", amount="8.00", currency="USD")
        self.ref_gpu_b = make_external_ref(file=self.compute, rate_id="rate.profile.test.gpu-hour-b",
                                          catalog_item_id=PROFILE, kind="derived_gpu_hour",
                                          meter="gpu_hour", amount="8.00", currency="USD")
        self.ref_retail = make_external_ref(file=self.retail_book, rate_id="rate.accel.test.retail",
                                           catalog_item_id=ACCEL, kind="retail_offer",
                                           meter="one_time", amount=RETAIL_PRICE, currency="USD")
        self.s = Scratch(coverage=make_coverage(external=[self.ref_gpu, self.ref_gpu_b, self.ref_retail]))
        self.cov, self.obs, probs = self.s.load()
        self.assertEqual(list(probs), [])
        self.tmp = tempfile.TemporaryDirectory()
        self.gpu_rate = {"id": self.ref_gpu["rate_id"], "catalog_item_id": PROFILE,
                         "catalog_item_version": PROFILE_VERSION, "meter": "gpu_hour",
                         "unit_price": {"amount": "8.00", "currency": "USD"}}
        self.gpu_rate_b = {"id": self.ref_gpu_b["rate_id"], "catalog_item_id": PROFILE,
                           "catalog_item_version": PROFILE_VERSION, "meter": "gpu_hour",
                           "unit_price": {"amount": "8.00", "currency": "USD"}}
        self.retail_rate = {"id": self.ref_retail["rate_id"], "catalog_item_id": ACCEL,
                            "catalog_item_version": ACCEL_VERSION, "meter": "one_time",
                            "unit_price": {"amount": RETAIL_PRICE, "currency": "USD"}}
        self.books = {self.compute: [self.gpu_rate, self.gpu_rate_b], self.retail_book: [self.retail_rate]}

    def tearDown(self):
        self.tmp.cleanup()
        self.s.close()

    def run_check(self, *names):
        paths = []
        for name in names or self.books:
            path = pathlib.Path(self.tmp.name) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"rates": self.books[name]}), encoding="utf-8")
            paths.append(path)
        return pricing.crosscheck(self.cov, self.obs, paths)

    def test_matching_pricebooks_pass(self):
        self.assertEqual(self.run_check(), [])

    def test_reference_without_a_named_file_is_reported(self):
        ref = next(e for e in self.cov["external_observations"] if e["rate_id"] == self.ref_gpu["rate_id"])
        del ref["file"]
        problems = pricing.crosscheck(self.cov, self.obs, [])
        self.assertTrue(any(pricing.REPO_RELATIVE_PATH_ERROR in p for p in problems), problems)

    def test_reference_without_a_rate_id_is_reported(self):
        ref = next(e for e in self.cov["external_observations"] if e["rate_id"] == self.ref_gpu["rate_id"])
        del ref["rate_id"]
        problems = pricing.crosscheck(self.cov, self.obs, [])
        self.assertTrue(any("reference has no rate_id" in p for p in problems), problems)

    def test_changed_amount_is_reported(self):
        self.gpu_rate["unit_price"]["amount"] = "7.00"
        problems = self.run_check()
        self.assertTrue(any("!= coverage.json" in p for p in problems), problems)
        self.assertTrue(any(f"{INSTANCE_PRICE} / {PROFILE_GPUS}" in p for p in problems), problems)

    def test_missing_rate_is_reported(self):
        self.books[self.retail_book].remove(self.retail_rate)
        self.assertIn(f"{self.ref_retail['rate_id']}: absent from named pricebook {self.retail_book}",
                      self.run_check())

    def test_rate_in_other_book_does_not_satisfy_named_reference(self):
        self.books[self.compute].remove(self.gpu_rate)
        self.books[self.retail_book].append(self.gpu_rate)
        problems = self.run_check()
        self.assertTrue(any(self.compute in p and self.gpu_rate["id"] in p for p in problems), problems)

    def test_other_book_cannot_mask_wrong_amount_in_either_order(self):
        self.books[self.retail_book].append(copy.deepcopy(self.gpu_rate))
        self.gpu_rate["unit_price"]["amount"] = "7.00"
        problems = self.run_check(self.compute, self.retail_book)
        self.assertEqual(problems, self.run_check(self.retail_book, self.compute))
        self.assertTrue(any(self.gpu_rate["id"] in p and "!= coverage.json" in p for p in problems), problems)

    def test_same_basename_outside_the_named_directory_does_not_match(self):
        wrong = "archive/" + pathlib.PurePosixPath(self.compute).name
        self.books[wrong] = self.books.pop(self.compute)
        self.assertIn(f"{self.compute}: named pricebook not supplied", self.run_check())

    def test_unreadable_named_file_is_reported(self):
        self.assertEqual(self.run_check(), [])
        root = pathlib.Path(self.tmp.name)
        (root / self.compute).unlink()
        problems = pricing.crosscheck(self.cov, self.obs, [root / self.compute, root / self.retail_book])
        self.assertTrue(any(self.compute in p and "cannot read" in p for p in problems), problems)

    def test_two_inputs_for_one_source_are_ambiguous_in_either_order(self):
        other = "other-checkout/" + self.compute
        self.books[other] = copy.deepcopy(self.books[self.compute])
        problems = self.run_check(other, self.compute, self.retail_book)
        self.assertEqual(problems, self.run_check(self.retail_book, self.compute, other))
        self.assertIn(f"{self.compute}: multiple inputs match the named pricebook", problems)

    def test_one_file_cannot_also_supply_a_shorter_declared_path(self):
        short = pathlib.PurePosixPath(self.compute).name
        ref = next(e for e in self.cov["external_observations"] if e["rate_id"] == self.ref_gpu["rate_id"])
        ref["file"] = short
        self.assertIn(f"{short}: named pricebook not supplied", self.run_check())
        self.books[short] = [self.gpu_rate]
        self.assertEqual(self.run_check(), [])

    def test_duplicate_id_within_named_book_is_rejected_in_either_row_order(self):
        other = copy.deepcopy(self.gpu_rate)
        other["unit_price"]["amount"] = "7.00"
        self.books[self.compute].append(other)
        problems = self.run_check()
        self.books[self.compute].reverse()
        self.assertEqual(problems, self.run_check())
        self.assertIn(f"{self.gpu_rate['id']}: duplicate rate ID in named pricebook {self.compute}", problems)


if __name__ == "__main__":
    unittest.main()
