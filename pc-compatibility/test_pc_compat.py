"""Tests for the typed PC compatibility proposal.

Run: python -m unittest discover -s pc-compatibility -v

The PR #2 tests run against real proposed records when a catalog/proposed tree is
available (the repository's own once PR #2 merges, or PC_COMPAT_CATALOG=<dir>);
otherwise they are skipped and say so.
"""
from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

import pc_compat as pc

HERE = Path(__file__).resolve().parent
FIXTURES = json.loads((HERE / "fixtures" / "illustrative" / "builds.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((HERE / "compat-fields.vnext.schema.json").read_text(encoding="utf-8"))
CROSSWALK = json.loads((HERE / "accelerator-crosswalk.json").read_text(encoding="utf-8"))


def _catalog_dir() -> Path | None:
    env = os.environ.get("PC_COMPAT_CATALOG")
    for cand in ([Path(env)] if env else []) + [HERE.parent / "catalog" / "proposed"]:
        if cand.is_dir() and any(cand.glob("motherboard/*.json")):
            return cand
    return None


CATALOG = _catalog_dir()


class VocabularyTest(unittest.TestCase):
    def test_schema_enums_match_vocab(self):
        d, v = SCHEMA["$defs"], pc.VOCAB
        self.assertEqual(set(d["socket"]["enum"]), set(v["sockets"]))
        self.assertEqual(set(d["generation"]["enum"]), set(v["memory_generations"]))
        self.assertEqual(set(d["module_form"]["enum"]), set(v["memory_module_forms"]))
        self.assertEqual(set(d["board_form_factor"]["enum"]), set(v["board_form_factors"]))
        self.assertEqual(set(d["psu_form_factor"]["enum"]), set(v["psu_form_factors"]))

    def test_form_patterns_cover_vocab(self):
        self.assertEqual({k for k, _ in pc._FORM_PATTERNS}, set(pc.VOCAB["memory_module_forms"]))

    def test_every_entry_has_known_basis(self):
        allowed = set(pc.VOCAB["basis_values"])
        for table in ("sockets", "memory_generations", "memory_module_forms", "board_form_factors", "psu_form_factors"):
            for cid, entry in pc.VOCAB[table].items():
                self.assertIn(entry["basis"], allowed, f"{table}.{cid}")

    def test_vendor_socket_labels(self):
        self.assertEqual(pc.socket_id("FCLGA1851"), "lga1851")
        self.assertEqual(pc.socket_id("LGA1851"), "lga1851")
        self.assertEqual(pc.socket_id("SP5 (LGA6096)"), "sp5")
        self.assertEqual(pc.socket_id("  sTR5  (LGA4844) "), "str5")

    def test_same_contact_count_is_not_same_socket(self):
        self.assertNotEqual(pc.socket_id("sTR5 (LGA4844)"), pc.socket_id("SP6 (LGA4844)"))

    def test_unknown_label_is_never_guessed(self):
        self.assertIsNone(pc.socket_id("AM6"))
        self.assertIsNone(pc.socket_id("LGA18"))  # no substring matching
        self.assertIsNone(pc.board_form_id("XL-ATX"))

    def test_memory_text_parsing(self):
        self.assertEqual(pc.generations("DDR5(6400MT/s), MRDIMM(8800MT/s)"), ["ddr5"])
        self.assertEqual(pc.generations("256-bit LPDDR5x"), ["lpddr5x"])
        self.assertEqual(pc.generations("DDR4 UDIMM"), ["ddr4"])
        self.assertEqual(pc.generations("DDR5-4800(MT/s)"), ["ddr5"])
        self.assertEqual(pc.generations(None), [])
        self.assertEqual(sorted(pc.module_forms("DDR5 RDIMM / 3DS-RDIMM / MRDIMM")), ["mrdimm", "rdimm", "rdimm_3ds"])
        self.assertEqual(pc.module_forms("DDR5 MRDIMM"), ["mrdimm"])  # MRDIMM is not also an RDIMM
        self.assertEqual(pc.module_forms("DDR4 LRDIMM"), ["lrdimm"])
        self.assertEqual(pc.module_forms("DDR5 ECC Registered (RDIMM)"), ["rdimm"])
        self.assertEqual(sorted(pc.module_forms("DDR5 UDIMM / CUDIMM")), ["cudimm", "udimm"])

    def test_board_ecc_text(self):
        self.assertEqual(pc.board_ecc("non-ECC unbuffered only", ["udimm"]), "unsupported")
        self.assertEqual(pc.board_ecc("non-ECC only (UDIMM/CUDIMM)", ["udimm"]), "unsupported")
        self.assertEqual(pc.board_ecc("non-ECC unbuffered listed only", ["udimm"]), "unsupported")
        self.assertEqual(pc.board_ecc("ECC UDIMM accepted but operates in non-ECC mode", ["udimm"]), "inactive")
        self.assertEqual(pc.board_ecc("ECC and non-ECC unbuffered DDR5 listed", ["udimm"]), "supported")
        self.assertEqual(pc.board_ecc(True, ["rdimm", "rdimm_3ds"]), "required")
        self.assertEqual(pc.board_ecc(True, ["udimm"]), "supported")
        self.assertIsNone(pc.board_ecc(None, ["udimm"]))


class IllustrativeFixtureTest(unittest.TestCase):
    def test_fixtures_are_marked_illustrative(self):
        for item in FIXTURES["items"]:
            self.assertTrue(item.get("illustrative"), item["id"])
            self.assertTrue(item["id"].startswith("example-"), item["id"])
            self.assertNotIn("provenance", item)

    def test_fixture_ids_unique(self):
        ids = [i["id"] for i in FIXTURES["items"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_cooler_sockets_require_evidence_for_a_negative_verdict(self):
        build = next(b for b in FIXTURES["builds"] if b["id"] == "am5-baseline")
        items = {d["id"]: d for d in FIXTURES["items"]}
        source = items[build["parts"]["cooler"]]
        for sockets, expected in ((None, "conditional"), ([], "conditional"),
                                  (["LGA1700", "unmapped-label"], "conditional"),
                                  (["LGA1700"], "invalid"), (["AM5", "unmapped-label"], "valid")):
            with self.subTest(sockets=sockets):
                cooler = {**source, "spec": {**source["spec"], "sockets": sockets}}
                parts, settings = pc.resolve_build(build, {**items, cooler["id"]: cooler})
                result = pc.check(parts, settings)
                self.assertEqual(result["status"], expected, result)
                if expected == "conditional":
                    self.assertTrue(any(u["blocks"] and "cooler" in u["name"] for u in result["unknowns"]))

    def test_missing_fit_dimension_is_a_blocking_unknown(self):
        # A null length or height (or a null case limit) must not pass silently.
        base = next(b for b in FIXTURES["builds"] if b["id"] == "am5-baseline")
        items = {d["id"]: d for d in FIXTURES["items"]}
        self.assertEqual(pc.check(*pc.resolve_build(base, items))["status"], "valid")
        cases = [
            ("gpu length", "gpus", "length_mm", "GPU", "length"),
            ("psu length", "psu", "length_mm", "PSU length", None),
            ("cooler height", "cooler", "height_mm", "cooler height", None),
            ("case gpu limit", "case", "max_gpu_length_mm", "GPU", "length"),
            ("case psu limit", "case", "max_psu_length_mm", "PSU length", None),
            ("case cooler limit", "case", "max_cooler_height_mm", "cooler height", None),
        ]
        for label, slot, field, needle, needle2 in cases:
            with self.subTest(missing=label):
                ref = base["parts"][slot]
                ref = ref[0] if isinstance(ref, list) else ref["ref"] if isinstance(ref, dict) else ref
                self.assertIn(field, items[ref]["spec"], f"fixture {ref} lacks {field}")
                changed = {**items[ref], "spec": {**items[ref]["spec"], field: None}}
                result = pc.check(*pc.resolve_build(base, {**items, ref: changed}))
                self.assertEqual(result["status"], "conditional", result)
                self.assertTrue(
                    any(u["blocks"] and needle in u["name"] and (needle2 is None or needle2 in u["name"])
                        for u in result["unknowns"]),
                    result["unknowns"],
                )

    @staticmethod
    def check_cooler_fit(cooler: dict, case: dict) -> tuple[dict, dict]:
        """Check inline parts whose only open question is how this cooler fits this case."""
        def part(kind, **spec):
            return pc.normalize({"id": "synthetic-" + kind, "kind": kind, "spec": spec})

        parts = {
            "cpu": part("cpu", socket="AM5", tdp=100, ppt=100),
            "board": part("motherboard", socket="AM5", form_factor="ATX"),
            "cooler": part("cooler", sockets=["AM5"], **cooler),
            "case": part("chassis", board_form_factors=["ATX"], max_psu_length_mm=180, **case),
            "psu": {"item": part("psu", length_mm=160,
                                 continuous_w=[{"input_v_min": 100, "input_v_max": 240, "watts": 800}])},
        }
        return parts, pc.check(parts)

    def test_aio_cooler_is_a_blocking_unknown(self):
        # A radiator size that is missing, malformed or not in mm must yield a blocking unknown, never valid.
        for label, radiator, case, field in (
            ("case sizes omitted", 360, {}, "top_radiator_mm"),
            ("cooler size missing", None, {"top_radiator_mm": [240, 280, 360]}, "radiator_mm"),
            ("case sizes in cm", 360, {"top_radiator_mm": {"value": [360], "unit": "cm"}}, "top_radiator_mm"),
            ("cooler size in cm", {"value": 36, "unit": "cm"}, {"top_radiator_mm": [36]}, "radiator_mm"),
            ("negative case size", 360, {"top_radiator_mm": [-240, 360]}, "top_radiator_mm"),
            ("infinite case size", 360, {"top_radiator_mm": [360, float("inf")]}, "top_radiator_mm"),
            ("text case size", 360, {"top_radiator_mm": ["240", 360]}, "top_radiator_mm"),
        ):
            with self.subTest(label):
                parts, result = self.check_cooler_fit({"cooler_type": "aio", "radiator_mm": radiator}, case)
                self.assertEqual(result["status"], "conditional", result)
                self.assertEqual([u["name"] for u in result["unknowns"] if u["blocks"]],
                                 ["AIO radiator size or case top radiator sizes not resolved"])
                self.assertIsNone({**parts["cooler"]["compat"], **parts["case"]["compat"]}[field])
                unresolved = parts["cooler"]["unresolved"] + parts["case"]["unresolved"]
                self.assertEqual([u["field"] for u in unresolved if "radiator" in u["field"]], [field])

    def test_aio_radiator_is_checked_against_case_top_mounts(self):
        def fit(radiator, top):
            return self.check_cooler_fit({"cooler_type": "aio", "radiator_mm": radiator}, {"top_radiator_mm": top})[1]

        published = {"value": [360, 240], "unit": "mm", "basis": "published"}
        for radiator, top in ((280, [240, 280]), ({"value": 360, "unit": "mm"}, published)):
            with self.subTest(radiator=radiator, top=top):
                result = fit(radiator, top)
                self.assertEqual((result["status"], result["warnings"]), ("valid", []), result)

        # Inferred sizes still count as a fit, but the result says that they are inferred.
        inferred = fit(360, {**published, "basis": "inferred"})
        self.assertEqual(inferred["status"], "valid", inferred)
        self.assertEqual(inferred["warnings"], ["top_radiator_mm is inferred; the case vendor may not list every size"])

        miss = fit(360, [240, 280])
        self.assertEqual((miss["status"], miss["reasons"]), ("conditional", []), miss)
        self.assertEqual([u["name"] for u in miss["unknowns"] if u["blocks"]],
                         ["radiator (360 mm) does not fit the case top mount; front and side mounts not modelled"])

    def test_coverage_counts_an_aio_without_a_radiator_size(self):
        for cooler_type, unresolved in (("aio", {"radiator_mm": 1}), ("air", {})):
            with self.subTest(cooler_type=cooler_type):
                cooler = {"id": "synthetic-cooler", "kind": "cooler", "spec": {
                    "sockets": ["AM5"], "cooler_type": cooler_type, "height_mm": 150, "radiator_mm": None}}
                cov = pc.coverage({cooler["id"]: cooler})["cooler"]
                self.assertEqual((cov["unresolved"], cov["fully_resolved"]), (unresolved, int(not unresolved)))

    def test_unresolved_cooler_type_is_a_blocking_unknown(self):
        # A cooler that states neither air nor aio gets no fit check, so it must not return valid.
        _, result = self.check_cooler_fit({"cooler_type": "passive"}, {})
        self.assertEqual(result["status"], "conditional", result)
        self.assertEqual([u["name"] for u in result["unknowns"] if u["blocks"]],
                         ["cooler type not resolved: case cooler fit not checked"])

    def test_builds(self):
        items = {d["id"]: d for d in FIXTURES["items"]}
        for b in FIXTURES["builds"]:
            with self.subTest(build=b["id"]):
                parts, settings = pc.resolve_build(b, items)
                r = pc.check(parts, settings)
                self.assertEqual(r["status"], b["expect"], r)
                if "expect_reason" in b:
                    self.assertTrue(any(b["expect_reason"] in x for x in r["reasons"]), r["reasons"])

    def test_normalized_blocks_use_vocab_ids(self):
        v = pc.VOCAB
        for item in FIXTURES["items"]:
            n = pc.normalize(item)
            c = n["compat"]
            with self.subTest(item=item["id"]):
                if "socket" in c and c["socket"] is not None:
                    self.assertIn(c["socket"], v["sockets"])
                for s in c.get("sockets", []):
                    self.assertIn(s, v["sockets"])
                mem = c.get("memory", {})
                for g in mem.get("generations", []):
                    self.assertIn(g, v["memory_generations"])
                for f in mem.get("module_forms", []):
                    self.assertIn(f, v["memory_module_forms"])
                for u in n["unresolved"]:
                    self.assertTrue(u["reason"])

    def test_unresolved_socket_is_reported(self):
        items = {d["id"]: d for d in FIXTURES["items"]}
        n = pc.normalize(items["example-cpu-unknown-socket"])
        self.assertIsNone(n["compat"]["socket"])
        self.assertIn({"field": "socket", "raw": "AM6", "reason": "label not in vocab.json sockets"}, n["unresolved"])

    def test_power_prefers_ppt_and_flags_tdp_fallback(self):
        items = {d["id"]: d for d in FIXTURES["items"]}
        b = next(x for x in FIXTURES["builds"] if x["id"] == "low-headroom")
        r = pc.check(*pc.resolve_build(b, items))
        self.assertEqual(r["power"]["cpu_w"], 230)  # PPT, not the 170 W TDP
        self.assertEqual(r["power"]["demand_w"], 905)
        base = next(x for x in FIXTURES["builds"] if x["id"] == "am5-baseline")
        r = pc.check(*pc.resolve_build(base, items))
        self.assertEqual(r["power"]["cpu_w"], 120)
        self.assertTrue(any("uses TDP" in w for w in r["warnings"]))

    def test_cpu_and_board_required(self):
        with self.assertRaises(ValueError):
            pc.check({"cpu": None, "board": None})

    def test_null_fit_dimensions_are_recorded_in_unresolved(self):
        import copy

        items = {d["id"]: d for d in FIXTURES["items"]}
        base = next(x for x in FIXTURES["builds"] if x["id"] == "am5-baseline")
        cases = [
            ("cooler", "height_mm"),
            ("case", "max_gpu_length_mm"),
            ("case", "max_psu_length_mm"),
            ("case", "max_cooler_height_mm"),
            ("psu", "length_mm"),
            ("gpus", "length_mm"),
        ]
        for slot, field in cases:
            with self.subTest(slot=slot, field=field):
                ref = base["parts"][slot]
                ref = ref[0] if isinstance(ref, list) else ref["ref"] if isinstance(ref, dict) else ref
                doc = copy.deepcopy(items[ref])
                doc["spec"][field] = None
                normalized = pc.normalize(doc)
                self.assertIsNone(normalized["compat"][field])
                self.assertTrue(any(u["field"] == field for u in normalized["unresolved"]))


class CrosswalkTest(unittest.TestCase):
    def test_crosswalk_shape(self):
        refs = [x["gpu_ref"] for x in CROSSWALK["links"]]
        self.assertEqual(len(refs), len(set(refs)))
        for x in CROSSWALK["links"]:
            if x["accelerator_ref"] is not None:
                self.assertRegex(x["accelerator_ref"], r"^[a-z][a-z0-9._:-]{2,119}$")

    @unittest.skipUnless(CATALOG, "no catalog/proposed tree (PR #2) available; set PC_COMPAT_CATALOG")
    def test_crosswalk_covers_every_pr2_gpu(self):
        gpus = {p.stem for p in CATALOG.glob("gpu/*.json")}
        self.assertEqual(gpus, {x["gpu_ref"] for x in CROSSWALK["links"]})


@unittest.skipUnless(CATALOG, "no catalog/proposed tree (PR #2) available; set PC_COMPAT_CATALOG")
class Pr2RecordsTest(unittest.TestCase):
    """Real, sourced PR #2 records. Values asserted here are read from those records."""

    @classmethod
    def setUpClass(cls):
        cls.items = pc.load_catalog(CATALOG)

    def test_every_vendor_label_maps(self):
        cov = pc.coverage(self.items)
        for kind, k in cov.items():
            self.assertEqual(k["unmapped_labels"], {}, kind)
        for kind in ("cpu", "motherboard", "cooler"):
            self.assertNotIn("socket", cov[kind]["unresolved"], kind)
        self.assertNotIn("form_factor", cov["motherboard"]["unresolved"])
        self.assertNotIn("memory.generations", cov["motherboard"]["unresolved"])
        self.assertNotIn("memory.generations", cov["cpu"]["unresolved"])

    def test_known_record_gaps_are_named(self):
        cov = pc.coverage(self.items)
        self.assertEqual(cov["chassis"]["unresolved"].get("board_form_factors"), cov["chassis"]["records"])
        self.assertEqual(cov["psu"]["unresolved"].get("form_factor"), cov["psu"]["records"])
        self.assertEqual(cov["gpu"]["unresolved"].get("accelerator_ref"), cov["gpu"]["records"])

    def test_pr2_cpu_board_sockets_pair_by_id(self):
        # Socketed CPU sockets with no board of the same canonical id. At 27969803 only the
        # Xeon 6 6900P parts (LGA7529) have none: a documented catalog gap, not a parsing gap.
        boards = {pc.normalize(d)["compat"]["socket"] for d in self.items.values() if d["kind"] == "motherboard"}
        orphans = set()
        for d in self.items.values():
            if d["kind"] == "cpu":
                s = pc.normalize(d)["compat"]["socket"]
                if pc.VOCAB["sockets"][s]["mount"] == "socketed" and s not in boards:
                    orphans.add(s)
        self.assertLessEqual(orphans, {"lga7529"})

    def test_ddr5_module_on_ddr4_board_is_caught(self):
        """PR #2 check_builds.py compares only UDIMM vs RDIMM text, so this pair passes there."""
        # Picked by what the records say, not by id, so a rename cannot turn this into a skip.
        # PR #2 rule (check_builds.py, evaluate_diy): UDIMM module ok iff board type text contains UDIMM.
        boards = [pc.normalize(d) for _, d in sorted(self.items.items()) if d["kind"] == "motherboard"
                  and re.search(r"UDIMM", str(pc.fv(d["spec"]["memory"]["type"])), re.I)]
        modules = [pc.normalize(d) for _, d in sorted(self.items.items()) if d["kind"] == "memory_module"]
        b = next((x for x in boards if x["compat"]["memory"]["generations"] == ["ddr4"]), None)
        m = next((x for x in modules if x["compat"]["generation"] == "ddr5"
                  and x["compat"]["module_form"] == "udimm"), None)
        self.assertIsNotNone(b, "no DDR4 UDIMM board record in the catalog")
        self.assertIsNotNone(m, "no DDR5 UDIMM module record in the catalog")
        cpu = {"kind": "cpu", "item_ref": "x", "unresolved": [], "compat": {
            "socket": b["compat"]["socket"], "memory": {"generations": [], "module_forms": [], "ecc": None, "channels": 2},
            "power": {"tdp_w": 65, "ppt_w": None}}}  # stand-in: PR #2 has no CPU record for the DDR4 boards
        r = pc.check({"cpu": cpu, "board": b, "memory": {"module": m, "count": 2}})
        self.assertEqual(r["status"], "invalid")
        self.assertTrue(any("ddr5 module on a board that takes ddr4" in x for x in r["reasons"]))

    def test_reference_builds_agree_with_check_builds(self):
        # Every DIY reference build in catalog/proposed/build/, checked through the typed fields.
        # The parts come from the build records, so renaming a part (which check_builds.py makes
        # the build follow) cannot turn this into a skip. Power demand must equal the stored
        # check_builds.py figure, and only builds stored as invalid may have reasons.
        builds = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((CATALOG / "build").glob("*.json"))]
        diy = [d for d in builds if d["spec"].get("build_kind") == "diy"]
        self.assertTrue(any(d["spec"]["validity"]["status"] == "valid" for d in diy),
                        "no valid DIY reference build in catalog/proposed/build")
        for doc in diy:
            spec, p = doc["spec"], doc["spec"]["parts"]
            build = {"parts": {"cpu": p["cpu"]["ref"], "cpu_count": p["cpu"].get("count", 1), "board": p["board"],
                               "memory": {"module": p["memory"]["module"], "count": p["memory"]["modules"]},
                               "cooler": p.get("cooler"), "case": p.get("case"), "psu": p.get("psu"),
                               "gpus": [g["ref"] for g in p.get("gpus", [])]},
                     "settings": spec["settings"]}
            with self.subTest(build=doc["id"]):
                r = pc.check(*pc.resolve_build(build, self.items))
                self.assertEqual(r["power"]["demand_w"], spec["derived"]["power"]["demand_w"])
                if spec["validity"]["status"] == "invalid":
                    self.assertNotEqual(r["reasons"], [])
                else:
                    self.assertEqual(r["reasons"], [])


if __name__ == "__main__":
    unittest.main()
