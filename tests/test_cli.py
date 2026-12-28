import unittest

from redlite.cli import build_parser


class CliTests(unittest.TestCase):
    def setUp(self):
        self.p = build_parser()

    def test_run_regular_args_not_swallowed(self):
        a = self.p.parse_args(["run", "x.gguf", "-p", "hello", "-n", "10", "--single-turn", "--dry-run"])
        self.assertEqual(a.prompt, "hello")
        self.assertEqual(a.tokens, 10)
        self.assertTrue(a.single_turn)
        self.assertTrue(a.dry_run)

    def test_engine_args_are_remainder(self):
        a = self.p.parse_args(["run", "x.gguf", "--engine-args", "--temp", "0.5"])
        self.assertEqual(a.extra, ["--temp", "0.5"])

    def test_native_chat_defaults(self):
        a = self.p.parse_args(["chat"])
        self.assertIsNone(a.model)  # dev31: chosen at run time among models/ (redlite.planner.select_native_model)
        self.assertEqual(a.context, 4096)
        self.assertIsNone(a.cache_mib)  # chosen from RAM at run time (redlite.planner.native_defaults)
        self.assertIsNone(a.batch)
        self.assertEqual(a.max_tokens, 256)
        self.assertEqual(a.temperature, 0.7)
        self.assertEqual(a.top_k, 40)
        self.assertEqual(a.top_p, 0.95)

    def test_native_chat_accepts_model_override(self):
        a = self.p.parse_args(["chat", "x.gguf"])
        self.assertEqual(a.model, "x.gguf")

    def test_native_chat_options(self):
        a = self.p.parse_args([
            "chat", "x.gguf", "--prompt", "ciao", "--system", "Rispondi in italiano",
            "-c", "2048", "--cache-mib", "1024", "-n", "64",
            "--temperature", "0", "--top-k", "0", "--top-p", "1", "--seed", "42",
            "--stats", "--no-stream", "--dry-run", "--batch", "64",
        ])
        self.assertEqual(a.batch, 64)
        self.assertEqual(a.prompt, "ciao")
        self.assertEqual(a.system, "Rispondi in italiano")
        self.assertEqual(a.context, 2048)
        self.assertEqual(a.cache_mib, 1024)
        self.assertEqual(a.max_tokens, 64)
        self.assertEqual(a.temperature, 0.0)
        self.assertEqual(a.top_k, 0)
        self.assertEqual(a.top_p, 1.0)
        self.assertEqual(a.seed, 42)
        self.assertTrue(a.stats)
        self.assertTrue(a.no_stream)
        self.assertTrue(a.dry_run)

    def test_sweep_contexts(self):
        a = self.p.parse_args(["sweep", "x.gguf", "--contexts", "2048,4096,8192"])
        self.assertEqual(a.contexts, [2048, 4096, 8192])

    def test_models_json_flag(self):
        import json
        import sys
        from io import StringIO
        import unittest
        from unittest.mock import patch

        # Test --json flag outputs JSON list
        a = self.p.parse_args(["models", "--json"])
        self.assertTrue(a.json)

        # Mock sys.stdout to capture output
        with patch('sys.stdout', new=StringIO()) as out:
            # Need to re-run cmd_models since it's a function, not a method
            from redlite.cli import cmd_models
            cmd_models(a)
            output = out.getvalue()
            data = json.loads(output)
            self.assertIsInstance(data, list)
            self.assertGreater(len(data), 0)
            self.assertEqual(set(data[0].keys()), {"key", "repo", "filename", "nominal_gb", "quality", "recommended_mode",
                                                   "aliases", "extra_files", "subdir", "on_disk"})

    def test_models_says_what_is_on_disk(self):
        import io
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        from redlite import cli
        from redlite.model_catalog import VARIANTS

        def run(*flags):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(cli.main(["models", *flags]), 0)
            return out.getvalue()

        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "NATIVE_MODELS_DIR", Path(d)):
            def sparse(key, share=1.0, parts=None):
                v = VARIANTS[key]
                names = (v.filename, *v.extra_files)[:parts]
                for name in names:
                    path = Path(d) / v.subdir / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("wb") as f:
                        f.truncate(int(v.nominal_gb * 1e9 * share) // len(names))

            sparse("redlite_f2"), sparse("iq2_xxs", 0.5), sparse("qwen4_q6", parts=1)
            want = {"redlite_f2": "yes", "iq2_xxs": "incomplete", "qwen4_q6": "part missing", "redlite_e3": "no"}
            data = {v["key"]: v for v in json.loads(run("--json"))}
            self.assertEqual({k: data[k]["on_disk"] for k in want}, want)
            self.assertEqual(data["redlite_f2"]["aliases"], ["24gb", "f2"])
            self.assertEqual(data["qwen4_q6"]["subdir"], "qwen4")
            self.assertEqual(len(data["qwen4_q6"]["extra_files"]), 1)
            rows = {line.split()[0]: line for line in run().splitlines()}
            for key, state in want.items():
                self.assertIn(f" {state} ", rows[key])
            self.assertIn("24gb, f2", rows["redlite_f2"])
            self.assertIn("names", rows["variant"])


if __name__ == "__main__":
    unittest.main()


class SteerArgsTests(unittest.TestCase):
    def test_chat_passes_steering_options(self):
        import argparse
        from redlite.cli import _steer_args
        a = argparse.Namespace(steer="v.f32", steer_layers="12-23", steer_strength=0.3, steer_tokens=None, history="h.txt")
        self.assertEqual(_steer_args(a), ["--steer", "v.f32", "--steer-layers", "12-23", "--steer-strength", "0.3", "--history", "h.txt"])
        self.assertEqual(_steer_args(argparse.Namespace(steer=None, steer_layers=None, steer_strength=None, steer_tokens=None)), [])


class InstalledLayoutTests(unittest.TestCase):
    """dev57: REDLITE_MODELS overrides the models folder; native binaries are also found on PATH."""

    def test_models_dir_override(self):
        import os
        import subprocess
        import sys
        out = subprocess.check_output([sys.executable, "-c", "from redlite.cli import NATIVE_MODELS_DIR; print(NATIVE_MODELS_DIR)"],
                                      env={**os.environ, "REDLITE_MODELS": "/tmp/rl-models-test"}, text=True)
        self.assertEqual(out.strip(), "/tmp/rl-models-test")

    def test_native_binary_from_path(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from redlite import runner
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "redlite-generate"
            exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
            with patch.object(runner, "REDMETAL_BIN", Path(d) / "missing"), patch.dict(os.environ, {"PATH": d}):
                self.assertEqual(runner.native_generate(), exe)


class DetectMissingDirTests(unittest.TestCase):
    def test_detect_on_missing_nested_dir(self):
        from redlite.hardware import detect
        self.assertGreater(detect("/tmp/rl-missing-a/b/c").free_disk_bytes, 0)


class SetupPiTests(unittest.TestCase):
    """dev61: redlite setup-pi adds the provider and keeps the others."""

    def test_merges_into_existing_models_json(self):
        import json
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "models.json").write_text(json.dumps({"providers": {"ollama": {"baseUrl": "x"}}}))
            out = subprocess.run([sys.executable, "-m", "redlite.cli", "setup-pi", "--port", "8091", "--context", "16384"],
                                 env={**os.environ, "PI_CODING_AGENT_DIR": d}, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            cfg = json.loads((Path(d) / "models.json").read_text())
            self.assertEqual(set(cfg["providers"]), {"ollama", "redlite"})
            red = cfg["providers"]["redlite"]
            self.assertEqual(red["baseUrl"], "http://127.0.0.1:8091/v1")
            self.assertEqual(red["models"][0]["contextWindow"], 16384)
            self.assertEqual(red["models"][0]["samplingParams"], {"temperature": 0.3})   # dev63: no agent loops at 0.3

    def test_api_key_file_and_host(self):
        """pi reads the key from the file at request time: models.json holds the command, not the key."""
        import json
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "my key"
            key.write_text("placeholder-key\n")
            env = {**os.environ, "PI_CODING_AGENT_DIR": d}
            out = subprocess.run([sys.executable, "-m", "redlite.cli", "setup-pi", "--qwen4", "--host", "mac.local",
                                  "--api-key-file", str(key)], env=env, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            text = (Path(d) / "models.json").read_text()
            self.assertNotIn("placeholder-key", text)
            red = json.loads(text)["providers"]["redlite-qwen4"]
            self.assertEqual(red["baseUrl"], "http://mac.local:8080/v1")
            self.assertEqual(red["apiKey"], f"!head -n 1 '{key.resolve()}'")
            self.assertEqual(subprocess.run(red["apiKey"][1:], shell=True, capture_output=True, text=True).stdout.strip(),
                             "placeholder-key")
            self.assertIn("--api-key-file", out.stdout)
            out = subprocess.run([sys.executable, "-m", "redlite.cli", "setup-pi", "--api-key-file", str(Path(d) / "no")],
                                 env=env, capture_output=True, text=True)
            self.assertEqual(out.returncode, 2)
            self.assertIn("API key file not found", out.stderr)

    def test_base_url(self):
        import json
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "PI_CODING_AGENT_DIR": d}
            def setup(*argv):
                return subprocess.run([sys.executable, "-m", "redlite.cli", "setup-pi", *argv], env=env, capture_output=True, text=True)
            for bad in ("https://m.example", "m.example/v1", "ftp://m.example/v1", "https:///v1", "https://[::1/v1",
                        "https://m.example/?x=/v1", "https://m.example/#/v1", "https://m.example:abc/v1",
                        "https://m.example:99999/v1", "https://exa mple/v1"):
                out = setup("--qwen4", "--base-url", bad)
                self.assertEqual(out.returncode, 2, bad)
                self.assertIn("ending in /v1", out.stderr)
            self.assertFalse((Path(d) / "models.json").exists())
            for flags, name in ((["--qwen4"], "redlite-qwen4"), ([], "redlite")):
                out = setup(*flags, "--host", "other", "--port", "9", "--base-url", "https://m.example/v1/")
                self.assertEqual(out.returncode, 0, out.stderr)
                cfg = json.loads((Path(d) / "models.json").read_text())["providers"][name]
                self.assertEqual(cfg["baseUrl"], "https://m.example/v1")
                self.assertIn("https://m.example/v1", out.stdout)
                self.assertNotIn("start the server", out.stdout)

    def test_permissions_are_kept_or_private(self):
        import os
        import stat
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "PI_CODING_AGENT_DIR": d}
            cmd = [sys.executable, "-m", "redlite.cli", "setup-pi"]
            subprocess.run(cmd, env=env, check=True, capture_output=True)
            path = Path(d) / "models.json"
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)   # new file: private
            import json
            red = json.loads(path.read_text())["providers"]["redlite"]["models"][0]
            self.assertEqual(red["contextWindow"], 65536)   # dev65: 64K by default (16/18 hard tasks against 10/18 at 32K)
            path.chmod(0o640)
            subprocess.run(cmd, env=env, check=True, capture_output=True)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)   # existing file: unchanged


class SetupPiNativeTests(unittest.TestCase):
    """dev89: with only Red Lite's own server installed, setup-pi --qwen4 names that one and its context."""

    def test_setup_pi_names_the_native_server_when_it_is_the_one_there(self):
        import io
        import json
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        from redlite import cli, runner

        def found(there):
            def lookup():
                if not there:
                    raise runner.EngineMissing
                return Path("/x/engine")
            return lookup

        for llama, native, context, flag in ((False, True, 131072, True), (True, True, 262144, False),
                                             (False, False, 262144, False)):
            with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}), \
                    mock.patch.object(cli, "detect", return_value=mock.Mock(ram_bytes=48 << 30)), \
                    mock.patch.object(runner, "qwen4_llama_server", found(llama)), \
                    mock.patch.object(runner, "native_qwen4_server", found(native)), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                os.environ.pop("PI_CODING_AGENT_DIR", None)
                self.assertEqual(cli.main(["setup-pi", "--qwen4"]), 0)
                config = json.loads((Path(home) / ".pi" / "agent" / "models.json").read_text())
            with self.subTest(llama=llama, native=native):
                self.assertEqual(config["providers"]["redlite-qwen4"]["models"][0]["contextWindow"], context)
                self.assertEqual("redlite serve --qwen4 --native " in out.getvalue(), flag, out.getvalue())


class DoctorTests(unittest.TestCase):
    """dev86: redlite doctor reports the Qwen4 pieces and still succeeds when they are missing."""

    def run_doctor(self, home, project, engines, pi, *flags):
        import io
        import os
        from unittest import mock
        from pathlib import Path
        from redlite import cli
        hw = mock.Mock(is_apple_silicon=True, system="Darwin", machine="arm64", chip="Apple M4 Max", ram_gib=48.0,
                       ram_bytes=48 << 30, logical_cpus=16, perf_cpus=12, free_disk_gib=100.0,
                       translated=getattr(self, "translated", False))
        cwd = os.getcwd()
        try:
            os.chdir(project)
            with mock.patch.dict(os.environ, {"HOME": str(home)}), \
                    mock.patch.object(cli, "NATIVE_MODELS_DIR", Path(home) / "models"), \
                    mock.patch.object(cli, "_engine_versions", return_value=getattr(self, "versions", {})), \
                    mock.patch.object(cli, "detect", return_value=hw), \
                    mock.patch.object(cli, "snapshot", return_value=None), \
                    mock.patch.object(cli, "gpu_wired_limit_mib", return_value=0), \
                    mock.patch.object(cli, "engine_status", return_value=engines), \
                    mock.patch.object(cli.shutil, "which", side_effect=lambda n: f"/bin/{n}" if n != "pi" or pi else None), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                rc = cli.main(["doctor", *flags])
        finally:
            os.chdir(cwd)
        return rc, out.getvalue()

    def test_qwen4_pieces(self):
        import json
        import tempfile
        from pathlib import Path
        from redlite import cli
        missing = {"qwen4_llama_server": False, "native_redlite_qwen4": False, "native_redlite_qwen4_server": False}
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project:
            rc, text = self.run_doctor(home, project, missing, False)
            self.assertEqual(rc, 0)   # optional pieces missing: not a failure
            self.assertIn("qwen4_llama_server         : NOT BUILT", text)
            self.assertIn("native_redlite_qwen4_server: NOT BUILT", text)
            self.assertIn("pi           : MISSING", text)
            self.assertIn("worker skill  : not installed (redlite setup-claude-code)", text)
            for base, body in ((Path(home), cli.CLAUDE_SKILL.read_text()), (Path(project), "an older skill\n")):
                f = base / ".claude" / "skills" / "redlite-worker" / "SKILL.md"
                f.parent.mkdir(parents=True)
                f.write_text(body)
            rc, text = self.run_doctor(home, project, dict.fromkeys(missing, True), True)
            self.assertIn("native_redlite_qwen4       : READY", text)
            self.assertIn("pi           : OK", text)
            self.assertIn("worker skill  : global, project (older copy: run redlite setup-claude-code again)", text)
            rc, text = self.run_doctor(home, project, missing, True, "--json")
            report = json.loads(text)
            self.assertEqual(report["worker_skill"], {"global": "current", "project": "outdated"})
            self.assertTrue(report["dependencies"]["pi"])
            self.assertFalse(report["engines"]["qwen4_llama_server"])

    def test_doctor_lists_the_models(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from redlite.model_catalog import VARIANTS
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project:
            rc, text = self.run_doctor(home, project, {}.fromkeys(["native_redlite_generate"], True), True)
            self.assertIn("Models        : ~/models\n", text)
            self.assertIn("redlite chat takes: none\n", text)
            (Path(home) / "models").mkdir()
            name = VARIANTS["redlite_f2"].filename
            (Path(home) / "models" / name).write_bytes(os.urandom(100))
            rc, text = self.run_doctor(home, project, {"native_redlite_generate": True}, True)
            self.assertEqual(rc, 0)
            self.assertRegex(text, r"redlite_f2 +0\.0 GiB +incomplete\n")
            self.assertIn(f"redlite chat takes: {name}\n", text)
            self.assertIn("redlite serve --qwen4 --native takes: none\n", text)
            self.assertNotIn(home, text)
            report = json.loads(self.run_doctor(home, project, {"native_redlite_generate": True}, True, "--json")[1])
            self.assertEqual(report["models"], {"folder": "~/models", "chat": name, "qwen4_native": "none",
                                                "files": [{"key": "redlite_f2", "on_disk": "incomplete", "gib": 0.0}]})
            # a file the selection cannot read is said to be so, and doctor goes on
            from unittest import mock
            from redlite import cli
            with mock.patch.object(cli, "select_native_model", side_effect=ValueError("bad header")):
                rc, text = self.run_doctor(home, project, {"native_redlite_generate": True}, True)
            self.assertEqual(rc, 0)
            self.assertIn("redlite chat takes: unreadable\n", text)

    def test_doctor_names_an_engine_of_another_version(self):
        import io
        import tempfile
        from pathlib import Path
        from unittest import mock
        from redlite import __version__, cli, runner

        def missing():
            raise runner.EngineMissing("x")

        real = cli._engine_versions
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "redlite-generate"

            def doctor(body, installed=False):
                exe.write_text(f"#!/bin/sh\n{body}\n")
                exe.chmod(0o755)
                with mock.patch.object(runner, "native_generate", return_value=exe), \
                        mock.patch.object(runner, "native_server", missing), \
                        mock.patch.object(runner, "native_qwen4_server", missing), \
                        mock.patch.object(cli, "_installed_copy", return_value=installed):
                    found = real()
                    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project, \
                            mock.patch.object(self, "versions", found, create=True):
                        return found, self.run_doctor(home, project, {"native_redlite_generate": True}, True)[1]

            said = f"redlite-generate is 0.0.1, the launcher is {__version__}: "
            found, text = doctor("echo 'redlite-generate 0.0.1 - test'")
            self.assertEqual(found, {"redlite-generate": "0.0.1"})
            self.assertIn(said + "rebuild with make native\n", text)
            self.assertIn(said + "reinstall\n", doctor("echo 'redlite-generate 0.0.1 - test' >&2", installed=True)[1])
            for body in (f"echo 'redlite-generate {__version__} - test'", "echo 'redlite-generate dev - test'",
                         "echo usage"):
                self.assertNotIn("the launcher is", doctor(body)[1], body)
            with mock.patch.object(cli, "ENGINE_HELP_SECONDS", 0.2):
                self.assertEqual(doctor("exec sleep 30")[0], {})

    def test_an_intel_python_is_named_and_bootstrap_runs_as_arm64(self):
        import json
        import tempfile
        from unittest import mock
        from redlite import cli
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project:
            for translated in (False, True):
                with mock.patch.object(self, "translated", translated, create=True):
                    rc, text = self.run_doctor(home, project, {"native_redlite_generate": True}, True)
                    report = json.loads(self.run_doctor(home, project, {"native_redlite_generate": True}, True, "--json")[1])
                self.assertEqual((rc, "Rosetta" in text, report["translated"]), (0, translated, translated))
        for translated, before in ((False, []), (True, ["/usr/bin/arch", "-arm64"])):
            hw = mock.Mock(is_apple_silicon=True, translated=translated)
            with mock.patch.object(cli, "detect", return_value=hw), \
                    mock.patch.object(cli.subprocess, "call", return_value=0) as call:
                self.assertEqual(cli.main(["bootstrap"]), 0)
            self.assertEqual(call.call_args.args[0], [*before, str(cli.ROOT / "scripts" / "bootstrap_macos.sh")])

    def test_macos_below_14_warns(self):
        import json
        import tempfile
        from unittest import mock
        from redlite import cli
        warning = ("WARNING       : macOS 13.6.1 is older than 14: the released binaries and the Homebrew formula need "
                   "macOS 14 or later\n")
        for version, old in (("13.6.1", True), ("14.0", False), ("26.7", False)):
            with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project, \
                    mock.patch.object(cli.platform, "system", return_value="Darwin"), \
                    mock.patch.object(cli.platform, "mac_ver", return_value=(version, ("", "", ""), "arm64")):
                rc, text = self.run_doctor(home, project, {"native_redlite_generate": True}, True)
                self.assertEqual(rc, 0)
                self.assertEqual("is older than 14" in text, old, version)
                self.assertEqual(warning in text, old, version)
                report = json.loads(self.run_doctor(home, project, {"native_redlite_generate": True}, True, "--json")[1])
                self.assertEqual((report["macos"], report["macos_supported"]), (version, not old))


    def test_macos_is_null_off_macos(self):
        import json
        import tempfile
        from unittest import mock
        from redlite import cli
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project, \
                mock.patch.object(cli.platform, "system", return_value="Linux"):
            report = json.loads(self.run_doctor(home, project, {"native_redlite_generate": True}, True, "--json")[1])
        self.assertEqual((report["macos"], report["macos_supported"]), (None, None))


class ServeNativeEngineArgsTests(unittest.TestCase):
    def test_qwen3_native_refuses_engine_args(self):
        """redlite-server takes no pass-through arguments: they used to be dropped without a word."""
        import io
        from unittest import mock
        from redlite import cli
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            cli.main(["serve", "--native", "m.gguf", "--dry-run", "--engine-args", "--foo"])
        self.assertIn("--engine-args is not passed to redlite-server", err.getvalue())


class OldPythonTests(unittest.TestCase):
    """dev88: below Python 3.10 every entry point stops with one line."""

    def test_old_python_gets_one_line(self):
        import os
        import subprocess
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        code = ("import runpy, sys; sys.version_info = (3, 9, 6, 'final', 0); "
                "runpy.run_module(sys.argv[1], run_name='__main__')")
        for module in ("redlite.cli", "redlite.stream_cli", "redlite.ffn_cli", "redlite.topk_cli"):
            r = subprocess.run([sys.executable, "-c", code, module], cwd=root, capture_output=True, text=True,
                               env={**os.environ, "PYTHONPATH": str(root)})
            self.assertEqual(r.returncode, 1, module)
            self.assertEqual(r.stdout, "")
            self.assertRegex(r.stderr, r"^redlite: Python 3\.10 or later is required, this is Python 3\.9 \(.+\); [^\n]+\n$")


class LauncherErrorsTests(unittest.TestCase):
    """dev88: a mistake in the environment, a path or the installation ends in one line on stderr and exit 2."""

    def main(self, *argv, ram_gib=48, **patches):
        """cli.main in this process on a fake Mac: (exit code, stdout, stderr); any other exception fails the test."""
        import contextlib
        import io
        from unittest import mock
        from redlite import cli
        hw = mock.Mock(is_apple_silicon=True, system="Darwin", machine="arm64", chip="Apple M4 Max", ram_gib=float(ram_gib),
                       ram_bytes=ram_gib << 30, logical_cpus=16, perf_cpus=12, free_disk_gib=100.0, translated=False)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.multiple(cli, detect=lambda *_: hw, gpu_wired_limit_mib=lambda: 0, **patches), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def assertOneLine(self, result, *parts):
        rc, _, err = result
        self.assertEqual((rc, err.count("\n")), (2, 1), err)
        for part in ("redlite: ", *parts):
            self.assertIn(part, err)

    def test_a_number_variable_that_is_not_one(self):
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "HOME": home, "PYTHONPATH": root}
            for name, value in (("REDLITE_PORT", "abc"), ("REDLITE_DELEGATE_IDLE_UNLOAD", "ten")):
                for argv in (["doctor"], ["serve", "m.gguf", "--dry-run"], ["delegate", "--port", "1", "x"], ["--help"]):
                    r = subprocess.run([sys.executable, "-m", "redlite.cli", *argv], env={**env, name: value},
                                       capture_output=True, text=True)
                    with self.subTest(name=name, argv=argv):
                        self.assertOneLine((r.returncode, r.stdout, r.stderr), name, repr(value))

    def test_an_empty_number_variable_is_an_unset_one(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"REDLITE_PORT": "", "REDLITE_DELEGATE_IDLE_UNLOAD": ""}):
            args = build_parser().parse_args(["delegate", "x"])
        self.assertEqual((args.port, args.idle_unload), (8080, None))

    def test_a_model_path_that_does_not_exist(self):
        """plan, run, serve and bench printed the bare path, sweep a traceback under an empty table."""
        from pathlib import Path
        for argv in (["plan"], ["run", "--dry-run"], ["serve", "--dry-run"], ["bench", "--dry-run"], ["sweep", "--dry-run"]):
            with self.subTest(argv=argv):
                r = self.main(argv[0], "no/file.gguf", *argv[1:])
                self.assertOneLine(r, f"Model not found: {Path('no/file.gguf').absolute()}\n")
                self.assertEqual(r[1], "")
        for argv in (["chat"], ["serve", "--native"]):   # they said so, with the path as it was typed
            self.assertOneLine(self.main(*argv, "no/file.gguf", "--dry-run"),
                               f"Model not found: {Path('no/file.gguf').absolute()}\n")

    def test_a_brief_that_cannot_be_read(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            missing, binary = Path(d) / "brief.txt", Path(d) / "image.png"
            binary.write_bytes(b"\x89PNG\xff")
            for f, why in ((missing, "No such file or directory"), (Path(d), "Is a directory"), (binary, "not UTF-8 text")):
                with self.subTest(why=why):
                    self.assertOneLine(self.main("delegate", "--no-start", "--port", "1", "--task-file", str(f)),
                                       f"--task-file: cannot read the task from {f}: {why}\n")

    def test_coder_without_a_coder_file_names_the_coder_download(self):
        import tempfile
        from pathlib import Path
        from redlite.model_catalog import resolve_variant
        from redlite.planner import NATIVE_CODER_MODELS
        for alias in ("coder", "coder-48gb"):   # what the message names is what --coder looks for
            self.assertIn(resolve_variant(alias).filename, NATIVE_CODER_MODELS)
        with tempfile.TemporaryDirectory() as d:
            for present in (False, True):   # an empty folder, then one with an Instruct file only
                for argv in (["serve", "--native"], ["chat"]):
                    with self.subTest(present=present, argv=argv):
                        r = self.main(*argv, "--coder", "--dry-run", NATIVE_MODELS_DIR=Path(d))
                        self.assertOneLine(r, f"No Qwen3-Coder-Next file found in {d}.", "redlite download coder ", "coder-48gb")
                        self.assertNotIn("24gb", r[2])
                        if not present:
                            self.assertOneLine(self.main(*argv, "--dry-run", NATIVE_MODELS_DIR=Path(d)),
                                               f"No native model found in {d}. Download one: redlite download 24gb (and "
                                               "redlite download mtp)\n")
                (Path(d) / resolve_variant("24gb").filename).write_bytes(b"GGUF")

    def test_a_missing_native_engine(self):
        """dev89: an installed copy has no make: the message names the binary and what puts it on PATH."""
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        from redlite import runner
        with tempfile.TemporaryDirectory() as d:
            root, model = Path(d) / "root", Path(d) / "m.gguf"
            model.write_bytes(b"GGUF")
            qwen4 = Path(d) / "Qwen4-35B-A3B-X-00001-of-00002.gguf"   # with its part 2: no n-gram table to borrow
            for part in (qwen4, qwen4.with_name("Qwen4-35B-A3B-X-00002-of-00002.gguf")):
                part.write_bytes(b"GGUF")
            empty = Path(d) / "empty"
            empty.mkdir()
            script = root / "scripts" / "bootstrap_macos.sh"
            with mock.patch.multiple(runner, ROOT=root, REDMETAL_BIN=root / ".deps" / "redmetal"), \
                    mock.patch.dict(os.environ, {"PATH": str(empty)}):
                for checkout in (False, True):
                    if checkout:
                        script.parent.mkdir(parents=True)
                        script.write_text("#!/bin/sh\n")
                    for command, name in ((["chat", str(model)], "redlite-generate"),
                                          (["serve", str(model), "--native"], "redlite-server"),
                                          (["serve", "--qwen4", str(qwen4), "--native"], "redlite-qwen4-server")):
                        with self.subTest(checkout=checkout, command=command):
                            r = self.main(*command, "--dry-run")
                            self.assertOneLine(r, *([f"{name} is not built. Run: make native"] if checkout else
                                                    [f"{name} is not on PATH: add the bin folder of the release "
                                                     "tarball to PATH, or reinstall with brew reinstall redlite"]))
                            self.assertEqual("make" in r[2], checkout)

    def test_a_missing_llama_cpp_engine(self):
        """The advice fits the installation: bootstrap in a checkout, the native commands in an installed copy."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from redlite import benchmark, runner
        with tempfile.TemporaryDirectory() as d:
            root, model = Path(d) / "root", Path(d) / "m.gguf"
            model.write_bytes(b"GGUF")
            script = root / "scripts" / "bootstrap_macos.sh"
            none = root / "none"
            with mock.patch.multiple(runner, ROOT=root, LLAMA_BIN=none, OMR_BIN=none), \
                    mock.patch.object(benchmark, "LLAMA_BIN", none):
                for checkout in (False, True):
                    if checkout:
                        script.parent.mkdir(parents=True)
                        script.write_text("#!/bin/sh\n")
                    for command in (["serve"], ["run"], ["bench"], ["sweep", "--output", ""], ["serve", "--mode", "ssd-cpu"],
                                    ["run", "--mode", "ssd-cpu"]):
                        with self.subTest(checkout=checkout, command=command):
                            r = self.main(*command, str(model), "--dry-run")
                            self.assertOneLine(r, *(["Run: redlite bootstrap"] if checkout else
                                                    ["not part of an installed copy", "redlite chat MODEL",
                                                     "redlite serve --native MODEL"]))
                            self.assertEqual("bootstrap" in r[2], checkout)
                none.mkdir()   # the standalone oversized-moe-run cannot serve: this was a RuntimeError
                (none / "oversized-moe-run").write_text("#!/bin/sh\n")
                (none / "oversized-moe-run").chmod(0o755)
                self.assertOneLine(self.main("serve", "--mode", "ssd-cpu", str(model), "--dry-run"), "Run: redlite bootstrap")

    def test_bootstrap_outside_a_checkout(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            self.assertOneLine(self.main("bootstrap", ROOT=Path(d)), "redlite bootstrap needs a source checkout")


class StartFolderTests(unittest.TestCase):
    """dev88: the launcher imports nothing from the folder it is started in, a project the user works on."""

    def assertClean(self, result, code=0):
        r, imported = result
        self.assertEqual((imported, r.returncode), ([], code), r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_bin_redlite(self):
        from pathlib import Path
        from redlite.hardware import detect
        from shadow_cwd import run_in_shadow
        redlite = str(Path(__file__).resolve().parents[1] / "bin" / "redlite")
        for env in ({}, {"PYTHONPATH": ":/none"}, {"PYTHONSAFEPATH": "1"}):   # an empty entry is the current folder
            with self.subTest(env=env):
                self.assertClean(run_in_shadow([redlite, "doctor"], **env), 0 if detect().is_apple_silicon else 1)
                self.assertClean(run_in_shadow([redlite, "delegate", "--help"], **env))
        r, imported = run_in_shadow([redlite, "no-such-command"])
        self.assertEqual((imported, r.returncode), ([], 2))
        self.assertRegex(r.stderr, r"(?s)^usage: redlite .*\nredlite: error: ")

    def test_the_server_delegate_starts(self):
        from pathlib import Path
        from redlite import worker
        from shadow_cwd import run_in_shadow
        cmd = worker.server_command(8080, 4096, native=True)
        r = run_in_shadow(cmd[:cmd.index("serve")] + ["--help"], PYTHONPATH=str(Path(worker.__file__).resolve().parents[1]))
        self.assertClean(r)
        self.assertIn("usage: redlite ", r[0].stdout)
