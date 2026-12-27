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


class BeforeTheModelTests(unittest.TestCase):
    """What redlite-server can refuse without its model it refuses first: the model here does not exist.
    --cpu: off macOS it takes no other backend."""

    def setUp(self):
        self.other = socket.socket()
        self.addCleanup(self.other.close)
        self.other.bind(("127.0.0.1", 0))
        self.other.listen()
        self.port = str(self.other.getsockname()[1])

    def test_a_busy_port(self):
        self.assertEqual(refused("redlite-server", "--cpu", "--port", self.port),
                         (1, f"server failed: cannot listen on 127.0.0.1:{self.port}: Address already in use\n"))

    def test_an_empty_host(self):
        code, err = refused("redlite-server", "--cpu", "--host", "")
        self.assertEqual(code, 1)
        self.assertIn("server failed: --host is empty", err)

    def test_a_state_dir_it_could_not_use(self):
        with tempfile.TemporaryDirectory() as d:
            shared = Path(d) / "shared"
            shared.mkdir()
            shared.chmod(0o777)
            for path, why in ((f"{d}/none", f"--state-dir {d}/none is not a directory\n"),
                              (str(shared), f"--state-dir {shared} must be a directory of yours that group and others cannot "
                                            "write (chmod go-w): its files hold prompts and are loaded as state\n")):
                with self.subTest(path=path):
                    self.assertEqual(refused("redlite-server", "--cpu", "--port", "0", "--state-dir", path), (1, why))
            code, err = refused("redlite-server", "--cpu", "--port", "0", "--state-dir", d)   # a good one: the model is next
            self.assertIn("engine open failed: open /nonexistent.gguf failed", err)
            self.assertEqual(code, 1)

    def test_serve_native_looks_at_the_port_as_serve_qwen4_does(self):
        with mock.patch.object(cli, "run_native_server", return_value=0) as run, \
                mock.patch.object(cli, "run_qwen4_server", return_value=0):
            native = launch("serve", "--native", "MODEL", "--cache-mib", "4096", "--port", self.port)
            qwen4 = launch("serve", "--qwen4", "MODEL", "--native", "--port", self.port)
            run.assert_not_called()
            self.assertEqual((native[0], native[2]), (2, qwen4[2]))
            self.assertIn(f"127.0.0.1:{self.port} is in use", native[2])
            for argv in (["--port", self.port, "--dry-run"], ["--port", str(free_port())]):   # a dry run does not look
                run.reset_mock()
                self.assertEqual(launch("serve", "--native", "MODEL", "--cache-mib", "4096", *argv)[0], 0)
                run.assert_called_once()
            code, _, err = launch("serve", "--native", "MODEL", "--cache-mib", "4096", "--host", "x" * 70)
            self.assertEqual(code, 2)
            self.assertIn("not a valid host name", err)


class MtpBannerTests(unittest.TestCase):
    def test_mtp_options_in_engine_args_are_not_announced_as_the_default(self):
        def banner(*extra):
            code, out, _ = launch("serve", "--qwen4", "MODEL", "--native", "--dry-run", *extra)
            self.assertEqual(code, 0)
            return out.splitlines()[0]

        self.assertIn("MTP on (two drafts, first-draft gate 0.7), K/V", banner())
        self.assertIn("MTP on (two drafts, first-draft gate 0.7), K/V", banner("--engine-args", "--queue", "4"))
        self.assertIn("MTP off, K/V", banner("--no-mtp"))
        for extra in (["--engine-args", "--mtp-depth", "1", "--mtp-pmin1", "0"], ["--no-mtp", "--engine-args", "--mtp"]):
            with self.subTest(extra=extra):
                line = banner(*extra)
                self.assertIn("MTP as given in --engine-args, K/V", line)
                self.assertNotIn("two drafts", line)


if __name__ == "__main__":
    unittest.main()
