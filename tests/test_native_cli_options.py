"""dev88: the options of the native servers and tools, and how the launcher passes them. No model is read. The echo
server is compiled as in tests/test_native_server.py; the tests of redlite-server and redlite-generate run the
binaries in .deps/redmetal and are skipped when they are not built."""
from __future__ import annotations

import contextlib
import io
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

from redlite import cli, runner
from test_native_defaults import IQ2, _hw
from test_native_server import ROOT, _compiler, fake_binary

BUILT = ROOT / ".deps" / "redmetal"


def launch(*argv: str) -> tuple[int, str, str]:
    """cli.main on a dummy model, on a 48 GiB Mac: exit code, stdout, stderr."""
    out, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as d, \
            mock.patch.object(cli, "detect", return_value=_hw(48)), \
            mock.patch("redlite.planner.native_residency", return_value=IQ2), \
            mock.patch.object(cli, "gpu_wired_limit_mib", return_value=0), \
            mock.patch.object(runner, "_first_existing", side_effect=lambda paths: paths[0]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        model = Path(d) / "m.gguf"
        model.write_bytes(b"GGUF")
        try:
            code = cli.main([str(model) if a == "MODEL" else a for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EmptyHostTests(unittest.TestCase):
    def test_the_qwen4_server_is_refused_without_a_key(self):
        for extra in (["--host", ""], ["--engine-args", "--host", ""]):
            with self.subTest(extra=extra):
                code, _, err = launch("serve", "--qwen4", "MODEL", "--native", "--dry-run", *extra)
                self.assertEqual(code, 2)
                self.assertIn("on every interface (--host is empty) would answer anyone who reaches it", err)

    def test_the_qwen3_server_gets_the_warning(self):
        code, _, err = launch("serve", "--native", "MODEL", "--dry-run", "--cache-mib", "4096", "--host", "")
        self.assertEqual(code, 0)
        self.assertIn("this server on every interface (--host is empty) answers anyone who reaches it", err)

    @unittest.skipUnless(_compiler(), "no C compiler")
    def test_the_server_core_does_not_listen(self):
        with tempfile.TemporaryDirectory() as d:
            port = free_port()
            proc = subprocess.Popen([str(fake_binary(Path(d))), "--host", "", "--port", str(port)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                self.fail(f"the server runs: {out}{err}")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "server failed: --host is empty: name an address (0.0.0.0 means every interface)\n")
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=2).close()


def built(name: str) -> str:
    """A binary of .deps/redmetal, else the test is skipped."""
    path = BUILT / name
    if not path.is_file():
        raise unittest.SkipTest(f"{name} is not built")
    return str(path)


def refused(name: str, *args: str) -> tuple[int, str]:
    """A native tool on a model that does not exist: exit code and stderr."""
    run = subprocess.run([built(name), "/nonexistent.gguf", *args], capture_output=True, text=True, timeout=60)
    return run.returncode, run.stderr


class RefusedValueTests(unittest.TestCase):
    """redlite-server and redlite-generate name the option and the value they refuse."""

    def test_the_option_and_the_value_are_named(self):
        shared = [("--context", "-5"), ("--cache-mib", "0"), ("--batch", "-1"), ("--min-p", "nan"), ("--state-max-mib", "x")]
        for name, options in (("redlite-server", [("--port", "70000"), ("--parallel", "3"), ("--steer-layers", "4"), *shared]),
                              ("redlite-generate", [("--seed", "1x"), *shared])):
            for option, value in options:
                with self.subTest(name=name, option=option):
                    self.assertEqual(refused(name, option, value), (2, f"invalid value for {option}: {value}\n"))

    def test_a_missing_value_names_the_option(self):
        for name in ("redlite-server", "redlite-generate"):
            for option in ("--context", "--state-dir", "--steer"):
                with self.subTest(name=name, option=option):
                    self.assertEqual(refused(name, option), (2, f"invalid value for {option}: (missing)\n"))
            code, err = refused(name, "--no-such-option")
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith("unknown option --no-such-option\n"), err)


if __name__ == "__main__":
    unittest.main()
