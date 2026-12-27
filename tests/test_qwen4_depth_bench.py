import contextlib
import importlib.util
import io
import json
import os
import tempfile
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
        off, on = bench.variants("RL_QWEN4_EX_SPEC")
        self.assertEqual((off[0], off[2]), ("RL_QWEN4_EX_SPEC=0", {"RL_QWEN4_EX_SPEC": "0"}))
        self.assertEqual((on[0], on[2]), ("RL_QWEN4_EX_SPEC=1", {"RL_QWEN4_EX_SPEC": "1"}))
        for v in (off, on):
            self.assertEqual(v[1], self.launcher_args())

    def test_ab_takes_two_values(self):
        self.assertEqual([v[2] for v in bench.variants("RL_QWEN4_MTP_DRAFT_ROWS=1,3")],
                         [{"RL_QWEN4_MTP_DRAFT_ROWS": "1"}, {"RL_QWEN4_MTP_DRAFT_ROWS": "3"}])

    def test_without_ab_depth_1_and_2_are_compared(self):
        self.assertEqual(bench.variants(None), [("Depth 1", [], {}), ("Depth 2", ["--mtp-depth", "2"], {})])

    def launcher_args(self):
        with mock.patch.object(runner, "native_qwen4_server", return_value=Path("server")):
            cmd = runner.qwen4_native_server_cmd("model", "127.0.0.1", 8080, 32768)
        return cmd[cmd.index("--mtp") + 1:]

    def run_main(self, out, *options):
        """The bench's main() over one request, its servers replaced by a fake: (exit code, output, starts)."""
        starts = []

        def popen(cmd, stdout, stderr, text, env):
            starts.append((cmd, env))
            tps = 110 if env.get("RL_BENCH_TEST") == "5" else 100
            stderr.write(f"prefill 54 tok 1.0 ms, decode 400 tok 1.0 ms ({tps}.0 tok/s)\n"
                         "MTP depth 2: 140 passes (96 of three tokens)\n")
            return mock.Mock(stdout=io.StringIO("listening on http://127.0.0.1:1234 \n"))

        answer = json.dumps({"choices": [{"message": {"content": "text"}}]})
        argv = ["bench", "model", "--out", out, "--only", "prose", "--rounds", "2", *options]
        text = io.StringIO()
        with mock.patch.dict(os.environ, {"RL_BENCH_KEPT": "yes"}), mock.patch("sys.argv", argv), \
                mock.patch.object(bench.subprocess, "Popen", popen), \
                mock.patch.object(bench.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                mock.patch.object(bench.time, "sleep"), mock.patch.object(bench, "post", return_value=(200, answer)), \
                contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            try:
                code = bench.main()
            except SystemExit as e:
                code = e.code
        return code, text.getvalue(), starts

    def test_ab_reaches_the_two_servers_and_the_result(self):
        with tempfile.TemporaryDirectory() as out:
            code, text, starts = self.run_main(out, "--ab", "RL_BENCH_TEST=3,5")
            result = json.loads((Path(out) / "result.json").read_text())
        self.assertEqual(code, 0, text)
        # the discarded server, then 1 2, 2 1
        self.assertEqual([env.get("RL_BENCH_TEST") for _, env in starts], ["3", "3", "5", "5", "3"])
        for cmd, env in starts:
            self.assertEqual(cmd[cmd.index("--mtp") + 1:], self.launcher_args())
            self.assertEqual(env.get("RL_BENCH_KEPT"), "yes")   # the rest of the environment stays
        self.assertEqual(set(result), {"requests", "ab", "first", "second", "mismatches"})
        self.assertEqual((result["ab"], result["mismatches"]), ("RL_BENCH_TEST=3,5", 0))
        self.assertEqual([[rows[0]["tps"] for rows in result[k]] for k in ("first", "second")], [[100, 100], [110, 110]])
        self.assertIn("geometric mean of RL_BENCH_TEST=5 over RL_BENCH_TEST=3: +10.00 %", text)

    def test_ab_with_one_or_three_values_is_refused(self):
        for ab in ("RL_BENCH_TEST=1", "RL_BENCH_TEST=1,2,3"):
            with self.subTest(ab), tempfile.TemporaryDirectory() as out:
                code, text, starts = self.run_main(out, "--ab", ab)
                self.assertEqual((code, starts), (2, []))
                self.assertIn("--ab takes two values", text)


if __name__ == "__main__":
    unittest.main()
