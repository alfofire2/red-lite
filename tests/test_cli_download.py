"""dev89: `redlite download` and the checks of a model file before an engine starts. A fake `hf` stands on PATH: no
network, no model."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from redlite import cli
from redlite.model_catalog import resolve_variant

ROOT = Path(__file__).resolve().parents[1]
HUB = "https://huggingface.co"
INTERRUPTED = "Download interrupted. Run the same command again (hf may start this file from the beginning)."

# as the real one: a partial file of a random name in the target's cache, removed on the way out of a Ctrl-C (exit 130)
FAKE_HF = """
import os, pathlib, sys, time
args = sys.argv[1:]
cache = pathlib.Path(args[args.index("--local-dir") + 1], ".cache/huggingface/download")
cache.mkdir(parents=True, exist_ok=True)
partial = cache / "x.1234.incomplete"
partial.write_text("x")
pathlib.Path(os.environ["READY"]).touch()
try:
    if "FAKE_EXIT" in os.environ:
        sys.exit(int(os.environ["FAKE_EXIT"]))
    time.sleep(120)
except KeyboardInterrupt:
    time.sleep(1)
    partial.unlink()
    sys.exit(130)
"""


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name).resolve()
        self.models, self.ready = self.d / "models", self.d / "ready"
        for name in ("home", "bin"):
            (self.d / name).mkdir()

    def fake_hf(self):
        (self.d / "fake_hf.py").write_text(FAKE_HF)
        hf = self.d / "bin" / "hf"
        hf.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.d / "fake_hf.py"}" "$@"\n')
        hf.chmod(0o755)

    def start(self, *argv, package=ROOT, command="download", **env):
        """redlite download as a terminal starts it: a process group of its own; only the fakes are on PATH."""
        p = subprocess.Popen(
            [sys.executable, "-m", "redlite.cli", command, *argv,
             *(["--dir", str(self.models)] if command == "download" else [])], cwd=self.d,
            env={"HOME": str(self.d / "home"), "PATH": str(self.d / "bin"), "PYTHONPATH": str(package),
                 "READY": str(self.ready), **env},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(self.stop, p)
        return p

    @staticmethod
    def stop(p):
        try:
            os.killpg(p.pid, signal.SIGKILL)   # also a fake hf that outlived the launcher
        except (ProcessLookupError, PermissionError):
            pass
        p.communicate()

    def download(self, *argv, **kw):
        p = self.start(*argv, **kw)
        out, err = p.communicate(timeout=60)
        self.assertNotIn("Traceback", err)
        return p.returncode, out, err

    def interrupt(self, send):
        p = self.start("mtp")
        deadline = time.monotonic() + 60
        while not self.ready.exists():
            self.assertIsNone(p.poll())
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        send(p)
        out, err = p.communicate(timeout=60)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("resume", (out + err).lower())
        return p.returncode, err, list(self.models.rglob("*.incomplete"))

    def test_ctrl_c_waits_until_hf_has_removed_its_partial_file(self):
        self.fake_hf()
        rc, err, left = self.interrupt(lambda p: os.killpg(p.pid, signal.SIGINT))
        self.assertEqual((rc, left), (130, []))
        self.assertEqual(err.strip(), INTERRUPTED)

    def test_a_killed_hf_leaves_a_partial_file_and_its_folder_is_named(self):
        self.fake_hf()
        rc, err, left = self.interrupt(lambda p: p.terminate())   # goes on to hf, which dies of it
        self.assertEqual((rc, len(left)), (128 + signal.SIGTERM, 1))
        self.assertEqual(err.strip().splitlines(), [
            INTERRUPTED, f"Partial files (*.incomplete) are left in {self.models / '.cache/huggingface/download'}; "
                         "delete them when no other download is running."])

    def test_a_failed_download_is_not_called_interrupted(self):
        self.fake_hf()
        rc, _, err = self.download("mtp", FAKE_EXIT="7")
        self.assertEqual(rc, 7)
        self.assertEqual(err.splitlines()[0], "Download failed: hf ended with exit code 7.")

    def test_without_hf_the_urls_and_the_folder_are_printed(self):
        for name, folder in (("24gb", ""), ("qwen4", "qwen4/UD-Q4_K_XL"), ("qwen4-ista-iq3s", "qwen4/ISTA-IQ3_S")):
            v = resolve_variant(name)
            want = [f"{HUB}/{v.repo}/resolve/main/{f}" for f in (v.filename, *v.extra_files)]
            for dry_run in (True, False):
                with self.subTest(name=name, dry_run=dry_run):
                    rc, out, err = self.download(name, *["--dry-run"] * dry_run)
                    self.assertEqual(rc, 0 if dry_run else 2)
                    self.assertIn(f"variant : {v.key} ", out)
                    self.assertEqual([line.split()[-1] for line in out.splitlines() if line.startswith("url ")], want)
                    self.assertIn(f"folder  : {self.models / folder}\n", out)
                    self.assertEqual("brew install hf (or python3 -m pip install -U huggingface_hub)" in err, not dry_run)
                    self.assertFalse(self.models.exists())

    def test_an_installed_copy_refuses_files_only_a_checkout_runs(self):
        self.fake_hf()
        package = self.d / "python"
        shutil.copytree(ROOT / "redlite", package / "redlite", ignore=shutil.ignore_patterns("__pycache__"))
        text = ("{} needs the launcher's llama.cpp engines from a source checkout and was not checked with the native "
                "runtime; for this installation take 24gb or 48gb (--force downloads anyway)\n")
        for name, key in (("quality", "q4_k_m"), ("balanced", "iq2_xs"), ("iq2_s", "iq2_s")):
            with self.subTest(name=name):
                rc, _, err = self.download(name, package=package, FAKE_EXIT="0")
                self.assertEqual((rc, err, self.ready.exists()), (2, "redlite: " + text.format(key), False))
                rc, out, err = self.download(name, "--dry-run", package=package)
                self.assertEqual((rc, err), (0, ""))
                self.assertIn("note    : " + text.format(key), out)
        self.assertEqual(self.download("quality", "--force", package=package, FAKE_EXIT="0")[0], 0)
        self.assertTrue(self.ready.exists())
        rc, out, _ = self.download("qwen4-mtp", "--dry-run", package=package)
        self.assertEqual(rc, 0)
        self.assertIn("note    : only llama.cpp uses this head", out)
        self.assertNotIn("note", self.download("24gb", "--dry-run", package=package)[1])

        def marked():
            out = self.download(command="models", package=package)[1]
            return [line.split()[0] for line in out.splitlines() if line.endswith(" *")], "source checkout" in out

        self.assertEqual(marked(), (["iq2_xs", "iq2_s", "q4_k_m"], True))
        # with the engine, or in a checkout before `redlite bootstrap`, nothing is said
        engine = package / ".deps" / "oversized-moe-runtime" / "build" / "bin" / "oversized-moe"
        for present in (engine, package / "scripts" / "bootstrap_macos.sh"):
            present.parent.mkdir(parents=True)
            present.touch()
            self.assertNotIn("note", self.download("quality", "--dry-run", package=package)[1])
            self.assertEqual(marked(), ([], False))
            present.unlink()

    def test_the_tarball_text_says_that_download_needs_hf(self):
        install = (ROOT / "scripts" / "package_release.sh").read_text().split("INSTALL.md\" <<EOF", 1)[1]
        readme = (ROOT / "README.md").read_text().split("**Without Homebrew: the release tarball**", 1)[1].split("\n**", 1)[0]
        for text in (install, readme):
            text = " ".join(text.replace("\\`", "`").split())
            self.assertIn("needs the Hugging Face CLI (`hf`", text)
            self.assertIn("`redlite download NAME --dry-run` prints the URLs", text)


def run_main(*argv):
    """cli.main in this process: (exit code, stdout, stderr)"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def sparse(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


class DiskSpaceTests(unittest.TestCase):
    """The free space is what cli.detect says of the target; hf is a mock, and a command that cannot exist: should
    cmd_download start it another way, the test fails and nothing is downloaded."""
    GIB = 1 << 30
    NEED = 19_320_000_000   # 24gb

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.models = Path(tmp.name).resolve() / "new" / "models"

    def download(self, free, *argv):
        """(exit code, stdout, stderr, whether hf ran)"""
        with mock.patch.object(cli, "detect", return_value=mock.Mock(free_disk_bytes=free)) as detect, \
                mock.patch.object(cli, "_hf_binary", return_value=["/nonexistent/hf", "download"]), \
                mock.patch.object(cli, "call_native_foreground", return_value=0) as hf:
            r = run_main("download", *argv, "--dir", str(self.models))
        self.assertTrue(detect.called, "the free space was not asked for")
        return *r, hf.called

    def test_too_little_space_stops_before_hf(self):
        margin = self.NEED + 2 * self.GIB
        rc, out, err, ran = self.download(margin - 1, "24gb")
        self.assertEqual((rc, ran), (2, False))
        self.assertEqual(err, f"redlite: not enough disk space in {self.models}: redlite_f2 needs 18.0 GiB and 2 GiB to "
                              "spare, 20.0 GiB are free (--force downloads anyway)\n")
        self.assertFalse(self.models.exists())
        self.assertEqual(self.download(self.GIB, "24gb", "--force")[::3], (0, True))
        rc, out, err, ran = self.download(self.GIB, "24gb", "--dry-run")
        self.assertEqual((rc, err, ran), (0, "", False))
        self.assertIn("space   : needs 18.0 GiB, 1.0 GiB free\n", out)
        self.assertEqual(self.download(margin, "24gb")[::3], (0, True))

    def test_partial_files_are_named(self):
        folder = self.models / ".cache" / "huggingface" / "download"
        sparse(folder / "a.incomplete", 1)
        err = self.download(self.GIB, "24gb")[2]
        self.assertEqual(err.count("\n"), 1)
        self.assertIn(f"; partial files (*.incomplete) of earlier downloads are in {folder}\n", err)

    def test_only_a_complete_file_is_taken_off(self):
        f2, q4 = resolve_variant("24gb"), resolve_variant("qwen4")
        for size, want in ((19_319_615_936, "0.0"), (50_000_000, "18.0")):
            sparse(self.models / f2.filename, size)
            self.assertIn(f"space   : needs {want} GiB", self.download(100 * self.GIB, "24gb", "--dry-run")[1])
        part1, part2 = (self.models / "qwen4" / f for f in (q4.filename, *q4.extra_files))
        sparse(part1, 24_719_106_144)
        self.assertIn("needs 33.8 GiB", self.download(100 * self.GIB, "qwen4", "--dry-run")[1])
        sparse(part2, 11_520_258_240)
        self.assertIn("needs 0.0 GiB", self.download(100 * self.GIB, "qwen4", "--dry-run")[1])


class FakeMac(unittest.TestCase):
    """The launcher on a fake 48 GiB Mac with a models folder of its own; no engine starts (--dry-run)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.models = Path(tmp.name).resolve()
        hw = mock.Mock(is_apple_silicon=True, system="Darwin", machine="arm64", chip="Apple M4 Max", ram_gib=48.0,
                       ram_bytes=48 << 30, logical_cpus=16, perf_cpus=12, free_disk_gib=100.0)
        for patch in (mock.patch.multiple(cli, detect=lambda *_: hw, gpu_wired_limit_mib=lambda: 0,
                                          NATIVE_MODELS_DIR=self.models),
                      mock.patch("redlite.runner._first_existing", side_effect=lambda paths: list(paths)[0])):
            patch.start()
            self.addCleanup(patch.stop)

    def assertRefused(self, argv, text):
        with self.subTest(argv=argv):
            rc, _, err = run_main(*argv)
            self.assertEqual((rc, err), (2, f"redlite: {text}\n"))

    def assertRuns(self, *argv):
        with self.subTest(argv=argv):
            rc, out, err = run_main(*argv)
            self.assertEqual(rc, 0, err)
            self.assertIn("\n[redlite] ", "\n" + out)


SKIP = " (REDLITE_SKIP_SIZE_CHECK=1 starts it as it is)"


class DamagedModelTests(FakeMac):
    def test_a_larger_file_passes(self):   # as after a new upload under the same name
        sparse(self.models / resolve_variant("24gb").filename, 19_400_000_000)
        self.assertRuns("chat", "--dry-run")
        self.assertRuns("serve", "--native", "--dry-run")
        v = resolve_variant("qwen4")
        for name, size in zip((v.filename, *v.extra_files), (24_719_106_144, 11_600_000_000)):
            sparse(self.models / "qwen4" / name, size)
        self.assertRuns("serve", "--qwen4", "--dry-run")

    def test_the_variable_starts_a_cut_file(self):
        sparse(self.models / resolve_variant("24gb").filename, 50_000_000)
        with mock.patch.dict(os.environ, {"REDLITE_SKIP_SIZE_CHECK": "1"}):
            self.assertRuns("chat", "--dry-run")
            self.assertRuns("serve", "--native", "--dry-run")
        with mock.patch.dict(os.environ, {"REDLITE_SKIP_SIZE_CHECK": "0"}):
            self.assertEqual(run_main("chat", "--dry-run")[0], 2)

    def test_a_cut_qwen3_file(self):
        f2 = self.models / resolve_variant("24gb").filename
        for size, gib in ((0, "0.00"), (50_000_000, "0.05"), (19_300_000_000, "17.97")):
            sparse(f2, size)
            text = (f"{f2} is damaged or incomplete ({gib} GiB, expected about 17.99 GiB): delete it and run "
                    f"redlite download 24gb{SKIP}")
            for argv in (["chat"], ["chat", str(f2)], ["serve", "--native"], ["serve", "--native", str(f2)]):
                self.assertRefused([*argv, "--dry-run"], text)
        sparse(f2, 19_319_615_936)   # the real size
        self.assertRuns("chat", "--dry-run")
        self.assertRuns("serve", "--native", "--dry-run")

    def test_a_split_build_counts_all_its_parts(self):
        v = resolve_variant("qwen4")
        part1, part2 = (self.models / "qwen4" / f for f in (v.filename, *v.extra_files))
        sparse(part1, 24_719_106_144)
        sparse(part2, 5_000_000_000)
        for argv in (["serve", "--qwen4"], ["serve", "--qwen4", "--native"],
                     ["service", "install", "--no-api-key", "--dry-run", "--", "--qwen4"]):
            self.assertRefused([*argv, *([] if argv[0] == "service" else ["--dry-run"])],
                               f"{part1} (2 parts) is damaged or incomplete (27.68 GiB, expected about 33.75 GiB): "
                               f"delete it and run redlite download qwen4{SKIP}")
        sparse(part2, 11_520_258_240)
        self.assertRuns("serve", "--qwen4", "--dry-run")

    def test_the_table_of_another_build(self):
        ista, table = (self.models / v.subdir / v.filename for v in map(resolve_variant, ("qwen4-ista-iq3s", "qwen4-table")))
        sparse(ista, 16_613_949_728)
        sparse(table, 1)
        self.assertRefused(["serve", "--qwen4", "--native", "--dry-run"],
                           f"{table} is damaged or incomplete (0.00 GiB, expected about 10.73 GiB): delete it and run "
                           f"redlite download qwen4-table{SKIP}")
        sparse(table, 11_520_258_240)
        self.assertRuns("serve", "--qwen4", "--native", "--dry-run")

    def test_a_file_that_is_not_in_the_catalog_has_no_expected_size(self):
        own = self.models / "own.gguf"
        sparse(own, 1)
        for argv in (["chat"], ["serve", "--native"], ["serve", "--qwen4"], ["serve", "--qwen4", "--native"]):
            self.assertRuns(*argv, str(own), "--dry-run")


def gguf(architecture, before=0):
    """The header of a GGUF without tensors: a token list of `before` entries, then the architecture."""
    def string(text):
        return struct.pack("<Q", len(text)) + text.encode()

    tokens = string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, before) + string("token") * before
    return (b"GGUF" + struct.pack("<IQQ", 3, 0, 2) + tokens
            + string("general.architecture") + struct.pack("<I", 8) + string(architecture))


class ModelPathTests(FakeMac):
    """A folder, a part of a split model and a Qwen4 file given to the commands of Qwen3."""
    PLANNED = (["plan"], ["run", "--dry-run"], ["serve", "--dry-run"], ["bench", "--dry-run"],
               ["sweep", "--output", "", "--dry-run"])

    def assertRefused(self, argv, text):
        super().assertRefused(argv, text)
        self.assertEqual(run_main(*argv)[1], "")   # nothing before it, such as the heading of the sweep's table

    def test_a_folder(self):
        for command, *rest in self.PLANNED:
            self.assertRefused([command, str(self.models), *rest], f"{self.models} is a folder, not a GGUF file")

    def test_a_split_model_is_all_its_parts(self):
        parts = [self.models / f"x-0000{i}-of-00002.gguf" for i in (1, 2)]
        sparse(parts[0], 20 << 30)
        for command, *rest in self.PLANNED:
            self.assertRefused([command, str(parts[0]), *rest],
                               f"{parts[0].name} is one part of a split model and {parts[1]} is missing")
        sparse(parts[1], 25 << 30)
        for part in parts:
            rc, out, _ = run_main("plan", str(part))
            self.assertIn("model            : 45.00 GiB\n", out)
            self.assertIn("mode             : ssd-cpu\n", out)

    def test_a_qwen4_file_names_its_command(self):
        for name, before in (("early.gguf", 0), ("late.gguf", 50_000), ("alone-00001-of-00002.gguf", 0)):
            model = self.models / name
            model.write_bytes(gguf("qwen4exp", before))
            for command, *rest in (*self.PLANNED, ["chat", "--dry-run"], ["serve", "--native", "--dry-run"]):
                self.assertRefused([command, str(model), *rest],
                                   f"this is a Qwen4 file: redlite serve --qwen4 {model} [--native]")
        self.assertRuns("serve", "--qwen4", "--native", str(self.models / "early.gguf"), "--dry-run")

    def test_the_second_part_of_a_qwen4_build(self):
        part1, part2 = (self.models / f"q-0000{i}-of-00002.gguf" for i in (1, 2))
        part1.write_bytes(gguf("qwen4exp"))
        part2.write_bytes(b"GGUF")   # only the first part names the architecture
        self.assertRefused(["plan", str(part2)], f"this is a Qwen4 file: redlite serve --qwen4 {part1} [--native]")

    def test_other_headers_are_left_alone(self):
        whole = gguf("qwen4exp")
        for i, header in enumerate((b"", b"GGUF", whole[:-1], b"x" + whole[1:], gguf("qwen3next"))):
            model = self.models / f"m{i}.gguf"
            model.write_bytes(header)
            for argv in (["chat"], ["serve", "--native"], ["serve"], ["run"]):
                self.assertRuns(*argv, str(model), "--dry-run")


if __name__ == "__main__":
    unittest.main()
