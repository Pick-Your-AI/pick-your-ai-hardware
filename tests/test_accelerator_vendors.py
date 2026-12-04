"""Tests for scripts/validate_accelerator_vendors.py. Standard library only:

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import copy
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import validate_accelerator_vendors as v  # noqa: E402


class Sandbox:
    """Copy catalog/accelerator-vendors into a temp root and point the validator at it."""

    def __enter__(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        shutil.copytree(REPO / "catalog" / "accelerator-vendors", self.tmp / "catalog" / "accelerator-vendors")
        self.saved = (v.ROOT, v.BASE, v.RECORDS, v.CROSSWALK)
        v.ROOT = self.tmp
        v.BASE = self.tmp / "catalog" / "accelerator-vendors"
        v.RECORDS = v.BASE / "records"
        v.CROSSWALK = v.BASE / "crosswalk.json"
        return self

    def __exit__(self, *exc):
        v.ROOT, v.BASE, v.RECORDS, v.CROSSWALK = self.saved
        shutil.rmtree(self.tmp)

    def load(self, rid):
        return json.loads((v.RECORDS / f"{rid}.json").read_text())

    def save(self, rid, rec, reproject=True):
        if reproject:
            rec["spec"]["v1_projection"] = v.compute_projection(rec["spec"])
        (v.RECORDS / f"{rid}.json").write_text(json.dumps(rec, indent=2))

    def run(self, **kw):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = v.run(**kw)
        return code, buf.getvalue()


def first(kind):
    for p in sorted((REPO / "catalog" / "accelerator-vendors" / "records").glob("*.json")):
        r = json.loads(p.read_text())
        if r["spec"]["memory_kind"] == kind:
            return r["id"]
    raise AssertionError(f"no {kind} record")


def first_eligible():
    for p in sorted((REPO / "catalog" / "accelerator-vendors" / "records").glob("*.json")):
        r = json.loads(p.read_text())
        if r["spec"]["v1_projection"]["eligible"]:
            return r["id"]
    return None


class NormalPath(unittest.TestCase):
    def test_repository_records_validate(self):
        with Sandbox() as s:
            code, out = s.run()
        self.assertEqual(code, 0, out)
        self.assertIn("OK", out)

    def test_write_is_idempotent(self):
        with Sandbox() as s:
            before = {p.name: p.read_text() for p in v.RECORDS.glob("*.json")}
            code, out = s.run(write=True)
            after = {p.name: p.read_text() for p in v.RECORDS.glob("*.json")}
        self.assertEqual(code, 0, out)
        self.assertEqual(before, after, "stored projections or formatting drift from --write")

    def test_emit_v1_items_match_frozen_spec(self):
        with Sandbox() as s:
            out_dir = s.tmp / "v1"
            code, out = s.run(emit_dir=out_dir)
            self.assertEqual(code, 0, out)
            items = [json.loads(p.read_text()) for p in out_dir.glob("*.json")]
        for item in items:
            self.assertEqual(item["schema_version"], "1.0.0")
            self.assertEqual(item["kind"], "accelerator")
            v.errors.clear()
            v.check_v1_spec(item["id"], item["spec"])
            self.assertEqual(v.errors, [])
            self.assertTrue(item["provenance"][0]["checked_at"].endswith("T00:00:00Z"))

    def test_unified_records_never_project(self):
        for p in (REPO / "catalog" / "accelerator-vendors" / "records").glob("*.json"):
            r = json.loads(p.read_text())
            if r["spec"]["memory_kind"] != "dedicated":
                self.assertFalse(r["spec"]["v1_projection"]["eligible"], r["id"])
                self.assertIsNone(r["spec"]["v1_projection"]["spec"], r["id"])


class EdgeCases(unittest.TestCase):
    def assertFails(self, s, needle, **kw):
        code, out = s.run(**kw)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)

    def test_unified_pool_relabelled_as_vram_is_rejected(self):
        rid = first("unified")
        with Sandbox() as s:
            r = s.load(rid)
            r["spec"]["memory_gb"] = v_fact = {"value": 128, "unit": "GB", "checked_at": "2026-12-03", "basis": "unknown"}
            v_fact["value"] = None
            s.save(rid, r)
            self.assertFails(s, "must not carry memory_gb")

    def test_unified_without_pool_owner_is_rejected(self):
        rid = first("unified")
        with Sandbox() as s:
            r = s.load(rid)
            r["spec"]["shared_pool"]["owner"] = {}
            s.save(rid, r)
            self.assertFails(s, "shared_pool.owner needs repo, kind and id")

    def test_soc_integrated_must_be_unified(self):
        rid = first("unified")
        with Sandbox() as s:
            r = s.load(rid)
            if r["spec"]["physical_form"] != "soc_integrated":
                self.skipTest("first unified record is not SoC-integrated")
            r["spec"]["memory_kind"] = "dedicated"
            s.save(rid, r)
            self.assertFails(s, "memory_kind must be unified")

    def test_external_identity_mapped_twice_is_double_count(self):
        with Sandbox() as s:
            cw = json.loads(v.CROSSWALK.read_text())
            rows = cw["records"]
            link = {"source": "hardware_pr2", "external_id": "dup-device", "relation": "same_device"}
            rows[0].setdefault("links", []).append(dict(link))
            rows[1].setdefault("links", []).append(dict(link))
            v.CROSSWALK.write_text(json.dumps(cw))
            self.assertFails(s, "double count")

    def test_record_missing_from_crosswalk(self):
        with Sandbox() as s:
            cw = json.loads(v.CROSSWALK.read_text())
            dropped = cw["records"].pop(0)["id"]
            v.CROSSWALK.write_text(json.dumps(cw))
            self.assertFails(s, f"record {dropped} missing from crosswalk")

    def test_non_official_source_rejected(self):
        rid = first("dedicated")
        with Sandbox() as s:
            r = s.load(rid)
            fact = next(f for f in r["spec"].values() if isinstance(f, dict) and f.get("basis") == "published")
            old = fact["source_uri"]
            fact["source_uri"] = "https://www.techpowerup.com/gpu-specs/x"
            for p in r["provenance"]:
                if p["source_uri"] == old:
                    r["provenance"].append(dict(p, source_uri=fact["source_uri"]))
                    break
            s.save(rid, r)
            self.assertFails(s, "not an official")

    def test_projection_drift_detected(self):
        rid = first("dedicated")
        with Sandbox() as s:
            r = s.load(rid)
            r["spec"]["v1_projection"] = {"eligible": True, "blockers": [], "spec": {}}
            s.save(rid, r, reproject=False)
            self.assertFails(s, "differs from recomputation")

    def test_unstated_precision_blocks_projection(self):
        rid = first_eligible()
        if rid is None:
            self.skipTest("no eligible record")
        with Sandbox() as s:
            r = s.load(rid)
            r["spec"]["precision_assessment"]["int4"] = {"value": "unstated", "checked_at": "2026-12-03", "basis": "unknown"}
            proj = v.compute_projection(r["spec"])
        self.assertFalse(proj["eligible"])
        self.assertTrue(any("int4" in b for b in proj["blockers"]))

    def test_missing_precision_key_rejected(self):
        rid = first("dedicated")
        with Sandbox() as s:
            r = s.load(rid)
            del r["spec"]["precision_assessment"]["tf32"]
            s.save(rid, r)
            self.assertFails(s, "precision_assessment keys must be exactly")

    def test_uncited_provenance_and_duplicate_key(self):
        rid = first("dedicated")
        with Sandbox() as s:
            r = s.load(rid)
            r["provenance"].append({"source_uri": "https://www.amd.com/unused", "checked_at": "2026-12-03",
                                    "verification_status": "unverified"})
            s.save(rid, r)
            self.assertFails(s, "never cited")
        with Sandbox() as s:
            p = v.RECORDS / f"{rid}.json"
            p.write_text(p.read_text().replace('"tier": "T2"', '"tier": "T2", "tier": "T2"', 1))
            self.assertFails(s, "duplicate key")

    def test_vulkan_maps_to_other_and_unknown_backend_rejected(self):
        spec = {"memory_kind": "dedicated", "accelerator_type": "gpu", "vendor": "AMD", "model_name": "x",
                "physical_form": "pcie_card",
                "memory_gb": {"value": 16, "checked_at": "2026-12-03", "basis": "published"},
                "backends": {"value": ["rocm", "vulkan"], "checked_at": "2026-12-03", "basis": "published"},
                "lifecycle": {"value": "active", "checked_at": "2026-12-03", "basis": "published"},
                "precision_assessment": {p: {"value": "supported", "checked_at": "2026-12-03", "basis": "published"}
                                         for p in v.V1_PRECISIONS}}
        proj = v.compute_projection(spec)
        self.assertTrue(proj["eligible"], proj)
        self.assertEqual(proj["spec"]["backends"], ["rocm", "other"])
        self.assertEqual(proj["spec"]["interconnect"], "pcie")
        rid = first("dedicated")
        with Sandbox() as s:
            r = s.load(rid)
            r["spec"]["backends"]["value"] = ["directml"]
            s.save(rid, r)
            self.assertFails(s, "not in the proposed vocabulary")


if __name__ == "__main__":
    unittest.main()
