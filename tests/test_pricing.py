"""Tests for scripts/pricing.py. Standard library only: python -m unittest discover -s tests -v"""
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

LEDGER = ROOT / "pricing" / "observations" / "accelerator-compute-2026-12-04.json"
P4DE = "aws-ec2-p4de-24xlarge-us-east-1"


def obs_by_id(doc, prefix):
    return next(o for o in doc["observations"] if o["id"].startswith(prefix))


class Scratch:
    """Writes modified copies of the ledger and coverage files to a temp dir."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.ledger = json.loads(LEDGER.read_text())
        self.coverage = json.loads(pricing.COVERAGE.read_text())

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
    def setUp(self):
        self.cov, self.obs, self.probs = pricing.load_all()

    def test_committed_data_validates(self):
        self.assertEqual(list(self.probs), [])

    def test_every_target_is_covered(self):
        rows = pricing.coverage_report(self.cov, self.obs)
        self.assertEqual(len(rows), 18)  # 16 accelerators + 2 AWS compute profiles
        self.assertEqual([r for r in rows if r["gaps"]], [])

    def test_export_is_v1_shaped_and_drops_unavailable(self):
        rates, skipped = pricing.to_v1_rates(self.obs)
        pb = {"schema_version": "1.0.0", "id": "test-export", "revision": 1,
              "captured_at": "2026-12-04T00:34:00Z", "rates": rates}
        self.assertEqual(pricing.check_v1_pricebook(pb), [])
        ids = {r["id"] for r in rates}
        self.assertFalse(any(i.startswith("unavailable.") for i in ids))
        self.assertEqual(sum(s.endswith("(never exported as zero)") for s in skipped), 5)
        self.assertTrue(all(r["unit_price"]["amount"] != "0" for r in rates))

    def test_p4de_per_gpu_hour_is_derived_and_labelled(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        r = next(r for r in rates if r["catalog_item_id"] == P4DE)
        self.assertEqual(r["meter"], "gpu_hour")
        self.assertEqual(r["unit_price"]["amount"], "3.43088125")
        self.assertTrue(any("DERIVED" in c and "/ 8" in c for c in r["conditions"]))
        self.assertTrue(any("27.44705" in c and "instance-hour" in c for c in r["conditions"]))

    def test_g6e_single_gpu_rate_is_not_called_derived(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        r = next(r for r in rates if r["catalog_item_id"] == "aws-ec2-g6e-xlarge-us-east-1")
        self.assertEqual(r["unit_price"]["amount"], "1.861")
        self.assertFalse(any("DERIVED" in c for c in r["conditions"]))

    def test_msrp_is_never_labelled_as_observed_retail(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        msrp = [r for r in rates if r["id"].startswith("msrp.")]
        self.assertEqual(len(msrp), 7)
        for r in msrp:
            self.assertTrue(any("NOT an observed retail price" in c for c in r["conditions"]), r["id"])

    def test_retail_offer_export_states_basis_seller_and_condition(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        r = next(r for r in rates if r["id"] == "retail.nvidia-a100-80gb.sabrepc.2026-12-04")
        label = next(c for c in r["conditions"] if c.startswith("Price observation kind"))
        for fragment in ("not a completed sale", "retailer selling directly", "NVD-900-21001-0020-100-00",
                         "condition: not stated", "out_of_stock"):
            self.assertIn(fragment, label)
        self.assertEqual(r["unit_price"], {"amount": "16535.00", "currency": "USD"})

    def test_unverified_leads_never_count_as_coverage(self):
        rows = {r["catalog_item_id"]: r for r in pricing.coverage_report(self.cov, self.obs)}
        r4090 = rows["nvidia-geforce-rtx-4090"]
        self.assertEqual(len(r4090["unverified_leads"]), 1)
        self.assertEqual(r4090["retail"], ["local:retail.nvidia-geforce-rtx-4090.elitehubs-in.2026-12-04 286395.00 INR"])
        self.assertFalse(any("newegg" in o["source_uri"] or "serversupply" in o["source_uri"] for o in self.obs))

    def test_indian_board_offer_keeps_region_currency_and_stock_condition(self):
        rates, _ = pricing.to_v1_rates(self.obs)
        rate = next(r for r in rates if r["id"] == "retail.nvidia-geforce-rtx-4090.elitehubs-in.2026-12-04")
        self.assertEqual(rate["region"], "IN")
        self.assertEqual(rate["unit_price"], {"amount": "286395.00", "currency": "INR"})
        self.assertTrue(any("out_of_stock" in condition for condition in rate["conditions"]))

    def test_aws_rates_cite_the_immutable_offer_version(self):
        for o in self.obs:
            if o["kind"] == "instance_hour":
                self.assertIn("/AmazonEC2/20261203190139/us-east-1/", o["source_uri"])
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

    def test_unavailable_with_price_rejected(self):
        obs_by_id(self.s.ledger, "unavailable.nvidia-a100-80gb.central")["price"] = {"amount": "13999.95", "currency": "USD"}
        self.assertProblem("unavailable observations carry price null")

    def test_zero_price_rejected(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5060.")["price"]["amount"] = "0"
        self.assertProblem("never zero")

    def test_float_amount_rejected(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5060.")["price"]["amount"] = 299.0
        self.assertProblem("not a v1 decimal string")

    def test_gpu_count_must_match_profile(self):
        obs_by_id(self.s.ledger, "instance-hour.aws-ec2-p4de")["gpus_per_instance"] = 4
        self.assertProblem("!= profile accelerator_count 8")

    def test_catalog_version_must_match_target(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5080")["catalog_item_version"] = "2026-10-01"
        self.assertProblem("!= target 2026-10-18")

    def test_instance_hour_cannot_price_an_accelerator(self):
        o = obs_by_id(self.s.ledger, "instance-hour.aws-ec2-g6e")
        o["catalog_item_id"], o["catalog_item_version"] = "nvidia-l40s", "2026-10-16"
        self.assertProblem("instance_hour must price a compute_profile")

    def test_non_https_source_rejected(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5070.")["source_uri"] = "http://nvidianews.nvidia.com/x"
        self.assertProblem("public https URL")

    def test_unknown_target_rejected(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5070.")["catalog_item_id"] = "nvidia-h100-sxm"
        self.assertProblem("is not a coverage target")

    def test_research_reference_requires_a_repo_relative_file(self):
        ref = next(e for e in self.s.coverage["external_observations"] if e["source"] == "research-pr-532")
        del ref["file"]
        self.assertProblem("file must be a repository-relative pricebook path")
        for value in (None, 12, "", "/rates.json", "../rates.json", "pricing/./rates.json"):
            with self.subTest(value=value):
                ref["file"] = value
                self.assertProblem("file must be a repository-relative pricebook path")

    def test_duplicate_id_across_ledgers_rejected(self):
        extra = copy.deepcopy(self.s.ledger)
        extra["observations"] = extra["observations"][:1]
        self.assertProblem("duplicate observation id", [extra])

    def test_observed_after_capture_rejected(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5070.")["observed_at"] = "2026-12-05T00:00:00Z"
        self.assertProblem("after the ledger's captured_at")

    def test_retail_offer_needs_seller_type_and_condition(self):
        o = obs_by_id(self.s.ledger, "retail.nvidia-a100-80gb.sabrepc")
        del o["seller_type"], o["condition"]
        _, _, probs = self.s.load()
        self.assertTrue(any("needs seller_type" in p for p in probs))
        self.assertTrue(any("needs condition" in p for p in probs))

    def test_used_offer_rejected(self):
        obs_by_id(self.s.ledger, "retail.nvidia-a100-80gb.sabrepc")["condition"] = "used"
        self.assertProblem("only new or unstated-condition offers are in scope")

    def test_retail_only_fields_rejected_elsewhere(self):
        obs_by_id(self.s.ledger, "msrp.nvidia-geforce-rtx-5060.")["condition"] = "new"
        self.assertProblem("condition applies to retail_offer only")

    def test_lead_needs_reason_and_known_target(self):
        lead = self.s.coverage["unverified_leads"][0]
        lead["why_unverified"] = ""
        lead["catalog_item_id"] = "nvidia-h100-sxm"
        _, _, probs = self.s.load()
        self.assertTrue(any("why_unverified required" in p for p in probs))
        self.assertTrue(any("unverified_leads[0]: catalog_item_id" in p for p in probs))

    def test_duplicate_json_keys_rejected(self):
        p = self.s.dir / "dup.json"
        p.write_text('{"a": 1, "a": 2}')
        with self.assertRaises(ValueError):
            pricing.load_json(p)

    def test_missing_coverage_is_reported(self):
        self.s.ledger["observations"] = [o for o in self.s.ledger["observations"]
                                         if o["catalog_item_id"] != "nvidia-geforce-rtx-4090"]
        cov, obs, probs = self.s.load()
        self.assertEqual(list(probs), [])
        gaps = {r["catalog_item_id"]: r["gaps"] for r in pricing.coverage_report(cov, obs)}
        self.assertIn("no retail observation and no recorded unavailability", gaps["nvidia-geforce-rtx-4090"])
        self.assertIn("no launch MSRP and no msrp_gap reason", gaps["nvidia-geforce-rtx-4090"])

    def test_missing_instance_hour_is_reported(self):
        self.s.ledger["observations"] = [o for o in self.s.ledger["observations"] if o["catalog_item_id"] != P4DE]
        cov, obs, _ = self.s.load()
        gaps = {r["catalog_item_id"]: r["gaps"] for r in pricing.coverage_report(cov, obs)}
        self.assertIn("no instance_hour observation", gaps[P4DE])
        self.assertTrue(any("does not match any derived" in g for g in gaps[P4DE]))

    def test_non_terminating_per_gpu_rate_rejected(self):
        o = copy.deepcopy(obs_by_id(self.s.ledger, "instance-hour.aws-ec2-p4de"))
        o["gpus_per_instance"] = 3
        o["price"]["amount"] = "1"
        with self.assertRaises(ValueError):
            pricing.per_gpu_hour(o)

    def test_v1_check_rejects_instance_hour_meter(self):
        pb = {"schema_version": "1.0.0", "id": "x-pricebook", "revision": 1, "captured_at": "2026-12-04T00:00:00Z",
              "rates": [{"id": "r-one", "catalog_item_id": P4DE, "catalog_item_version": "2026-10-18",
                         "meter": "instance_hour", "unit_price": {"amount": "27.44705", "currency": "USD"},
                         "valid_from": "2026-12-04T00:00:00Z", "price_type": "list",
                         "provenance": {"checked_at": "2026-12-04T00:00:00Z", "verification_status": "unverified"}}]}
        self.assertTrue(any("meter 'instance_hour' not in v1" in p for p in pricing.check_v1_pricebook(pb)))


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
    compute = "pricing/proposals/t2-compute-gpu-hour-2026-12-03.json"
    retail = "pricing/proposals/t2-accelerator-retail-2026-12-03.json"

    def setUp(self):
        self.cov, self.obs, _ = pricing.load_all()
        self.tmp = tempfile.TemporaryDirectory()
        self.books = {}
        for e in self.cov["external_observations"]:
            if e["source"] == "research-pr-532":
                t = self.cov["_targets"][e["catalog_item_id"]]
                self.books.setdefault(e["file"], []).append({
                    "id": e["rate_id"], "catalog_item_id": e["catalog_item_id"],
                    "catalog_item_version": t["catalog_item_version"], "meter": e["meter"],
                    "unit_price": {"amount": e["amount"], "currency": e["currency"]},
                })
        self.p4de = next(r for r in self.books[self.compute] if r["catalog_item_id"] == P4DE)

    def tearDown(self):
        self.tmp.cleanup()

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
        ref = next(e for e in self.cov["external_observations"] if e["source"] == "research-pr-532")
        del ref["file"]
        problems = pricing.crosscheck(self.cov, self.obs, [])
        self.assertTrue(any("file must be a repository-relative pricebook path" in p for p in problems), problems)

    def test_reference_without_a_rate_id_is_reported(self):
        ref = next(e for e in self.cov["external_observations"] if e["source"] == "research-pr-532")
        del ref["rate_id"]
        problems = pricing.crosscheck(self.cov, self.obs, [])
        self.assertTrue(any("reference has no rate_id" in p for p in problems), problems)

    def test_changed_amount_is_reported(self):
        self.p4de["unit_price"]["amount"] = "3.43"
        problems = self.run_check()
        self.assertTrue(any("!= coverage.json" in p for p in problems))
        self.assertTrue(any("27.44705 / 8" in p for p in problems))

    def test_missing_rate_is_reported(self):
        missing = next(r for r in self.books[self.retail] if r["catalog_item_id"] == "nvidia-l40s")
        self.books[self.retail].remove(missing)
        self.assertIn(f"{missing['id']}: absent from named pricebook {self.retail}", self.run_check())

    def test_rate_in_other_book_does_not_satisfy_named_reference(self):
        self.books[self.compute].remove(self.p4de)
        self.books[self.retail].append(self.p4de)
        problems = self.run_check()
        self.assertTrue(any(self.compute in p and self.p4de["id"] in p for p in problems), problems)

    def test_other_book_cannot_mask_wrong_amount_in_either_order(self):
        self.books[self.retail].append(copy.deepcopy(self.p4de))
        self.p4de["unit_price"]["amount"] = "3.43"
        problems = self.run_check(self.compute, self.retail)
        self.assertEqual(problems, self.run_check(self.retail, self.compute))
        self.assertTrue(any(self.p4de["id"] in p and "!= coverage.json" in p for p in problems), problems)

    def test_same_basename_outside_the_named_directory_does_not_match(self):
        wrong = "archive/" + pathlib.PurePosixPath(self.compute).name
        self.books[wrong] = self.books.pop(self.compute)
        self.assertIn(f"{self.compute}: named pricebook not supplied", self.run_check())

    def test_unreadable_named_file_is_reported(self):
        self.assertEqual(self.run_check(), [])
        root = pathlib.Path(self.tmp.name)
        (root / self.compute).unlink()
        problems = pricing.crosscheck(self.cov, self.obs, [root / self.compute, root / self.retail])
        self.assertTrue(any(self.compute in p and "cannot read" in p for p in problems), problems)

    def test_two_inputs_for_one_source_are_ambiguous_in_either_order(self):
        other = "other-checkout/" + self.compute
        self.books[other] = self.books[self.compute]
        problems = self.run_check(other, self.compute, self.retail)
        self.assertEqual(problems, self.run_check(self.retail, self.compute, other))
        self.assertIn(f"{self.compute}: multiple inputs match the named pricebook", problems)

    def test_one_file_cannot_also_supply_a_shorter_declared_path(self):
        short = pathlib.PurePosixPath(self.compute).name
        ref = next(e for e in self.cov["external_observations"] if e["rate_id"] == self.p4de["id"])
        ref["file"] = short
        self.assertIn(f"{short}: named pricebook not supplied", self.run_check())
        self.books[short] = [self.p4de]
        self.assertEqual(self.run_check(), [])

    def test_duplicate_id_within_named_book_is_rejected_in_either_row_order(self):
        other = copy.deepcopy(self.p4de)
        other["unit_price"]["amount"] = "3.43"
        self.books[self.compute].append(other)
        problems = self.run_check()
        self.books[self.compute].reverse()
        self.assertEqual(problems, self.run_check())
        self.assertIn(f"{self.p4de['id']}: duplicate rate ID in named pricebook {self.compute}", problems)


if __name__ == "__main__":
    unittest.main()
