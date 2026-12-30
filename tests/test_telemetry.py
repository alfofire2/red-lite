import importlib.util
import os
from pathlib import Path
import subprocess
import unittest
from unittest import mock

from redlite.telemetry import _parse_swapusage, _run

ITALIAN = "total = 2048,00M  used = 512,50M  free = 1535,50M  (encrypted)"   # LC_ALL=it_IT.UTF-8 sysctl -n vm.swapusage


class TelemetryTests(unittest.TestCase):
    def test_parse_standard_macos_swapusage(self):
        used, total = _parse_swapusage("total = 2048.00M  used = 512.00M  free = 1536.00M  (encrypted)")
        self.assertAlmostEqual(used, 0.5)
        self.assertAlmostEqual(total, 2.0)

    def test_parse_prefixed_and_mixed_units(self):
        used, total = _parse_swapusage("vm.swapusage: total = 2.00G used = 128.00M free = 1.88G")
        self.assertAlmostEqual(used, 0.125)
        self.assertAlmostEqual(total, 2.0)

    def test_parse_gib_suffix(self):
        used, total = _parse_swapusage("total = 4.00GiB used = 1.25GiB free = 2.75GiB")
        self.assertAlmostEqual(used, 1.25)
        self.assertAlmostEqual(total, 4.0)

    def test_parse_decimal_comma(self):
        used, total = _parse_swapusage("total = 2048,00M  used = 512,00M  free = 1536,00M")
        self.assertAlmostEqual(used, 0.5)
        self.assertAlmostEqual(total, 2.0)

    def test_run_asks_for_the_c_locale(self):
        with mock.patch.dict(os.environ, {"LC_ALL": "it_IT.UTF-8", "REDLITE_TEST_KEPT": "1"}), \
                mock.patch("redlite.telemetry.subprocess.check_output", return_value="x\n") as call:
            self.assertEqual(_run(["sysctl"]), "x")
        env = call.call_args.kwargs.get("env") or {}
        self.assertEqual(env.get("LC_ALL"), "C")
        self.assertEqual(env.get("REDLITE_TEST_KEPT"), "1")   # the rest of the environment stays

    def test_none(self):
        self.assertEqual(_parse_swapusage(None), (None, None))


class ContextMemoryToolTests(unittest.TestCase):
    """swap_mib of scripts/dev/qwen4_ctx_mem.py, which has its own reader."""

    def swap_mib(self, stdout):
        path = Path(__file__).resolve().parents[1] / "scripts" / "dev" / "qwen4_ctx_mem.py"
        spec = importlib.util.spec_from_file_location("qwen4_ctx_mem", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with mock.patch.object(tool.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout)) as call:
            return tool.swap_mib(), call.call_args.kwargs.get("env") or {}

    def test_decimal_comma(self):
        self.assertEqual(self.swap_mib(ITALIAN)[0], 512.5)

    def test_c_locale(self):
        used, env = self.swap_mib(ITALIAN.replace(",", "."))
        self.assertEqual(used, 512.5)
        self.assertEqual(env.get("LC_ALL"), "C")
        self.assertIn("PATH", env)


if __name__ == "__main__":
    unittest.main()
