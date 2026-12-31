"""dev89: scripts/dev/run_tests.py on small test files of its own, in a temporary folder with a space in its name."""
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dev" / "run_tests.py"
LONG = 120      # seconds; no wait here needs more than a few on a development Mac
HEAD = "import os, signal, subprocess, sys, time, unittest\nfrom pathlib import Path\nHERE = Path(__file__).parent\n"
WAIT = """
def wait(name):
    end = time.monotonic() + 60
    while not (HERE / name).exists():
        assert time.monotonic() < end, name + " never came"
        time.sleep(0.01)
"""
CASE = "class T(unittest.TestCase):\n    def test_it(self):\n"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie is dead: on a Linux runner an orphan may wait a moment for init
    return not subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.startswith("Z")


class RunTestsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="run tests ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, body, head=""):
        (self.dir / name).write_text(HEAD + textwrap.dedent(head) + textwrap.dedent(body))

    def case(self, name, body, head=""):
        """A file with one test whose body is `body`."""
        self.write(name, CASE + textwrap.indent(textwrap.dedent(body), " " * 8), head)

    def command(self, *args):
        return [sys.executable, str(SCRIPT), "--dir", str(self.dir), *args]

    def run_tests(self, *args):
        r = subprocess.run(self.command(*args), capture_output=True, timeout=LONG)
        return r.returncode, r.stdout, r.stdout.splitlines()[-1] if r.stdout else r.stderr

    def three_files(self):
        self.write("test_ok.py", """
            class T(unittest.TestCase):
                def test_one(self):
                    pass
                @unittest.skip("why")
                def test_two(self):
                    pass
            """)
        self.case("test_bad.py", "self.assertEqual(1, 2, 'bad news')\n")
        self.write("test_none.py", "")

    def test_one_good_file(self):
        self.three_files()
        rc, out, last = self.run_tests("test_ok.py")
        self.assertEqual((rc, last), (0, b"run_tests: 1 files, 2 tests, 1 skipped, OK"), out)
        self.assertRegex(out, rb"(?m)^== test_ok\.py \(\d+ s\)$")
        self.assertIn(b"skipped 'why'", out)

    def test_a_failing_file_and_one_without_a_test(self):
        self.three_files()
        rc, out, last = self.run_tests()
        self.assertEqual((rc, last), (1, b"run_tests: 3 files, 3 tests, 1 skipped, FAILED: test_bad.py test_none.py"), out)
        block = out[out.index(b"== test_bad.py"):]
        for part in (b"Traceback (most recent call last):", b"self.assertEqual(1, 2, 'bad news')",
                     b"AssertionError: 1 != 2 : bad news", b"Ran 1 test in", b"FAILED (failures=1)"):
            self.assertIn(part, block)

    def test_what_failed_is_said_again_at_the_end(self):
        # the hosted CI shows only the end of the log, and the serial files run last
        self.three_files()
        self.case("test_gpu_job.py", "print('noise\\n' * 300, file=sys.stderr)\n")
        rc, out, _ = self.run_tests()
        self.assertEqual(rc, 1, out)
        end = out[out.rindex(b"noise"):]
        for part in (b"run_tests: test_bad.py failed:", b"FAIL: test_it (test_bad.T", b"AssertionError: 1 != 2 : bad news",
                     b"run_tests: test_none.py failed:"):
            self.assertIn(part, end)
        self.assertNotIn(b"test_ok.py", end)

    def test_no_file_matches(self):
        self.three_files()
        rc, out, last = self.run_tests("test_zzz*.py")
        self.assertEqual(rc, 2, out)
        self.assertIn(b"no file matches", last)

    def test_two_files_side_by_side_are_not_mixed(self):
        # each file waits for the other in the middle of its output: they can only both end if they run at once
        for me, other in (("a", "b"), ("b", "a")):
            self.case(f"test_{me}.py", f"""
                print("{me} first", file=sys.stderr, flush=True)
                (HERE / "{me}").touch()
                wait("{other}")
                print("{me} last", file=sys.stderr, flush=True)
                """, WAIT)
        rc, out, _ = self.run_tests("-j", "4")
        self.assertEqual(rc, 0, out)
        blocks = out.split(b"\n== ")
        self.assertEqual(len(blocks), 2, out)
        for block in blocks:
            me = block.split(b"test_")[1][:1]
            other = b"b" if me == b"a" else b"a"
            self.assertIn(me + b" first\n" + me + b" last\n", block)
            self.assertNotIn(other + b" first", block)

    def test_the_serial_file_runs_alone_after_the_others(self):
        self.case("test_z.py", "time.sleep(0.5)\n(HERE / 'z done').touch()\n")
        self.case("test_gpu_job.py", "assert (HERE / 'z done').exists()\n")
        rc, out, _ = self.run_tests("-j", "4")
        self.assertEqual(rc, 0, out)
        self.assertLess(out.index(b"== test_z.py"), out.index(b"== test_gpu_job.py"))

    def test_bytes_that_are_not_utf8_come_out_as_they_are(self):
        self.case("test_bytes.py", "os.write(2, b'\\xff\\xfe no newline')\nos._exit(0)\n")
        rc, out, last = self.run_tests()
        self.assertEqual((rc, last), (1, b"run_tests: 1 files, 0 tests, 0 skipped, FAILED: test_bytes.py"), out)
        self.assertIn(b"\xff\xfe no newline\n", out)

    def test_exit_0_without_a_test_is_a_failure(self):
        # Python 3.10 and 3.11 exit 0 when a file has no test; so does a test that ends its process
        self.write("test_gone.py", "os._exit(0)\n")
        rc, out, last = self.run_tests()
        self.assertEqual((rc, last), (1, b"run_tests: 1 files, 0 tests, 0 skipped, FAILED: test_gone.py"), out)

    def test_a_killed_file_is_a_failure_and_its_own_children_end(self):
        self.case("test_killed.py", """
            child = subprocess.Popen(["sleep", "600"])
            (HERE / "pid").write_text(str(child.pid))
            os.kill(os.getpid(), signal.SIGKILL)
            """)
        rc, out, last = self.run_tests()
        self.assertEqual(last, b"run_tests: 1 files, 0 tests, 0 skipped, FAILED: test_killed.py", out)
        self.assertEqual(rc, 1)
        self.assertIn(b"run_tests: test_killed.py: exit -9", out)
        self.wait_gone(int((self.dir / "pid").read_text()))

    def wait_gone(self, *pids):
        end = time.monotonic() + 30
        while any(map(alive, pids)):
            self.assertLess(time.monotonic(), end, f"still running: {[p for p in pids if alive(p)]}")
            time.sleep(0.02)

    def test_int_and_term_end_every_child(self):
        # one child in the file's process group, one in a session of its own, and a file that ignores SIGINT
        for sig, code, ignore in ((signal.SIGINT, 130, ""), (signal.SIGTERM, 143, ""),
                                  (signal.SIGINT, 130, "signal.signal(signal.SIGINT, signal.SIG_IGN)")):
            with self.subTest(sig=sig, ignore=bool(ignore)):
                for f in self.dir.glob("p*"):
                    f.unlink()
                self.case("test_hang.py", f"""
                    {ignore}
                    one = subprocess.Popen(["sleep", "600"])
                    two = subprocess.Popen(["sleep", "600"], start_new_session=True)
                    print("about to hang", file=sys.stderr, flush=True)
                    (HERE / "part").write_text(f"{{os.getpid()}} {{one.pid}} {{two.pid}}")
                    (HERE / "part").rename(HERE / "pids")
                    time.sleep(600)
                    """)
                self.case("test_later.py", "(HERE / 'p ran').touch()\n")
                p = subprocess.Popen(self.command("-j", "1", "test_[hl]*.py"), stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, start_new_session=True)
                self.addCleanup(p.kill)
                end = time.monotonic() + 60
                while not (self.dir / "pids").exists():
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.02)
                pids = [int(x) for x in (self.dir / "pids").read_text().split()]
                p.send_signal(sig)
                out, err = p.communicate(timeout=LONG)
                self.assertEqual(p.returncode, code, out + err)
                self.wait_gone(*pids)
                self.assertIn(b"about to hang", out)   # what it had written says where it was
                self.assertFalse((self.dir / "p ran").exists())


if __name__ == "__main__":
    unittest.main()
