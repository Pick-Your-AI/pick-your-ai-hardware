"""Synthetic instance-hour observations for the pricing CLI. No vendor data."""
import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import pricing


class InstanceConversion(unittest.TestCase):
    def run_command(self, cmd, amount, count, profile_count):
        item = {"catalog_item_id": "synthetic.compute", "catalog_item_version": "2026-01-01"}
        target = {**item, "kind": "compute_profile", "accelerator_count": profile_count}
        time = "2026-01-01T00:00:00Z"
        obs = {**item, "id": "synthetic.hour", "kind": "instance_hour", "unit": "instance_hour",
               "gpus_per_instance": count, "price": {"amount": amount, "currency": "USD"},
               "observed_at": time, "source_uri": "https://example.invalid/offer", "locator": "row 1",
               "seller": {"name": "Synthetic", "domain": "example.invalid"}, "region": "test",
               "availability": "on_demand_published", "conditions": []}
        ledger = {"schema_version": "proposed-0.1", "contract_status": "proposed",
                  "captured_at": time, "observations": [obs]}
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            coverage, source, output = (root / name for name in ("targets.json", "ledger.json", "out.json"))
            coverage.write_text(json.dumps({"targets": [target]}), encoding="utf-8")
            source.write_text(json.dumps(ledger), encoding="utf-8")
            load = pricing.load_all
            args = [cmd, "--out", str(output)] if cmd == "export" else [cmd]
            errors = io.StringIO()
            with patch.object(pricing, "load_all", lambda: load([source], coverage)), \
                    redirect_stdout(io.StringIO()), redirect_stderr(errors):
                code = pricing.main(args)
            book = json.loads(output.read_text(encoding="utf-8")) if output.exists() else None
            return code, errors.getvalue(), book

    def test_inexact_rates_are_validation_errors_before_export(self):
        for amount, count in (("1", 3), ("2.000000000001", 8)):
            for cmd in ("validate", "coverage", "export"):
                with self.subTest(amount=amount, cmd=cmd):
                    code, error, book = self.run_command(cmd, amount, count, count)
                    self.assertEqual(code, 1)
                    self.assertIn("synthetic.hour", error)
                    self.assertIn("12 decimal places", error)
                    self.assertIsNone(book)

    def test_exact_twelve_place_rate_exports_without_rounding(self):
        code, error, book = self.run_command("export", "2.000000000008", 8, 8)
        self.assertEqual(code, 0, error)
        self.assertEqual(book["rates"][0]["unit_price"], {"amount": "0.250000000001", "currency": "USD"})

    def test_boolean_is_not_a_single_gpu(self):
        code, error, book = self.run_command("export", "2", True, 1)
        self.assertEqual(code, 1)
        self.assertIn("gpus_per_instance", error)
        self.assertIsNone(book)
