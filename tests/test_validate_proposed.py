"""Tests for scripts/validate_proposed.py. Standard library only:

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import validate_proposed as v  # noqa: E402


class Sandbox:
    """Copy catalog/proposed into a temp root and point the validator at it."""

    def __enter__(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        shutil.copytree(REPO / "catalog" / "proposed", self.tmp / "catalog" / "proposed")
        self.saved = (v.ROOT, v.PROPOSED)
        v.ROOT, v.PROPOSED = self.tmp, self.tmp / "catalog" / "proposed"
        return self

    def __exit__(self, *exc):
        v.ROOT, v.PROPOSED = self.saved
        shutil.rmtree(self.tmp)

    def first(self, kind, pred=lambda doc: True):
        for p in sorted((v.PROPOSED / kind).glob("*.json")):
            doc = json.loads(p.read_text(encoding="utf-8"))
            if pred(doc):
                return p, doc
        raise AssertionError(f"no {kind} record matches")

    def save(self, path, doc):
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    def run(self):
        v.errors.clear()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = v.main()
        return code, out.getvalue() + err.getvalue()


def numeric_fact(unit):
    """Predicate and key for a record with a top-level numeric fact in this unit."""
    def key(doc):
        for k, f in doc["spec"].items():
            if (isinstance(f, dict) and f.get("unit") == unit and isinstance(f.get("value"), (int, float))
                    and not isinstance(f["value"], bool)):
                return k
        return None
    return key


def has_offer_price(doc):
    p = doc["spec"].get("price")
    return isinstance(p, dict) and isinstance(p.get("value"), dict)


class ValidateProposed(unittest.TestCase):
    def test_boolean_facts_are_not_quantities(self):
        path = v.PROPOSED / "gpu" / "synthetic.json"
        quantities = ("W", "GB", "mm", "in", "TFLOPS", "TOPS", "Gbps", "lanes", "cores", "count", "slots", "threads", "w", " W")
        for unit in (*quantities, "bool", None):
            for value in (True, False):
                with self.subTest(unit=unit, value=value):
                    fact = {"value": value, "basis": "published", "source_uri": "https://example.invalid/spec",
                            "checked_at": "2024-02-29"}
                    if unit is not None:
                        fact["unit"] = unit
                    with patch.object(v, "errors", []):
                        v.check_facts(path, fact, "spec.synthetic", set(), "2024-02-29")
                        if unit in ("bool", None):
                            self.assertEqual(v.errors, [])  # flags have unit "bool" or none
                        else:
                            self.assertTrue(any("spec.synthetic" in e and unit in e for e in v.errors), v.errors)

    def test_repository_records_pass(self):
        with Sandbox() as sb:
            code, out = sb.run()
        self.assertEqual(code, 0, out)

    def test_json_outside_a_kind_directory_fails(self):
        # check_builds.py loads every catalog/proposed/*/*.json, so a misnamed directory must not
        # slip past this validator.
        with Sandbox() as sb:
            path, doc = sb.first("cpu")
            stray = v.PROPOSED / "cpus" / path.name
            stray.parent.mkdir()
            sb.save(stray, doc)
            nested = v.PROPOSED / "cpu" / "extra" / path.name
            nested.parent.mkdir()
            sb.save(nested, doc)
            code, out = sb.run()
        self.assertEqual(code, 1)
        self.assertIn(f"catalog/proposed/cpus/{path.name}: JSON outside a kind directory", out)
        self.assertIn(f"catalog/proposed/cpu/extra/{path.name}: JSON outside a kind directory", out)

    def test_offer_amount_must_be_positive(self):
        for amount in (-5, 0, True):
            with self.subTest(amount=amount), Sandbox() as sb:
                path, doc = sb.first("offer", has_offer_price)
                doc["spec"]["price"]["value"]["amount"] = amount
                sb.save(path, doc)
                code, out = sb.run()
                self.assertEqual(code, 1)
                self.assertIn(f"{path.name}: spec.price: amount", out)

    def test_offer_currency_must_be_usd(self):
        # check_builds.py sums price amounts and labels the total USD.
        with Sandbox() as sb:
            path, doc = sb.first("offer", has_offer_price)
            doc["spec"]["price"]["value"]["currency"] = "EUR"
            sb.save(path, doc)
            code, out = sb.run()
        self.assertEqual(code, 1)
        self.assertIn(f"{path.name}: spec.price: currency 'EUR'", out)

    def test_physical_quantities_must_be_positive(self):
        for unit in ("W", "mm", "GB"):
            key_of = numeric_fact(unit)
            for value in (-1, 0):
                with self.subTest(unit=unit, value=value), Sandbox() as sb:
                    path, doc = sb.first("gpu", lambda d: key_of(d) is not None)
                    key = key_of(doc)
                    doc["spec"][key]["value"] = value
                    sb.save(path, doc)
                    code, out = sb.run()
                    self.assertEqual(code, 1)
                    self.assertIn(f"{path.name}: spec.{key}: value {value}", out)

    def test_counts_may_be_zero_but_not_negative(self):
        key_of = numeric_fact("cores")
        with Sandbox() as sb:
            path, doc = sb.first("cpu", lambda d: key_of(d) is not None)
            key = key_of(doc)
            doc["spec"][key]["value"] = 0
            sb.save(path, doc)
            code, out = sb.run()
            self.assertEqual(code, 0, out)
            doc["spec"][key]["value"] = -1
            sb.save(path, doc)
            code, out = sb.run()
        self.assertEqual(code, 1)
        self.assertIn(f"{path.name}: spec.{key}: value -1", out)

    def test_malformed_unit_and_currency_types_report_errors_without_crashing(self):
        with Sandbox() as sb:
            gpu_path, gpu_doc = sb.first("gpu", lambda d: numeric_fact("W")(d) is not None)
            gpu_key = numeric_fact("W")(gpu_doc)
            for bad_unit in (["W"], {"unit": "W"}):
                with self.subTest(bad_unit=bad_unit):
                    gpu_doc["spec"][gpu_key]["value"] = 0
                    gpu_doc["spec"][gpu_key]["unit"] = bad_unit
                    sb.save(gpu_path, gpu_doc)
                    code, out = sb.run()
                    self.assertEqual(code, 1)
                    self.assertIn(f"{gpu_path.name}: spec.{gpu_key}: unit must be nonempty text when present", out)

            offer_path, offer_doc = sb.first("offer", has_offer_price)
            for bad_currency in (["USD"], {"code": "USD"}):
                with self.subTest(bad_currency=bad_currency):
                    offer_doc["spec"]["price"]["value"]["currency"] = bad_currency
                    sb.save(offer_path, offer_doc)
                    code, out = sb.run()
                    self.assertEqual(code, 1)
                    self.assertIn(f"{offer_path.name}: spec.price: currency", out)

    def test_overflowed_numeric_facts_and_prices_are_rejected(self):
        with Sandbox() as sb:
            cpu_path, cpu_doc = sb.first("cpu", lambda d: numeric_fact("cores")(d) is not None)
            cpu_key = numeric_fact("cores")(cpu_doc)
            raw_cpu = json.dumps(cpu_doc, indent=2).replace(
                f'"value": {cpu_doc["spec"][cpu_key]["value"]}',
                '"value": 1e309',
                1,
            )
            cpu_path.write_text(raw_cpu + "\n", encoding="utf-8")
            code, out = sb.run()
            self.assertEqual(code, 1)
            self.assertIn(f"{cpu_path.name}: spec.{cpu_key}: value inf must be a finite number", out)

        with Sandbox() as sb:
            offer_path, offer_doc = sb.first("offer", has_offer_price)
            raw_offer = json.dumps(offer_doc, indent=2).replace(
                f'"amount": {offer_doc["spec"]["price"]["value"]["amount"]}',
                '"amount": 1e309',
                1,
            )
            offer_path.write_text(raw_offer + "\n", encoding="utf-8")
            code, out = sb.run()
            self.assertEqual(code, 1)
            self.assertIn(f"{offer_path.name}: spec.price: amount inf must be a finite number above 0", out)

    def test_unknown_boolean_zero_count_and_positive_finite_price_pass(self):
        with Sandbox() as sb:
            cpu_path, cpu_doc = sb.first("cpu", lambda d: numeric_fact("cores")(d) is not None)
            cpu_key = numeric_fact("cores")(cpu_doc)
            cpu_doc["spec"][cpu_key]["value"] = 0
            cpu_doc["spec"]["synthetic_unknown"] = {
                "value": None, "source_uri": None, "checked_at": "2026-12-03", "basis": "unknown"
            }
            cpu_doc["spec"]["synthetic_bool"] = {
                "value": True, "source_uri": "https://example.invalid/cpu",
                "checked_at": "2026-12-03", "basis": "published"
            }
            cpu_doc["provenance"].append({
                "source_uri": "https://example.invalid/cpu",
                "checked_at": "2026-12-03",
                "verification_status": "verified",
                "notes": "Synthetic test fixture",
            })
            sb.save(cpu_path, cpu_doc)

            offer_path, offer_doc = sb.first("offer", has_offer_price)
            offer_doc["spec"]["price"]["value"]["amount"] = 199.99
            offer_doc["spec"]["price"]["value"]["currency"] = "USD"
            sb.save(offer_path, offer_doc)

            code, out = sb.run()
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
