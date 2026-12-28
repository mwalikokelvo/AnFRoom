import unittest

from kevoroom.model_claim_check import (
    CATALOG, LAPTOP_8GB, claim_audit, fit_verdict, receipt, weights_gb,
)

CASCADE = CATALOG["cascade-3-30b-a3b"]
NOCA = CATALOG["noca"]
QWEN = CATALOG["qwen3.5-4b"]
SERVER = {"name": "80 GB server GPU", "ram_gb": 128, "vram_gb": 80}


class WeightsTest(unittest.TestCase):
    def test_bf16_arithmetic(self):
        self.assertEqual(weights_gb(31.58, "bf16"), 63.2)

    def test_q4_arithmetic(self):
        self.assertEqual(weights_gb(4, "q4"), 2.0)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            weights_gb(0)
        with self.assertRaises(ValueError):
            weights_gb(4, "q9")


class FitTest(unittest.TestCase):
    def test_cascade_does_not_fit_laptop(self):
        fit = fit_verdict(CASCADE, LAPTOP_8GB)
        self.assertEqual(fit["verdict"], "no-fit")
        self.assertTrue(any("active" in r for r in fit["reasons"]))

    def test_cascade_fits_server(self):
        self.assertEqual(fit_verdict(CASCADE, SERVER)["verdict"], "fits")

    def test_gate_model_fits_laptop(self):
        self.assertEqual(fit_verdict(QWEN, LAPTOP_8GB)["verdict"], "fits")

    def test_tight_when_no_overhead_room(self):
        model = {"name": "x", "total_params_b": 6, "quant": "q8"}
        machine = {"name": "m", "ram_gb": 8.3, "reserve_gb": 2}
        self.assertEqual(fit_verdict(model, machine)["verdict"], "tight")

    def test_harness_is_not_a_model(self):
        self.assertEqual(fit_verdict(NOCA, LAPTOP_8GB)["verdict"],
                         "not-a-model")


class ClaimTest(unittest.TestCase):
    def audit(self, model, kind, evidence=None):
        rows = claim_audit(model, [{"kind": kind, "text": "t",
                                    "evidence": evidence}], LAPTOP_8GB)
        return rows[0]["verdict"]

    def test_laptop_claim_false_for_cascade(self):
        self.assertEqual(self.audit(CASCADE, "runs-on-laptop"), "false")

    def test_beats_without_shared_benchmark_unverified(self):
        self.assertEqual(self.audit(CASCADE, "beats"), "unverified")

    def test_beats_with_shared_benchmark_supported(self):
        ev = {"shared_benchmark": "SWE-bench Verified", "score": 75.7,
              "rival_score": 70.0, "vendor_reported": True}
        self.assertEqual(self.audit(CASCADE, "beats", ev), "supported")

    def test_openmdw_is_overstated_as_open_source(self):
        self.assertEqual(self.audit(CASCADE, "open-source"), "overstated")

    def test_apache_is_open_source(self):
        self.assertEqual(self.audit(NOCA, "open-source"), "supported")

    def test_harness_is_not_a_local_model(self):
        self.assertEqual(self.audit(NOCA, "local-model"), "false")

    def test_vendor_benchmark_labelled(self):
        self.assertEqual(
            self.audit(CASCADE, "benchmark", {"vendor_reported": True}),
            "overstated")

    def test_unknown_licence_never_passes(self):
        self.assertEqual(self.audit(QWEN, "open-source"), "unverified")


class ReceiptTest(unittest.TestCase):
    def test_receipt_names_verdicts_and_unverified(self):
        text = receipt(CASCADE, [
            {"kind": "runs-on-laptop", "text": "runs on a laptop"},
            {"kind": "beats", "text": "beats Opus 5"},
        ])
        self.assertIn("no-fit", text)
        self.assertIn("[false] runs on a laptop", text)
        self.assertIn("[unverified] beats Opus 5", text)
        self.assertIn("UNVERIFIED", text)


if __name__ == "__main__":
    unittest.main()


class ReviewFixTest(unittest.TestCase):
    def test_beats_false_when_score_loses(self):
        ev = {"shared_benchmark": "SWE", "score": 70.0, "rival_score": 75.7}
        rows = claim_audit(CASCADE, [{"kind": "beats", "text": "t",
                                      "evidence": ev}], LAPTOP_8GB)
        self.assertEqual(rows[0]["verdict"], "false")

    def test_small_vram_big_ram_is_tight_offload(self):
        model = {"name": "x", "total_params_b": 8, "quant": "q4"}
        machine = {"name": "m", "ram_gb": 32, "vram_gb": 2}
        fit = fit_verdict(model, machine)
        self.assertEqual(fit["verdict"], "tight")
        self.assertTrue(any("offload" in r for r in fit["reasons"]))
