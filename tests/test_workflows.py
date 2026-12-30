"""dev88: the properties of the workflow files that other tools and the release rules rely on (read as text)."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


class CiWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = (WORKFLOWS / "ci.yml").read_text()

    def test_pushes_only_on_main_and_main_runs_are_not_cancelled(self):
        self.assertIn("  push:\n    branches: [main]\n  pull_request:\n", self.text)
        self.assertIn("github.ref == 'refs/heads/main' && github.sha || github.ref", self.text)
        self.assertIn("cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}", self.text)

    def test_both_jobs_install_the_test_packages(self):
        self.assertEqual(self.text.count("ruff markdown-it-py==3.0.0 jinja2"), 2)
        self.assertIn("skipped '(jinja2|markdown-it-py) not installed'", self.text)
        # the guard greps for these reasons: a reworded one would stop it without a word
        for name, reason in (("test_native_server_tools.py", "jinja2"), ("test_native_server_qwen4.py", "jinja2"),
                             ("test_site.py", "markdown-it-py")):
            self.assertIn(f'"{reason} not installed"', (ROOT / "tests" / name).read_text(), name)

    def test_the_release_script_finds_the_jobs(self):
        self.assertIn("    name: Linux / ", self.text)
        self.assertIn("    name: macOS / ", self.text)

    def test_a_release_wants_every_macos_job(self):
        release = (ROOT / "scripts" / "release.sh").read_text()
        jobs = release.split('\nMACOS_JOBS="')[1].split('"')[0].split()
        self.assertIn(f"        step: [{', '.join(jobs)}]\n", self.text)
        self.assertIn("    name: macOS / ${{ matrix.step }}\n", self.text)
        self.assertIn("      fail-fast: false\n", self.text)

    def test_each_macos_job_runs_its_step(self):
        self.assertIn("bash scripts/dev/local_ci.sh ${{ matrix.step == 'test' && 'ruff compileall test' || matrix.step }} ||",
                      self.text)
        self.assertIn("built tools\n        if: matrix.step == 'native'\n", self.text)

    def test_the_option_tests_may_not_skip(self):
        # the guard greps for this reason: a reworded one would stop it without a word
        self.assertIn(" is not built", (ROOT / "tests" / "test_native_cli_options.py").read_text())
        self.assertIn("grep -n 'is not built' options.log", self.text)

    def test_runner_input_and_packaging(self):
        self.assertIn("runs-on: ${{ inputs.macos_runner || 'macos-latest' }}", self.text)
        self.assertIn("if: matrix.step == 'test' && (github.ref == 'refs/heads/main' || github.event_name == 'workflow_dispatch')",
                      self.text)
        self.assertIn("scripts/package_release.sh", self.text)

    def test_the_silences_step_reads_every_long_log(self):
        script = (ROOT / "scripts" / "dev" / "local_ci.sh").read_text()
        steps = [line.split()[1] for line in script.splitlines() if line.startswith("step ")]
        words = self.text.split("for step in ")[1].split(";")[0].split()
        self.assertEqual(words, [s for s in steps if s not in ("ruff", "compileall")])

    def test_the_log_step_prints_the_time_of_each_test_file(self):
        # run_tests.py prints a file's output at once, so the stamps say no longer which test is slow
        block = self.text.split("- name: Silences in the logs")[1].split("run: |\n")[1].split("\n      # ")[0]
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "redlite-local-ci"
            logs.mkdir()
            for step in ("native", "sanitize", "test"):
                (logs / f"{step}.log").write_text(f"10:00:00 start\n10:00:40 next\n"
                                                  f"10:00:40 == test_{step}.py (40 s)\n10:00:40 test_a (m.T.test_a) ... ok\n")
            out = subprocess.run(["bash", "-e", "-c", textwrap.dedent(block)], env={**os.environ, "TMPDIR": tmp},
                                 capture_output=True, text=True, check=True).stdout
        for step in ("sanitize", "test"):
            self.assertIn(f"10:00:40 == test_{step}.py (40 s)\n", out)
        self.assertNotIn("test_native.py", out)
        self.assertIn("== native: seconds of silence before a line\n   40  10:00:40 next\n", out)

    def test_make_test_and_make_sanitize_use_the_runner(self):
        self.assertIn("\ntest:\n\tPYTHONPATH=. python3 scripts/dev/run_tests.py\n", (ROOT / "Makefile").read_text())
        self.assertIn("python3 scripts/dev/run_tests.py 'test_native_server*.py')",
                      (ROOT / "scripts" / "sanitize_offline.sh").read_text())


class BottleWorkflowTests(unittest.TestCase):
    def test_only_a_dispatch_starts_it_and_the_default_is_a_dry_run(self):
        text = (WORKFLOWS / "bottle.yml").read_text()
        head = text.split("\njobs:")[0]
        self.assertIn("on:\n  workflow_dispatch:\n", head)
        for trigger in ("push:", "pull_request:", "schedule:", "release:"):
            self.assertNotIn(trigger, head)
        self.assertRegex(head, r"dry_run:(\n        .*)*?\n        default: true\n")
        self.assertIn("if: ${{ inputs.dry_run == false }}", text)
        self.assertNotIn("github.event.inputs", text)
        self.assertIn("--latest=false", text)
        self.assertEqual(text.count("contents: write"), 1)
        # a release cannot be taken back: only after every pour, only from main, and the pour must have poured
        self.assertIn("needs: [build, pour]", text)
        self.assertIn('[[ "$GITHUB_REF" == refs/heads/main ]] ||', text)
        self.assertIn('grep -q "Pouring redlite" install.log', text)


if __name__ == "__main__":
    unittest.main()
