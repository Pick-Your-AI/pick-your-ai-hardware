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

    def _eval_gpu_spacing(self, gpu_positions, clearance_slots, *, use_thickness_fallback=False, case_slots=9):
        slots = [
            {"value": {"id": f"SLOT_{pos}", "mechanical": 16, "electrical_lanes": 8, "gen": 5,
                       "root": "CPU", "atx_position": pos}}
            for pos in sorted(set(gpu_positions))
        ]
        gpu_rec = {
            "id": "test-gpu", "_kind": "gpu", "_name": "Test GPU",
            "pcie": {"value": {"gen": 5, "lanes": 8}},
            "vram_gb": {"value": 24},
            "thermal": {"value": "active"},
            "length_mm": {"value": 280},
            "board_power_w": {"value": 250},
            "power_options": {"value": [{"v12x6": True, "min_cable_w": 300}]},
        }
        if use_thickness_fallback:
            gpu_rec["thickness_slots"] = {"value": clearance_slots}
        else:
            gpu_rec["clearance_slots"] = {"value": clearance_slots}
        reg = {
            "test-board": {
                "id": "test-board", "_kind": "motherboard", "_name": "Test Board",
                "socket": {"value": "AM5"}, "sockets_count": {"value": 1},
                "cpu_support": {"value": "Test CPU"}, "cpu_tdp_max": {"value": 200},
                "dimensions_mm": {"value": {"w": 305, "d": 244}},
                "power_connectors": {"value": {"atx_24pin": 1, "eps_8pin": 1, "eps_4pin": 0, "pcie_aux": 0}},
                "memory": {
                    "channels_per_socket": {"value": 2}, "type": {"value": "DDR5 UDIMM"},
                    "dimm_slots": {"value": 4}, "dimms_per_channel": {"value": 2},
                    "max_capacity": {"value": 192},
                    "speed_by_population": {"value": [{"dpc": 1, "dimms": 2, "ranks": "1R", "mt_s": 5600, "oc": False}]},
                },
                "pcie_slots": slots, "m2_slots": [],
            },
            "test-cpu": {
                "id": "test-cpu", "_kind": "cpu", "_name": "Test CPU", "model": "Test CPU",
                "socket": {"value": "AM5"}, "tdp": {"value": 100},
                "memory_channels": {"value": 2}, "pcie_lanes_cpu_usable": {"value": 24},
            },
            "test-mem": {
                "id": "test-mem", "_kind": "memory_module", "_name": "Test Mem",
                "module_type": {"value": "UDIMM"}, "ranks": {"value": 1},
                "rated_mts": {"value": 5600}, "payload_bits": {"value": 64}, "capacity_gb": {"value": 32},
            },
            "test-gpu": gpu_rec,
            "test-case": {
                "id": "test-case", "_kind": "chassis", "_name": "Test Case",
                "expansion_slots": {"value": case_slots},
                "max_board_mm": {"value": {"w": 305, "d": 244}},
                "max_psu_length_mm": {"value": 200}, "max_gpu_length_mm": {"value": 350},
                "max_cooler_height_mm": {"value": 180}, "top_radiator_mm": {"value": [360]},
            },
            "test-cooler": {
                "id": "test-cooler", "_kind": "cooler", "_name": "Test Cooler",
                "sockets": {"value": ["AM5"]}, "cooler_type": {"value": "air"}, "height_mm": {"value": 150},
            },
            "test-psu": {
                "id": "test-psu", "_kind": "psu", "_name": "Test PSU", "length_mm": {"value": 160},
                "continuous_w": {"value": [{"input_v_min": 100, "input_v_max": 240, "watts": 1200}]},
                "connectors": {"value": {
                    "atx24": 1, "eps8_cables": 2, "pcie8_cables": [2, 2],
                    "v12x6_cables": [{"kind": "native", "rated_w": 600}, {"kind": "native", "rated_w": 600}],
                }},
            },
        }
        spec = {
            "build_kind": "diy",
            "settings": {"class": "desktop", "input_voltage_v": 115},
            "parts": {
                "board": "test-board",
                "cpu": {"ref": "test-cpu", "count": 1, "support_match": "Test CPU"},
                "memory": {"module": "test-mem", "modules": 2,
                           "rate_rows": [{"ref": "test-board", "path": "memory.speed_by_population", "row": 0}]},
                "gpus": [{"ref": "test-gpu", "slot": f"SLOT_{pos}"} for pos in gpu_positions],
                "m2": [],
                "psu": {"ref": "test-psu", "count": 1},
                "case": "test-case",
                "cooler": "test-cooler",
            },
        }
        with patch.dict(builds.REG, reg, clear=True), patch.dict(builds.OFFERS, {}, clear=True):
            return builds.evaluate(spec)

    def test_fractional_slot_clearance_blocks_overlapping_gpu(self):
        for clearance in (2.2, 2.5, 2.7):
            with self.subTest(clearance=clearance):
                result = self._eval_gpu_spacing([1, 3], clearance)
                self.assertEqual(result["validity"]["status"], "invalid", result["validity"])
                gpu1 = result["derived"]["mechanical"]["gpus"][0]
                self.assertEqual(gpu1["span"], [1, 3])
                self.assertEqual(gpu1["conflicts"], ["SLOT_3"])
                self.assertIn(
                    f"GPU 1 in SLOT_1 needs {clearance} slots of clearance (positions 1-3) but SLOT_3 is occupied inside that span",
                    result["validity"]["reasons"],
                )

        # Fallback to thickness_slots when clearance_slots is absent.
        fallback = self._eval_gpu_spacing([1, 3], 2.5, use_thickness_fallback=True)
        self.assertEqual(fallback["validity"]["status"], "invalid", fallback["validity"])
        self.assertEqual(fallback["derived"]["mechanical"]["gpus"][0]["conflicts"], ["SLOT_3"])

        # Reversed GPU listing order still flags the lower-position card blocking slot 3.
        reversed_order = self._eval_gpu_spacing([3, 1], 2.5)
        self.assertEqual(reversed_order["validity"]["status"], "invalid", reversed_order["validity"])
        self.assertEqual(reversed_order["derived"]["mechanical"]["gpus"][1]["span"], [1, 3])
        self.assertEqual(reversed_order["derived"]["mechanical"]["gpus"][1]["conflicts"], ["SLOT_3"])

        # 3.5-slot card in slot 1 intrudes into slot 4, but leaves slot 5 clear.
        blocked_35 = self._eval_gpu_spacing([1, 4], 3.5)
        self.assertEqual(blocked_35["validity"]["status"], "invalid", blocked_35["validity"])
        self.assertEqual(blocked_35["derived"]["mechanical"]["gpus"][0]["span"], [1, 4])
        self.assertEqual(blocked_35["derived"]["mechanical"]["gpus"][0]["conflicts"], ["SLOT_4"])
        clear_35 = self._eval_gpu_spacing([1, 5], 3.5)
        self.assertEqual(clear_35["validity"]["status"], "valid", clear_35["validity"])
        self.assertEqual(clear_35["derived"]["mechanical"]["gpus"][0]["conflicts"], [])

    def test_exact_boundary_and_clear_slot_spacing_still_pass(self):
        for positions, clearance, expected_span in (
            ([1, 3], 2.0, [1, 2]),
            ([1, 3], 2, [1, 2]),
            ([1, 4], 2.5, [1, 3]),
            ([1, 4], 3.0, [1, 3]),
        ):
            with self.subTest(positions=positions, clearance=clearance):
                result = self._eval_gpu_spacing(positions, clearance)
                self.assertEqual(result["validity"]["status"], "valid", result["validity"])
                gpu1 = result["derived"]["mechanical"]["gpus"][0]
                self.assertEqual(gpu1["span"], expected_span)
                self.assertEqual(gpu1["conflicts"], [])

    def test_fractional_slot_clearance_checks_case_expansion_slots(self):
        too_tight = self._eval_gpu_spacing([6], 2.5, case_slots=7)
        self.assertEqual(too_tight["validity"]["status"], "invalid", too_tight["validity"])
        self.assertEqual(too_tight["derived"]["mechanical"]["gpus"][0]["span"], [6, 8])
        self.assertIn("GPU 1 in SLOT_6 spans to slot 8, case has 7", too_tight["validity"]["reasons"])

        fits_eight = self._eval_gpu_spacing([6], 2.5, case_slots=8)
        self.assertEqual(fits_eight["validity"]["status"], "valid", fits_eight["validity"])
        self.assertEqual(fits_eight["derived"]["mechanical"]["gpus"][0]["span"], [6, 8])

        fits_exact = self._eval_gpu_spacing([6], 2.0, case_slots=7)
        self.assertEqual(fits_exact["validity"]["status"], "valid", fits_exact["validity"])
        self.assertEqual(fits_exact["derived"]["mechanical"]["gpus"][0]["span"], [6, 7])
