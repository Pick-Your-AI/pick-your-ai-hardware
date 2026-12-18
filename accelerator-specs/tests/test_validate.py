"""Tests for accelerator-specs/tools/validate.py.

    python3 -m unittest discover -s accelerator-specs/tests

Set PYA_RESEARCH_ROOT to a pick-your-ai-research checkout to also run the
cross-check against the pinned research commit.
"""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import validate as V  # noqa: E402


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


COVERAGE = load(os.path.join(ROOT, "coverage.json"))
SOURCE_IDS = {s["id"] for s in load(os.path.join(ROOT, "sources.json"))["sources"]}


def record(cid):
    return load(os.path.join(ROOT, "records", cid + ".json"))


def errors_for(rec, sources=SOURCE_IDS, name=None):
    errs = []
    V.check_record(rec, name or rec["catalog_id"] + ".json", sources, COVERAGE, errs)
    return errs


def fixture():
    return load(os.path.join(HERE, "fixtures", "synthetic-unified-soc.json"))


class RepositoryData(unittest.TestCase):
    def test_all_records_pass(self):
        errors, warnings, records = V.validate(ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertEqual(sorted(records), COVERAGE["catalog_ids"])
        self.assertEqual(len(records), 16)

    def test_output_is_deterministic(self):
        outs = []
        for _ in range(2):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = V.main(["--summary"])
            self.assertEqual(rc, 0)
            outs.append(buf.getvalue())
        self.assertEqual(outs[0], outs[1])
        self.assertIn("OK: 16 records", outs[0])

    def test_every_record_is_dedicated_with_sourced_bandwidth_or_explicit_unknown(self):
        for cid in COVERAGE["catalog_ids"]:
            facts = record(cid)["facts"]
            self.assertEqual(facts["memory_kind"]["value"], "dedicated", cid)
            bw = facts["memory_bandwidth_gb_s"]
            if bw["basis"] == "unknown":
                self.assertIsNone(bw["value"])
                self.assertTrue(bw["note"])
            else:
                self.assertEqual(bw["rate_basis"], "vendor_peak", cid)

    def test_a100_variant_ambiguity_is_explicit(self):
        facts = record("nvidia-a100-80gb")["facts"]
        bw = facts["memory_bandwidth_gb_s"]
        self.assertEqual(bw["basis"], "unknown")
        self.assertEqual({v["variant"]: v["value"] for v in bw["variant_values"]}, {"80GB PCIe": 1935, "80GB SXM": 2039})
        self.assertEqual(facts["rated_power"]["basis"], "unknown")

    def test_marketing_ai_tops_never_gets_a_precision(self):
        for cid in ("nvidia-geforce-rtx-5060", "nvidia-geforce-rtx-5060-ti-8gb", "nvidia-rtx-pro-4000-blackwell-sff"):
            ai = [e for e in record(cid)["throughput"] if e.get("label") == "AI TOPS"]
            self.assertEqual(len(ai), 1, cid)
            self.assertEqual((ai[0]["precision"], ai[0]["sparsity"]), ("unspecified", "unspecified"), cid)


class RecordRules(unittest.TestCase):
    def setUp(self):
        self.r5090 = record("nvidia-geforce-rtx-5090")

    def assertError(self, errs, needle):
        self.assertTrue(any(needle in e for e in errs), f"{needle!r} not in {errs}")

    def test_synthetic_unified_fixture_passes(self):
        self.assertEqual(errors_for(fixture(), {"synthetic-source"}), [])

    def test_unified_needs_addressable_memory(self):
        rec = fixture()
        del rec["facts"]["memory_addressable_gb"]
        self.assertError(errors_for(rec, {"synthetic-source"}), "unified memory needs memory_addressable_gb")

    def test_addressable_needs_basis_and_cannot_exceed_installed(self):
        rec = fixture()
        del rec["facts"]["memory_addressable_gb"]["addressable_basis"]
        self.assertError(errors_for(rec, {"synthetic-source"}), "addressable_basis is required")
        rec = fixture()
        rec["facts"]["memory_addressable_gb"]["value"] = 256
        self.assertError(errors_for(rec, {"synthetic-source"}), "exceeds memory_installed_gb")

    def test_dedicated_rejects_addressable_memory(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_addressable_gb"] = fixture()["facts"]["memory_addressable_gb"]
        rec["facts"]["memory_addressable_gb"]["source_id"] = "nvidia-geforce-compare-page"
        self.assertError(errors_for(rec), "dedicated devices use memory_installed_gb")

    def test_empty_throughput_needs_reason(self):
        rec = fixture()
        del rec["throughput_unknown"]
        self.assertError(errors_for(rec, {"synthetic-source"}), "empty throughput needs throughput_unknown")

    def test_unknown_fact_must_be_null_with_note(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["pcie_link_lanes"]["value"] = 16
        self.assertError(errors_for(rec), "unknown fact must have value null")
        rec = copy.deepcopy(self.r5090)
        del rec["facts"]["pcie_link_lanes"]["note"]
        self.assertError(errors_for(rec), "needs a note saying what was checked")

    def test_published_fact_needs_value_locator_and_known_source(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_bandwidth_gb_s"]["value"] = None
        self.assertError(errors_for(rec), "use basis unknown for null")
        rec = copy.deepcopy(self.r5090)
        del rec["facts"]["memory_bandwidth_gb_s"]["locator"]
        self.assertError(errors_for(rec), "needs a locator")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_bandwidth_gb_s"]["source_id"] = "a-blog"
        self.assertError(errors_for(rec), "is not in sources.json")

    def test_inferred_fact_needs_note(self):
        rec = copy.deepcopy(self.r5090)
        del rec["facts"]["memory_kind"]["note"]
        self.assertError(errors_for(rec), "inferred fact needs a note")

    def test_units_and_enums(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_bandwidth_gb_s"]["unit"] = "GiB/s"
        self.assertError(errors_for(rec), "unit 'GiB/s' not in ['GB/s']")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_kind"]["value"] = "shared"
        self.assertError(errors_for(rec), "not in ['dedicated', 'unified', 'system']")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["rated_power"]["power_scope"] = "typical"
        self.assertError(errors_for(rec), "power_scope 'typical'")
        rec = copy.deepcopy(self.r5090)
        del rec["facts"]["memory_bandwidth_gb_s"]["rate_basis"]
        self.assertError(errors_for(rec), "rate_basis is required")

    def test_missing_required_and_unknown_fields(self):
        rec = copy.deepcopy(self.r5090)
        del rec["facts"]["pcie_generation"]
        self.assertError(errors_for(rec), "required fact 'pcie_generation' is missing")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_type"] = rec["facts"]["memory_kind"]
        self.assertError(errors_for(rec), "unknown fact 'memory_type'")

    def test_bandwidth_must_match_bus_and_data_rate(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_bandwidth_gb_s"]["value"] = 1700
        self.assertError(errors_for(rec), "!= bus 512 bit / 8 x 28 Gbps = 1792")

    def test_agrees_with_v1_memory_and_power(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_installed_gb"]["value"] = 24
        self.assertError(errors_for(rec), "disagrees with v1 vram_gb 32")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["rated_power"]["value"] = 600
        self.assertError(errors_for(rec), "disagrees with v1 rated_power_w 575")
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["rated_power"] = {"value": None, "unit": "W", "basis": "unknown", "source_id": "nvidia-geforce-compare-page", "note": "x"}
        self.assertError(errors_for(rec), "rated_power is unknown here")

    def test_variant_values_only_on_unknown(self):
        rec = copy.deepcopy(self.r5090)
        rec["facts"]["memory_bandwidth_gb_s"]["variant_values"] = [{"variant": "a", "value": 1}, {"variant": "b", "value": 2}]
        self.assertError(errors_for(rec), "variant_values is only allowed on unknown facts")
        rec = record("nvidia-a100-80gb")
        rec["facts"]["memory_bandwidth_gb_s"]["variant_values"][1]["variant"] = "80GB PCIe"
        self.assertError(errors_for(rec), "variants must be distinct")

    def test_throughput_rules(self):
        thr = self.r5090["throughput"]
        sparse_i = next(i for i, e in enumerate(thr) if e["precision"] == "fp8" and e["sparsity"] == "sparse" and e["accumulate"] == "fp32")
        rec = copy.deepcopy(self.r5090)
        rec["throughput"][sparse_i]["value"] = 100
        self.assertError(errors_for(rec), "is below the dense rate")
        rec = copy.deepcopy(self.r5090)
        rec["throughput"].append(copy.deepcopy(thr[0]))
        self.assertError(errors_for(rec), "duplicate of throughput[0]")
        rec = copy.deepcopy(self.r5090)
        rec["throughput"][1]["precision"] = "unspecified"
        self.assertError(errors_for(rec), "must keep the vendor's label")
        rec = copy.deepcopy(self.r5090)
        rec["throughput"][0]["sparsity"] = "sparse"
        self.assertError(errors_for(rec), "non_tensor rates are dense")
        rec = copy.deepcopy(self.r5090)
        int8 = next(i for i, e in enumerate(thr) if e["precision"] == "int8")
        rec["throughput"][int8]["unit"] = "TFLOPS"
        self.assertError(errors_for(rec), "integer precision rates are in TOPS")
        rec = copy.deepcopy(self.r5090)
        rec["throughput"][0]["basis"] = "unknown"
        self.assertError(errors_for(rec), "omit unknown rates")

    def test_record_identity(self):
        rec = copy.deepcopy(self.r5090)
        self.assertError(errors_for(rec, name="other.json"), "file name must be <catalog_id>.json")
        rec["contract_status"] = "accepted"
        rec["target"]["commit"] = "f" * 40
        errs = errors_for(rec)
        self.assertError(errs, "contract_status must be 'proposed'")
        self.assertError(errs, "must equal the pinned coverage commit")


    def test_checked_at_must_be_a_real_date(self):
        rec = copy.deepcopy(self.r5090)
        rec["checked_at"] = "2026-02-30"
        self.assertError(errors_for(rec), "checked_at must be YYYY-MM-DD")


class TreeRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="accel-specs-test-")
        self.root = os.path.join(self.tmp, "accelerator-specs")
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns("tests", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_validate(self, **kw):
        return V.validate(self.root, **kw)

    def test_missing_and_extra_records(self):
        os.remove(os.path.join(self.root, "records", "nvidia-l40s.json"))
        shutil.copy(os.path.join(HERE, "fixtures", "synthetic-unified-soc.json"), os.path.join(self.root, "records"))
        errors, _, _ = self.run_validate()
        self.assertTrue(any("no record for ['nvidia-l40s']" in e for e in errors), errors)
        self.assertTrue(any("records not in coverage.json ['synthetic-unified-soc']" in e for e in errors), errors)

    def test_orphan_source_and_formatting(self):
        path = os.path.join(self.root, "sources.json")
        doc = load(path)
        extra = dict(doc["sources"][0], id="zz-unused-source")
        doc["sources"].append(extra)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)  # not canonical on purpose
        errors, _, _ = self.run_validate()
        self.assertTrue(any("not cited by any record ['zz-unused-source']" in e for e in errors), errors)
        self.assertTrue(any("sources.json: not in canonical form" in e for e in errors), errors)

    def test_retrieved_at_must_be_a_real_date(self):
        path = os.path.join(self.root, "sources.json")
        doc = load(path)
        doc["sources"][0]["retrieved_at"] = "2031-02-30"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(V.canonical(doc))
        errors, _, _ = self.run_validate()
        self.assertTrue(any("retrieved_at must be YYYY-MM-DD" in e for e in errors), errors)

    def test_evidence_hashes(self):
        ev = os.path.join(self.tmp, "evidence")
        os.mkdir(ev)
        with open(os.path.join(ev, "nvidia-a100-datasheet-2188504.pdf"), "wb") as fh:
            fh.write(b"not the datasheet")
        with open(os.path.join(ev, "nvidia-cuda-gpus.html"), "wb") as fh:
            fh.write(b"<html>changed</html>")
        errors, warnings, _ = self.run_validate(evidence_dir=ev)
        self.assertTrue(any("nvidia-a100-datasheet-2188504: sha256" in e for e in errors), errors)
        self.assertTrue(any("nvidia-cuda-gpus: sha256" in w for w in warnings), warnings)


@unittest.skipUnless(os.environ.get("PYA_RESEARCH_ROOT"), "set PYA_RESEARCH_ROOT to cross-check the research commit")
class ResearchCrossCheck(unittest.TestCase):
    def test_pinned_research_records_match(self):
        errors, _, _ = V.validate(ROOT, research_root=os.environ["PYA_RESEARCH_ROOT"])
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
