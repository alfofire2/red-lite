"""dev88: scripts/dev/xhard_report.py on made-up result files."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("xhard_report", ROOT / "scripts" / "dev" / "xhard_report.py")
xr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xr)


def record(task, passed, wall, write, read, inp, output, cost, partial, edits):
    return {"id": task, "pass": passed, "wall_s": wall, "planner_model": "claude-test-1", "planner_effort": "high",
            "claude_version": "1.0", "planner_input_tokens": inp, "planner_cache_write_tokens": write,
            "planner_cache_read_tokens": read, "planner_output_tokens": output, "planner_cost_usd": cost,
            "planner_usage_partial": partial, "planner_edits": edits}


RECORDS = [record("a", True, 10, 20000, 100000, 1500, 4000, 0.12, False, ["x.py"]),
           record("b", False, 20, 0, 0, 500, 1000, None, True, [])]


class XhardReportTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)

    def write(self, stem, records):
        path = self.tmp / f"{stem}.json"
        path.write_text(json.dumps(records))
        return path

    def report(self, *paths):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(xr.main([str(p) for p in paths]), 0)
        return out.getvalue(), err.getvalue()

    def test_full_scores_at_the_time_limit_have_a_column(self):
        task = lambda i, problems: {"id": i, "pass": not problems, "problems": problems, "wall_s": 1, "score": [3, 3]}
        output, _ = self.report(self.write("xhard_n_high_delegate_r1", [
            task("a", ["timed out"]), task("b", ["timed out", "x.py was modified"]), task("c", [])]))
        self.assertIn("| passed per run | full score, over time | hidden tests |", output)
        self.assertIn("| n | high | delegate | 1/3 | 1 | 100.0 % |", output)

    def test_the_failed_cases_of_two_runs_have_a_table(self):
        def task(names):
            return {"id": "a", "pass": False, "wall_s": 1, "score": [0, 50], "failed_count": len(names),
                    "failed_cases": [[n, "why"] for n in names]}

        first = self.write("xhard_n_high_delegate_r1", [task(["two", "one"])])
        output, _ = self.report(first)
        self.assertNotIn("| task | case |", output)
        output, _ = self.report(first, self.write("xhard_n_high_delegate_r2", [task(["one"])]))
        self.assertIn("| task | case | n high delegate |\n|---|---|---|\n| a | one | 2/2 |\n| a | two | 1/2 |", output)
        many = [f"c{i:02d}" for i in range(41)]
        output, _ = self.report(first, self.write("xhard_n_high_delegate_r2", [task(["one", "two", *many])]))
        self.assertIn("| a | c37 | 1/2 |\n... and 3 more", output)

    def test_planner_columns(self):
        output, _ = self.report(self.write("xhard_e4-abc_high_claude_r1", RECORDS))
        self.assertIn("| e4-abc | high | claude | claude-test-1, high, 1.0 | 1/2 | 2.0 | 20.0 | 100.0 | 5.0 | >= 0.12 "
                      "| 1 | 1 |", output)
        self.assertRegex(output, r"\| e4-abc \| high \| claude \| 1/2 \|[^\n]*\| - \| none \|")   # no gpu_j
        output, _ = self.report(self.write("xhard_old_high_delegate_r1",
                                           [{"id": "a", "pass": True, "wall_s": 1, "gpu_j": 2000.0}]))
        self.assertNotIn("input K", output)
        self.assertIn("| 2 | none |", output)

    def test_a_run_stopped_by_a_usage_limit_is_not_aggregated(self):
        first = self.write("xhard_e4-abc_high_claude_r1", RECORDS)
        second = self.write("xhard_e4-abc_high_claude_r2", RECORDS)
        Path(f"{second}.limit").write_text("b run 0: limit\n")
        output, error = self.report(first, second)
        self.assertNotIn("1/2, 1/2", output)
        self.assertIn("not aggregated (a usage limit stopped this run): xhard_e4-abc_high_claude_r2.json", error)

    def test_the_file_names_of_the_runner_and_of_every_driver_parse(self):
        for stem, key in (("xhard_ISTA-IQ3_S-native-ee851cb_high_delegate_r1",
                           ("ISTA-IQ3_S-native-ee851cb", "high", "delegate")),
                          ("xhard_e4-ee851cb_high_alone_r2", ("e4-ee851cb", "high", "alone")),
                          ("xhard_e4-ee851cb_high_claude_r3", ("e4-ee851cb", "high", "claude"))):
            got = xr.parse(self.write(stem, []))
            self.assertEqual((got[0], got[1]), (key, int(stem[-1])))


if __name__ == "__main__":
    unittest.main()
