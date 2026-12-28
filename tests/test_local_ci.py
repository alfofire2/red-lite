"""dev89: which steps scripts/dev/local_ci.sh runs, against fake ruff, make and python3."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dev" / "local_ci.sh"
FAKE = '#!/bin/sh\necho "${0##*/} $*" >>"$CALLS"\n[ "${0##*/} $*" != "$FAIL_CALL" ]\n'
ALL = ["ruff check redlite tests --select E9,F63,F7,F82", "python3 -m compileall -q redlite tests scripts",
       "make native", "make sanitize", "make test"]


class LocalCiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        tools = base / "tools"
        tools.mkdir()
        for name in ("ruff", "make", "python3"):
            (tools / name).write_text(FAKE)
            (tools / name).chmod(0o755)
        self.calls = base / "calls"
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CALLS": str(self.calls),
                    "TMPDIR": str(base), "FAIL_CALL": ""}

    def run_script(self, *args, **env):
        r = subprocess.run(["bash", str(SCRIPT), *args], env={**self.env, **env}, capture_output=True, text=True)
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        return r, calls

    def test_without_arguments_every_step_in_order(self):
        r, calls = self.run_script()
        self.assertEqual((r.returncode, calls), (0, ALL), r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "LOCAL CI: PASS")

    def test_named_steps_run_in_the_scripts_order(self):
        r, calls = self.run_script("test", "ruff")
        self.assertEqual((r.returncode, calls), (0, [ALL[0], ALL[4]]), r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "LOCAL CI: PASS (ruff test)")

    def test_an_unknown_step_runs_nothing(self):
        r, calls = self.run_script("ruff", "nativ")
        self.assertEqual((r.returncode, calls), (2, []), r.stdout + r.stderr)
        self.assertEqual(r.stderr, "local_ci.sh: unknown step 'nativ' (ruff, compileall, native, sanitize, test)\n")

    def test_a_failing_step_is_named(self):
        r, _ = self.run_script(FAIL_CALL="make native")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL  native", r.stdout)


if __name__ == "__main__":
    unittest.main()
