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
            records = [json.loads(p.read_text()) for p in v.RECORDS.glob("*.json")]
            eligible = {r["id"] for r in records if r["spec"]["v1_projection"]["eligible"]}
            self.assertEqual({p.stem for p in out_dir.glob("*.json")}, eligible)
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

    def test_eligible_records_have_published_spec_facts_and_official_lifecycle(self):
        for p in sorted((REPO / "catalog" / "accelerator-vendors" / "records").glob("*.json")):
            r = json.loads(p.read_text())
            s = r["spec"]
            if not s["v1_projection"]["eligible"]:
                continue
            self.assertEqual(s["memory_gb"]["basis"], "published", r["id"])
            self.assertEqual(s["backends"]["basis"], "published", r["id"])
            for prec in v.V1_PRECISIONS:
                self.assertEqual(s["precision_assessment"][prec]["basis"], "published", (r["id"], prec))
            self.assertIn(s["lifecycle"]["basis"], ("published", "inferred"), r["id"])
            self.assertTrue(v.fact_has_official_source(s["lifecycle"], s["vendor"]), r["id"])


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

    def _eligible_spec(self):
        return {
            "memory_kind": "dedicated",
            "accelerator_type": "gpu",
            "vendor": "AMD",
            "model_name": "Example GPU",
            "physical_form": "pcie_card",
            "memory_gb": {
                "value": 16,
                "source_uri": "https://www.amd.com/en/products/example.html",
                "locator": "spec table",
                "checked_at": "2026-12-03",
                "basis": "published",
            },
            "board_power_w": {
                "value": 250,
                "source_uri": "https://www.amd.com/en/products/example.html",
                "locator": "spec table",
                "checked_at": "2026-12-03",
                "basis": "published",
            },
            "backends": {
                "value": ["rocm"],
                "source_uri": "https://rocm.docs.amd.com/en/latest/reference/system-requirements.html",
                "locator": "supported GPUs table",
                "checked_at": "2026-12-03",
                "basis": "published",
            },
            "lifecycle": {
                "value": "active",
                "source_uri": "https://www.amd.com/en/products/example.html",
                "locator": "current product page",
                "checked_at": "2026-12-03",
                "basis": "published",
            },
            "precision_assessment": {
                p: {
                    "value": "supported",
                    "source_uri": "https://www.amd.com/en/products/example.html",
                    "locator": "spec table",
                    "checked_at": "2026-12-03",
                    "basis": "published",
                }
                for p in v.V1_PRECISIONS
            },
        }

    def test_inferred_and_non_published_backends_block_projection(self):
        published_proj = v.compute_projection(self._eligible_spec())
        self.assertTrue(published_proj["eligible"], published_proj)
        self.assertEqual(published_proj["spec"]["backends"], ["rocm"])

        for basis, source_uri in (
            ("inferred", "https://www.amd.com/en/products/other-card.html"),
            ("inferred", "https://unofficial-blog.example/rocm-hack"),
            ("unknown", None),
        ):
            spec = self._eligible_spec()
            spec["backends"] = {
                "value": ["rocm"],
                "checked_at": "2026-12-03",
                "basis": basis,
            }
            if source_uri is not None:
                spec["backends"]["source_uri"] = source_uri
                spec["backends"]["locator"] = "note"
            proj = v.compute_projection(spec)
            self.assertFalse(proj["eligible"], (basis, source_uri, proj))
            self.assertIsNone(proj["spec"])
            self.assertIn("no vendor-stated backend", proj["blockers"])

    def test_lifecycle_requires_published_or_official_inferred_source(self):
        for lifecycle_val, expected_status in (
            ("active", "active"),
            ("announced", "preview"),
            ("discontinued", "retired"),
        ):
            for basis in ("published", "inferred"):
                spec = self._eligible_spec()
                spec["lifecycle"]["value"] = lifecycle_val
                spec["lifecycle"]["basis"] = basis
                proj = v.compute_projection(spec)
                self.assertTrue(proj["eligible"], (lifecycle_val, basis, proj))
                self.assertEqual(proj["status"], expected_status)

        blocked_cases = [
            {"value": "active", "source_uri": "https://unofficial-blog.example/rumor",
             "locator": "blog post", "checked_at": "2026-12-03", "basis": "inferred"},
            {"value": "active", "source_uri": "https://www.nvidia.com/en-us/geforce/",
             "locator": "other vendor", "checked_at": "2026-12-03", "basis": "inferred"},
            {"value": "active", "checked_at": "2026-12-03", "basis": "inferred"},
            {"value": "active", "source_uri": "https://unofficial-blog.example/rumor",
             "locator": "blog post", "checked_at": "2026-12-03", "basis": "published"},
            {"value": "active", "source_uri": "https://www.amd.com/en/products/example.html",
             "locator": "page", "checked_at": "2026-12-03", "basis": "unknown"},
            {"value": None, "source_uri": "https://www.amd.com/en/products/example.html",
             "locator": "page", "checked_at": "2026-12-03", "basis": "unknown"},
        ]
        for lifecycle_fact in blocked_cases:
            spec = self._eligible_spec()
            spec["lifecycle"] = lifecycle_fact
            proj = v.compute_projection(spec)
            self.assertFalse(proj["eligible"], (lifecycle_fact, proj))
            self.assertIsNone(proj["spec"])
            self.assertIn("no official vendor lifecycle state for v1 status", proj["blockers"])

    def test_inferred_memory_blocks_and_inferred_power_omitted(self):
        spec = self._eligible_spec()
        spec["board_power_w"]["basis"] = "inferred"
        proj = v.compute_projection(spec)
        self.assertTrue(proj["eligible"], proj)
        self.assertNotIn("rated_power_w", proj["spec"])

        spec_mem = self._eligible_spec()
        spec_mem["memory_gb"]["basis"] = "inferred"
        proj_mem = v.compute_projection(spec_mem)
        self.assertFalse(proj_mem["eligible"], proj_mem)
        self.assertIsNone(proj_mem["spec"])
        self.assertIn("dedicated memory size is not a single published number", proj_mem["blockers"])

    def test_emit_v1_excludes_inferred_backends_and_unofficial_lifecycle(self):
        rid = first_eligible()
        if rid is None:
            self.skipTest("no eligible record")

        def sync_provenance(rec, new_uri):
            cited = set()
            v.errors.clear()
            v.walk_facts(rec["id"], rec["spec"], cited, rec["updated_at"], rec["spec"]["vendor"])
            kept = [p for p in rec["provenance"] if p["source_uri"] in cited]
            if new_uri in cited and all(p["source_uri"] != new_uri for p in kept):
                kept.append({
                    "source_uri": new_uri,
                    "checked_at": rec["updated_at"],
                    "verification_status": "unverified",
                    "notes": "Third-party source used to test projection gate.",
                })
            rec["provenance"] = kept

        for field, expected_blocker in (
            ("backends", "no vendor-stated backend"),
            ("lifecycle", "no official vendor lifecycle state for v1 status"),
        ):
            with Sandbox() as s:
                r = s.load(rid)
                blog_uri = f"https://unofficial-blog.example/{field}"
                r["spec"][field]["basis"] = "inferred"
                r["spec"][field]["source_uri"] = blog_uri
                r["spec"][field]["locator"] = "blog post"
                sync_provenance(r, blog_uri)
                s.save(rid, r)
                self.assertFalse(r["spec"]["v1_projection"]["eligible"], field)
                self.assertIn(expected_blocker, r["spec"]["v1_projection"]["blockers"])
                out_dir = s.tmp / "v1"
                code, out = s.run(emit_dir=out_dir)
                self.assertEqual(code, 0, out)
                self.assertFalse((out_dir / f"{rid}.json").exists(), f"{field} leaked into --emit-v1")


if __name__ == "__main__":
    unittest.main()
