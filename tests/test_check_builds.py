"""Invariants for the proposed reference build checker."""
import copy
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import check_builds as builds  # noqa: E402


class BuildSlotTest(unittest.TestCase):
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
