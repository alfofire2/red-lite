import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from redlite import runner

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("qwen4_mtp_depth_bench", ROOT / "scripts" / "dev" / "qwen4_mtp_depth_bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class DepthBenchTests(unittest.TestCase):
    def test_ab_switches_one_variable_at_the_launchers_setting(self):
        off, on = bench.variants("RL_QWEN4_VERIFY_CONC")
        self.assertEqual((off[0], off[2]), ("RL_QWEN4_VERIFY_CONC=0", {"RL_QWEN4_VERIFY_CONC": "0"}))
        self.assertEqual((on[0], on[2]), ("RL_QWEN4_VERIFY_CONC=1", {"RL_QWEN4_VERIFY_CONC": "1"}))
        with mock.patch.object(runner, "native_qwen4_server", return_value=Path("server")):
            cmd = runner.qwen4_native_server_cmd("model", "127.0.0.1", 8080, 32768)
        for v in (off, on):
            self.assertEqual(v[1], cmd[cmd.index("--mtp") + 1:])

    def test_ab_takes_two_values(self):
        self.assertEqual([v[2] for v in bench.variants("RL_QWEN4_VERIFY_GROUPS=1,3")],
                         [{"RL_QWEN4_VERIFY_GROUPS": "1"}, {"RL_QWEN4_VERIFY_GROUPS": "3"}])

    def test_without_ab_depth_1_and_2_are_compared(self):
        self.assertEqual(bench.variants(None), [("Depth 1", [], {}), ("Depth 2", ["--mtp-depth", "2"], {})])


if __name__ == "__main__":
    unittest.main()
