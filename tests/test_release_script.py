"""dev88: scripts/release.sh against a temporary repository with a bare origin and a fake gh, package script and vtool."""
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = "1.2.3"
NAME = f"redlite-{V}-macos-arm64"
BINARIES = "redlite-generate redlite-server redlite-engine redlite-qwen4 redlite-qwen4-server"

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, shutil, sys
a = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as f:
    f.write(" ".join(a) + "\n")
jobs = os.environ.get("FAKE_GH_JOBS", "linux=success,macos=success")
if jobs == "error":
    sys.exit(1)
macos_jobs = ("native", "sanitize", "test")
names = {"linux": "Linux / native + sanitize + tests + ruff", **{n: "macOS / " + n for n in macos_jobs}}
if a[:2] == ["run", "list"]:
    print(json.dumps([{"databaseId": 7}] if jobs else []))
elif a[:2] == ["run", "view"]:
    pairs = [j.split("=") for j in jobs.split(",")]   # "macos=C": the three macOS jobs ended with C
    print(json.dumps({"jobs": [{"name": names[n], "conclusion": c} for k, c in pairs for n in (macos_jobs if k == "macos" else (k,))]}))
elif a[:2] == ["release", "create"]:
    open(a[a.index("--notes-file") + 1]).close()   # the script has changed directory: the path must still resolve
elif a[:2] == ["release", "download"]:
    out, tarball = a[a.index("--dir") + 1], "redlite-1.2.3-macos-arm64.tar.gz"
    for f in (tarball, tarball + ".sha256"):
        shutil.copy(os.path.join("dist", f), out)
    if os.environ.get("FAKE_GH_BAD_DOWNLOAD"):
        with open(os.path.join(out, tarball), "ab") as f:
            f.write(b"x")
'''

FAKE_PACKAGE = f'''#!/bin/bash
set -euo pipefail
if [[ $# -ne 0 ]]; then echo "package_release.sh was given $*" >&2; exit 1; fi   # build never passes --no-build
cd "$(dirname "$0")/.."
mkdir -p .deps/{NAME}/bin dist
if [[ "${{FAKE_MOVE:-}}" == before ]]; then git commit -q --allow-empty -m moved; git push -q origin main; fi
for b in {BINARIES}; do echo x > .deps/{NAME}/bin/$b; done
if [[ -z "${{FAKE_NO_COMMAND:-}}" ]]; then echo x > .deps/{NAME}/bin/redlite; chmod 755 .deps/{NAME}/bin/redlite; fi
printf 'version  %s\\ncommit   %s\\nminos    14.0\\n' "${{FAKE_VERSION:-{V}}}" "${{FAKE_COMMIT:-$(git rev-parse --short HEAD)}}" > .deps/{NAME}/BUILDINFO
if [[ "${{FAKE_MOVE:-}}" == after ]]; then git commit -q --allow-empty -m moved; fi
if [[ -n "${{FAKE_NO_BUILDINFO:-}}" ]]; then rm .deps/{NAME}/BUILDINFO; fi
tar -czf dist/{NAME}.tar.gz -C .deps {NAME}
(cd dist && shasum -a 256 {NAME}.tar.gz > {NAME}.tar.gz.sha256)
exit "${{FAKE_PACKAGE_EXIT:-0}}"
'''

FAKE_VTOOL = r'''#!/bin/sh
m=14.0
case "$2" in */redlite-qwen4-server) m="${FAKE_MINOS:-14.0}";; esac   # only the last binary of the five is wrong
printf '    minos %s\n' "$m"
'''

# macOS mktemp ignores TMPDIR: this one puts every directory where the test can look
FAKE_MKTEMP = '#!/bin/sh\nexec /usr/bin/mktemp -d "$FAKE_TMP/XXXXXX"\n'


class ReleaseScriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.repo, origin, tools = base / "work", base / "origin.git", base / "tools"
        tools.mkdir()
        self.tmp = base / "tmp"
        self.tmp.mkdir()
        for name, text in (("gh", FAKE_GH), ("vtool", FAKE_VTOOL), ("mktemp", FAKE_MKTEMP)):
            (tools / name).write_text(text)
            (tools / name).chmod(0o755)
        self.log = base / "gh.log"
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_LOG": str(self.log), "FAKE_TMP": str(self.tmp),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=self.env)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, env=self.env)
        (self.repo / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "release.sh", self.repo / "scripts" / "release.sh")
        self.write("scripts/package_release.sh", FAKE_PACKAGE)
        self.write("VERSION", V + "\n")
        self.write("pyproject.toml", f'[project]\nversion = "{V}"\n')
        self.write("redlite/__init__.py", f'__version__ = "{V}"\n')
        self.write("CHANGELOG.md", f"# Changelog\n\n## {V} - 2026-01-01\n")
        self.write("README.md", f"tar -xzf {NAME}.tar.gz\n")
        self.write(".gitignore", "dist/\n.deps/\n")
        self.git("remote", "add", "origin", str(origin))
        self.commit_and_push()

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, env=self.env,
                              capture_output=True, text=True).stdout.strip()

    def commit_and_push(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        self.git("push", "-q", "-u", "origin", "main")

    def release(self, *args, cwd=None, **env):
        return subprocess.run(["bash", str(self.repo / "scripts" / "release.sh"), *args],
                              cwd=cwd, env={**self.env, **env}, capture_output=True, text=True)

    def refused(self, message, *args, **env):
        r = self.release(*(args or ("check", V)), **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("release.sh: " + message, r.stderr)
        return r.stderr

    def notes(self):
        self.write(".deps/notes.md", "notes\n")
        return str(self.repo / ".deps" / "notes.md")

    def test_check_passes_on_a_clean_main(self):
        r = self.release("check", V)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"check: OK {V}", r.stdout)
        self.assertIn("--commit " + self.git("rev-parse", "HEAD"), self.log.read_text())

    def test_usage(self):
        for args in ((), ("check",), ("check", "1.2"), ("check", V, "--yes"), ("publish", V)):
            self.assertEqual(self.release(*args).returncode, 2, args)

    def test_refuses_another_branch(self):
        self.git("checkout", "-q", "-b", "topic")
        self.refused("not on main (on topic)")

    def test_refuses_a_dirty_tree(self):
        self.write("VERSION", V + "\n\n")
        self.refused("the tree is not clean")
        self.git("checkout", "-q", "VERSION")
        self.write("redlite/stray.py", "x = 1\n")   # untracked
        self.refused("the tree is not clean")
        self.git("config", "status.showUntrackedFiles", "no")
        self.refused("the tree is not clean")

    def test_refuses_a_checkout_behind_origin(self):
        self.commit_and_push()
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")   # as stale as the checkout: only a fetch can tell
        self.assertIn("is not origin/main", self.refused("HEAD ("))

    def test_refuses_versions_that_disagree(self):
        self.refused("versions disagree: asked 1.2.4", "check", "1.2.4")
        self.write("pyproject.toml", '[project]\nversion = "1.2.4"\n')
        self.commit_and_push()
        self.refused(f"versions disagree: asked {V}, VERSION {V}, pyproject.toml 1.2.4, redlite/__init__.py {V}")
        self.write("pyproject.toml", f'[project]\nversion = "{V}"\n')
        for rel, text in (("VERSION", "1.2.4\n"), ("redlite/__init__.py", '__version__ = "1.2.4"\n')):
            before = (self.repo / rel).read_text()
            self.write(rel, text)
            self.commit_and_push()
            self.refused(f"versions disagree: asked {V}")
            self.write(rel, before)

    def test_refuses_a_missing_changelog_heading(self):
        self.write("CHANGELOG.md", f"# Changelog\n\n## {V}0 - 2026-01-01\n")
        self.commit_and_push()
        self.refused(f'CHANGELOG.md has no "## {V}" heading')
        self.write("CHANGELOG.md", "# Changelog\n\n## 1x2x3 - 2026-01-01\n")   # the dots are not wildcards
        self.commit_and_push()
        self.refused(f'CHANGELOG.md has no "## {V}" heading')

    def test_a_readme_with_another_version_is_refused(self):
        for rel in ("README.md", "docs/INSTALL.md"):
            self.write(rel, f"# Install\n\ntar -xzf {NAME}.tar.gz\ncd redlite-1.2.30-macos-arm64\n")
            self.commit_and_push()
            self.refused(f"{rel}:4 names redlite-1.2.30-macos-arm64, not {V}")
            self.write(rel, f"tar -xzf {NAME}.tar.gz\n")

    def test_a_readme_without_an_install_command_is_refused(self):
        self.write("README.md", "download the tarball of the release page\n")
        self.commit_and_push()
        self.refused(f"no install command names {NAME}")
        self.write("docs/INSTALL.md", f"tar -xzf {NAME}.tar.gz\n")   # where pull request 110 moves them
        self.commit_and_push()
        self.assertEqual(self.release("check", V).returncode, 0)

    def test_tag_on_head_is_accepted_and_elsewhere_refused(self):
        self.git("tag", f"v{V}")
        self.assertEqual(self.release("check", V).returncode, 0)
        self.commit_and_push()
        self.refused(f"tag v{V} exists on another commit")

    def test_refuses_a_tag_that_only_origin_has(self):
        # made in origin, in no branch: the checkout does not have the commit, so only fetch --tags brings the tag
        origin = self.git("remote", "get-url", "origin")
        other = self.git("--git-dir", origin, "commit-tree", "main^{tree}", "-m", "y")
        self.git("--git-dir", origin, "tag", f"v{V}", other)
        self.refused(f"tag v{V} exists on another commit")

    def test_refuses_an_existing_dist_file(self):
        self.write(f"dist/{NAME}.tar.gz", "old")
        self.refused(f"dist/{NAME}.tar.gz already exists")
        self.refused(f"dist/{NAME}.tar.gz already exists", "build", V)
        self.assertEqual((self.repo / "dist" / f"{NAME}.tar.gz").read_text(), "old")

    def test_refuses_without_a_successful_macos_job(self):
        dropped = "linux=success,macos=cancelled"
        self.refused("no successful macOS CI job", FAKE_GH_JOBS=dropped)
        r = self.release("check", V, "--allow-no-macos-ci", FAKE_GH_JOBS=dropped)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("NOTE: no successful macOS CI job", r.stdout)
        for jobs in ("linux=failure,macos=success", ""):
            self.refused("no successful Linux CI job", "check", V, "--allow-no-macos-ci", FAKE_GH_JOBS=jobs)

    def test_a_macos_job_that_failed_is_not_waived(self):
        for flag in (("--allow-no-macos-ci",), ()):
            for jobs in ("macos=failure", "macos=failure,macos=cancelled"):
                err = self.refused("the macOS CI job for ", "check", V, *flag, FAKE_GH_JOBS="linux=success," + jobs)
                self.assertIn(" failed", err)
        self.assertEqual(self.release("check", V, FAKE_GH_JOBS="linux=success,macos=failure,macos=success").returncode, 0)

    def test_the_macos_refusal_and_the_note_name_what_was_found(self):
        for jobs, found in ((",macos=cancelled", "cancelled"), (",macos=", "still running"), ("", "none")):
            jobs = "linux=success" + jobs
            self.assertIn(f"(found: {found})", self.refused("no successful macOS CI job", FAKE_GH_JOBS=jobs))
            r = self.release("check", V, "--allow-no-macos-ci", FAKE_GH_JOBS=jobs)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"(found: {found})", r.stdout)

    def test_one_failed_macos_job_is_refused(self):
        jobs = "linux=success,native=success,sanitize=failure,test=success"
        for flag in ((), ("--allow-no-macos-ci",)):
            self.assertIn("(macOS / sanitize)", self.refused("the macOS CI job for ", "check", V, *flag, FAKE_GH_JOBS=jobs))

    def test_a_missing_macos_job_is_refused(self):
        jobs = "linux=success,native=success,test=success"
        self.assertIn(", macOS / sanitize (found: none)", self.refused("no successful macOS CI job", FAKE_GH_JOBS=jobs))
        r = self.release("check", V, "--allow-no-macos-ci", FAKE_GH_JOBS=jobs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"NOTE: no successful macOS CI job for \w+, macOS / sanitize \(found: none\)")

    def test_a_failure_is_not_waived_behind_a_missing_job(self):
        jobs = "linux=success,native=cancelled,sanitize=failure,test=success"
        err = self.refused("the macOS CI job for ", "check", V, "--allow-no-macos-ci", FAKE_GH_JOBS=jobs)
        self.assertIn("(macOS / sanitize)", err)

    def test_a_rerun_of_one_job_wins(self):
        jobs = "linux=success,native=success,sanitize=failure,sanitize=success,test=success"
        r = self.release("check", V, FAKE_GH_JOBS=jobs)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_refuses_when_origin_or_gh_cannot_be_read(self):
        self.refused("cannot read the CI runs with gh", FAKE_GH_JOBS="error")
        self.git("remote", "set-url", "origin", str(self.repo / "nowhere"))
        self.refused("cannot fetch from origin")

    def test_build_checks_the_tarball(self):
        r = self.release("build", V)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"build: OK dist/{NAME}.tar.gz", r.stdout)
        shutil.rmtree(self.repo / "dist")
        for env, message in (({"FAKE_COMMIT": "deadbee"}, "BUILDINFO names commit deadbee"),
                             ({"FAKE_VERSION": "9.9.9"}, "BUILDINFO says version 9.9.9"),
                             ({"FAKE_MINOS": "15.0"}, "redlite-qwen4-server has minimum macOS 15.0, expected 14.0")):
            self.refused(message, "build", V, **env)
            self.assertEqual(list((self.repo / "dist").iterdir()), [], message)
        self.refused("BUILDINFO says version , expected", "build", V, FAKE_NO_BUILDINFO="1")
        self.assertEqual(self.release("build", V, FAKE_PACKAGE_EXIT="3").returncode, 3)   # the packaging itself fails
        self.assertEqual(list((self.repo / "dist").iterdir()), [])
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_tarball_without_the_redlite_command_is_refused(self):
        self.refused("the tarball has no executable bin/redlite", "build", V, FAKE_NO_COMMAND="1")

    def test_build_refuses_when_head_moves_during_the_build(self):
        for when in ("before", "after"):   # BUILDINFO is written: "before" gives it the new commit
            self.git("push", "-q", "origin", "main")
            proven = self.git("rev-parse", "--short", "HEAD")
            err = self.refused("HEAD moved to ", "build", V, FAKE_MOVE=when)
            self.assertIn(f"the checks were made on {proven}", err)
            self.assertEqual(list((self.repo / "dist").iterdir()), [], when)

    def test_publish_refuses_before_build_and_without_its_notes(self):
        self.refused(f"dist/{NAME}.tar.gz is missing; run build first", "publish", V, "--notes", self.notes())
        r = self.release("publish", V, "--notes", "nowhere.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("release.sh: notes file not found: nowhere.md", r.stderr)

    def test_publish_refuses_an_archive_that_does_not_unpack(self):
        self.write(f"dist/{NAME}.tar.gz", "not a tarball")
        digest = hashlib.sha256(b"not a tarball").hexdigest()
        self.write(f"dist/{NAME}.tar.gz.sha256", f"{digest}  {NAME}.tar.gz\n")
        self.refused(f"dist/{NAME}.tar.gz cannot be unpacked", "publish", V, "--notes", self.notes())

    def test_publish_without_yes_changes_nothing(self):
        self.assertEqual(self.release("build", V).returncode, 0)
        notes = self.notes()
        r = self.release("publish", V, "--notes", notes)
        self.assertEqual(r.returncode, 0, r.stderr)
        # the tag names the commit the checks were made on, not whatever HEAD is by then
        self.assertIn(f"git tag -a v{V} -m Red\\ Lite\\ {V} {self.git('rev-parse', 'HEAD')}\n", r.stdout)
        self.assertIn(f"git push origin v{V}", r.stdout)
        self.assertIn(f"gh release create v{V} dist/{NAME}.tar.gz", r.stdout)
        self.assertIn(f"bottle.yml -f version={V} -f dry_run=false", r.stdout)
        self.assertEqual(r.stdout.splitlines()[-1], "nothing was run: add --yes")
        self.assertEqual(self.git("tag"), "")
        self.assertNotIn("release create", self.log.read_text())
        r = self.release("publish", V, "--notes", notes, "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"refs/tags/v{V}", self.git("ls-remote", "--tags", "origin"))
        self.assertIn(f"release create v{V}", self.log.read_text())
        self.assertIn("--verify-tag", self.log.read_text())
        self.assertEqual(list(self.tmp.iterdir()), [])   # the unpacked and the downloaded copy are removed

    def test_publish_again_with_a_relative_notes_path(self):
        self.assertEqual(self.release("build", V).returncode, 0)
        self.notes()
        for _ in range(2):   # the second run finds the tag on HEAD, as after a failed upload
            r = self.release("publish", V, "--notes", "notes.md", "--yes", cwd=self.repo / ".deps")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.log.read_text().count("release download"), 2)

    def test_publish_checks_the_downloaded_copy(self):
        self.assertEqual(self.release("build", V).returncode, 0)
        r = self.release("publish", V, "--notes", self.notes(), "--yes", FAKE_GH_BAD_DOWNLOAD="1")
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_publish_refuses_a_bad_checksum(self):
        self.assertEqual(self.release("build", V).returncode, 0)
        self.write(f"dist/{NAME}.tar.gz.sha256", f"{'0' * 64}  {NAME}.tar.gz\n")
        self.refused(f"dist/{NAME}.tar.gz.sha256 does not match", "publish", V, "--notes", self.notes(), "--yes")
        self.assertEqual(self.git("tag"), "")

    def test_publish_refuses_a_tarball_of_another_commit(self):
        self.assertEqual(self.release("build", V).returncode, 0)
        self.commit_and_push()
        self.refused("BUILDINFO names commit", "publish", V, "--notes", self.notes(), "--yes")


class PackageCopyTests(unittest.TestCase):
    """The real package_release.sh --no-build in a temporary repository, with stub binaries: what it takes as Python."""
    SKILL = "integrations/claude-code/redlite-worker"
    INIT = f'__version__ = "{V}"\n'
    CLI = f'def main():\n    print("redlite {V}")\n    return 0\n'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, tools = Path(tmp.name) / "work", Path(tmp.name) / "tools"
        # stand-ins, so that the test also runs on Linux
        for path, text in ((tools / "uname", 'if [ "$1" = -m ]; then echo arm64; else echo Darwin; fi'), (tools / "xcrun", "echo clang"),
                           *((self.repo / ".deps/package/build" / b, "exit 0") for b in BINARIES.split())):
            self.write(path, "#!/bin/sh\n" + text + "\n")
            path.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        (self.repo / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "package_release.sh", self.repo / "scripts")
        for rel in ("LICENSE", "NOTICE.md", "redlite/sub/a b.py", self.SKILL + "/SKILL.md"):
            self.write(self.repo / rel, "committed\n")
        # package_release.sh runs the staged bin/redlite --version, so the package has to answer it
        self.write(self.repo / "redlite/__init__.py", self.INIT)
        self.write(self.repo / "redlite/cli.py", self.CLI)
        self.write(self.repo / "VERSION", V + "\n")
        self.write(self.repo / ".gitignore", ".deps/\ndist/\n*.log\n")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def package(self):
        r = subprocess.run(["bash", str(self.repo / "scripts" / "package_release.sh"), "--no-build"],
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def unpacked(self):
        """The tarball in a folder whose name has a space: the path of its bin/redlite."""
        self.package()
        base = self.repo.parent / "a b"
        base.mkdir()
        subprocess.run(["tar", "-xzf", str(self.repo / "dist" / f"{NAME}.tar.gz"), "-C", str(base)], check=True)
        return base / NAME / "bin" / "redlite"

    def test_the_install_page_says_how_to_remove_red_lite(self):
        self.package()
        with tarfile.open(self.repo / "dist" / f"{NAME}.tar.gz") as t:
            text = t.extractfile(f"{NAME}/INSTALL.md").read().decode()
        off, by_hand = text.find("redlite gpu-limit --off"), text.find("sudo rm /Library/LaunchDaemons/")
        self.assertTrue(0 <= off < by_hand, (off, by_hand))
        self.assertIn("launchctl bootout gui/$(id -u)/com.redlite.server", text)   # not the builder's user number

    def packaged(self):
        """The files under python/ in the tarball, with their text."""
        self.package()
        prefix = f"{NAME}/python/"
        with tarfile.open(self.repo / "dist" / f"{NAME}.tar.gz") as t:
            return {m.name[len(prefix):]: t.extractfile(m).read().decode() for m in t if m.isfile() and m.name.startswith(prefix)}

    def test_only_tracked_files_as_they_are_in_the_working_tree(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True, env=self.env)
        self.write(self.repo / "redlite/__init__.py", self.INIT + "# edited\n")
        for rel in ("redlite/run.log", "redlite/.DS_Store", self.SKILL + "/a.log"):   # ignored, untracked, ignored
            self.write(self.repo / rel, "private\n")
        self.assertEqual(self.packaged(), {"redlite/__init__.py": self.INIT + "# edited\n", "redlite/cli.py": self.CLI,
                                           "redlite/sub/a b.py": "committed\n", self.SKILL + "/SKILL.md": "committed\n"})

    def unpacked_launcher(self):
        """bin/redlite of a tarball with the real launcher"""
        shutil.copytree(ROOT / "redlite", self.repo / "redlite", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        init = self.repo / "redlite" / "__init__.py"   # the package and VERSION have to agree
        init.write_text(re.sub(r'(?m)^__version__ = .*$', f'__version__ = "{V}"', init.read_text()))
        return self.unpacked()

    def test_the_tarball_has_a_redlite_command(self):
        from shadow_cwd import run_in_shadow
        command = self.unpacked_launcher()
        link = self.repo.parent / "links" / "redlite"
        link.parent.mkdir()
        link.symlink_to(os.path.relpath(command, link.parent))   # relative: from the link's folder, not the current one
        again = link.parent / "again"
        again.symlink_to(link)                                   # and a link to the link, absolute
        on_path = f"{command.parent}{os.pathsep}{os.environ['PATH']}"
        calls = {"by path": ([str(command), "--version"], {}), "symbolic link": ([str(again), "--version"], {}),
                 "sh -c, on PATH": ("redlite --version", {"PATH": on_path}),
                 "a folder with its own Python files": ([str(command), "--version"], {})}
        for name, (cmd, env) in calls.items():
            with self.subTest(name):
                r, imported = run_in_shadow(cmd, **env)
                self.assertEqual((imported, r.returncode), ([], 0), r.stderr)
                self.assertIn(f"redlite {V}", r.stdout)

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"), "serve wants Apple Silicon")
    def test_the_redlite_command_uses_the_engines_beside_it(self):
        command = self.unpacked_launcher()
        old = self.repo.parent / "old" / "redlite-server"   # an engine of another version, first on PATH
        old.parent.mkdir()
        self.write(old, "#!/bin/sh\n")
        old.chmod(0o755)
        model = old.parent / "a  model.gguf"
        model.write_bytes(b"GGUF" + bytes(64))
        r = subprocess.run([str(command), "serve", str(model), "--native", "--dry-run"], capture_output=True, text=True,
                           env={**os.environ, "PATH": os.pathsep.join([str(old.parent), str(command.parent), os.environ["PATH"]])})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str(command.with_name("redlite-server")), r.stdout)
        self.assertNotIn(str(old), r.stdout)
        self.assertIn(str(model), r.stdout)

    def test_the_redlite_command_wants_python_310(self):
        command = self.unpacked()
        only = self.repo.parent / "only"   # never /usr/bin itself: a Linux runner has a good python3 there
        only.mkdir()
        for tool in ("dirname", "readlink"):
            (only / tool).symlink_to(shutil.which(tool))
        self.write(only / "python3", f"#!{sys.executable}\nimport sys\nsys.version_info = (3, 9, 6)\n"
                                     "exec(sys.argv[sys.argv.index('-c') + 1])\n")
        (only / "python3").chmod(0o755)
        r = subprocess.run([str(command), "--version"], capture_output=True, text=True,
                           env={"PATH": str(only), "REDLITE_PYTHON_DIRS": str(only / "none")})
        self.assertEqual((r.returncode, r.stderr), (1, "redlite needs Python 3.10 or later: brew install python\n"), r.stdout)

    def test_without_git_the_folders_are_copied_whole(self):
        self.write(self.repo / "redlite/more.txt", "x\n")
        self.write(self.repo / "redlite/__pycache__/a.pyc", "x\n")
        self.assertEqual(sorted(self.packaged()), [self.SKILL + "/SKILL.md", "redlite/__init__.py", "redlite/cli.py",
                                                   "redlite/more.txt", "redlite/sub/a b.py"])


class RepositoryVersionTests(unittest.TestCase):
    def test_the_three_versions_agree(self):
        v = (ROOT / "VERSION").read_text().strip()
        self.assertIn(f'\nversion = "{v}"\n', (ROOT / "pyproject.toml").read_text())
        self.assertRegex((ROOT / "redlite" / "__init__.py").read_text(), rf'(?m)^__version__ = "{re.escape(v)}"$')
