"""Invariants for the proposed reference build checker."""
import copy
import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import check_builds as builds  # noqa: E402


class BuildPriceTest(unittest.TestCase):
    def test_unpriced_offer_keeps_the_total_unknown(self):
        system = {"id": "test-system", "price": {"value": {"amount": 900, "currency": "USD", "price_type": "launch_msrp"}}}
        offer = {"basis": "unknown", "value": None, "note": "Quote required",
                 "source_uri": "https://example.org/quote", "checked_at": "2026-01-02"}
        with patch.dict(builds.OFFERS, {system["id"]: offer}):
            line = builds.price_line("system", system["id"], system, 1)
        price = builds.price_summary([line])
        self.assertEqual(price["status"], "partial")
        self.assertIsNone(price["total"])
        self.assertEqual(price["known_subtotal"], 0)
        self.assertEqual(price["missing"], ["system: test-system (Quote required)"])
        self.assertIsNone(line["unit_usd"])
        self.assertIsNone(line["price_type"])
        self.assertEqual(line["source_uri"], offer["source_uri"])
        self.assertEqual(line["checked_at"], offer["checked_at"])

    def test_partial_build_only_subtotals_priced_parts(self):
        offer = {"value": None, "basis": "unknown", "checked_at": "2026-01-02"}
        cpu_price = {"value": {"amount": 125, "currency": "USD", "price_type": "offer"}}
        with patch.dict(builds.OFFERS, {"test-board": offer}):
            board = builds.price_line("board", "test-board", {"id": "test-board"}, 1)
            cpu = builds.price_line("CPU", "test-cpu", {"id": "test-cpu", "price": cpu_price}, 2)
        price = builds.price_summary([board, cpu])
        self.assertEqual(price["status"], "partial")
        self.assertIsNone(price["total"])
        self.assertEqual(price["known_subtotal"], 250)
        self.assertEqual(price["missing"], ["board: test-board (no price fact)"])


class BuildSlotTest(unittest.TestCase):
    def test_cpu_count_must_fit_the_board(self):
        specs = (doc["spec"] for _, doc in builds.BUILDS.values())
        spec = next((s for s in specs if s["build_kind"] == "diy"
                     and s["validity"]["status"] == "valid"
                     and builds.fv(builds.get(s["parts"]["board"]).get("sockets_count")) == 1), None)
        if spec is None:
            self.skipTest("no valid single-socket reference build")
        self.assertEqual(builds.evaluate(spec)["validity"]["status"], "valid")
        changed = copy.deepcopy(spec)
        changed["parts"]["cpu"]["count"] = 2
        validity = builds.evaluate(changed)["validity"]
        self.assertEqual(validity["status"], "invalid", validity)
        self.assertIn("2 CPUs on a 1-socket board", validity["reasons"])

        board = builds.get(spec["parts"]["board"])
        with patch.dict(board, sockets_count={"value": None}):
            validity = builds.evaluate(spec)["validity"]
            self.assertEqual(validity["status"], "conditional", validity)
            self.assertIn({"name": "board CPU socket count not in catalog", "blocks": True}, validity["unknowns"])

    def test_two_devices_cannot_share_a_board_slot(self):
        for key, kind in (("gpus", "PCIe"), ("m2", "M.2")):
            with self.subTest(parts=key):
                # Change only the slot, keeping the part counts, prices and power draw fixed.
                specs = (doc["spec"] for _, doc in builds.BUILDS.values())
                spec = next((s for s in specs if s["build_kind"] == "diy"
                             and s["validity"]["status"] == "valid"
                             and len(s["parts"].get(key) or []) >= 2), None)
                if spec is None:
                    self.skipTest(f"no valid reference build with two {kind} devices")
                self.assertEqual(builds.evaluate(spec)["validity"]["status"], "valid")
                changed = copy.deepcopy(spec)
                devices = changed["parts"][key]
                slot = devices[0]["slot"]
                devices[1]["slot"] = slot
                validity = builds.evaluate(changed)["validity"]
                self.assertEqual(validity["status"], "invalid", validity)
                self.assertIn(f"2 devices assigned to {kind} slot {slot}", validity["reasons"])
