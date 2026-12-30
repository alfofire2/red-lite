"""dev86: `redlite delegate` (redlite/worker.py) without a model, a server or pi: the pieces that read and report."""
import contextlib
import errno
import fcntl
import http.server
import io
import json
import os
import shutil
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from redlite import worker
from redlite.cli import build_parser
from quick_http import QuickHTTPServer


def event(kind, **kw):
    return json.dumps({"type": kind, **kw})


def assistant(*parts, output=10):
    return event("message_end", message={"role": "assistant", "content": list(parts),
                                         "usage": {"input": 100, "output": output, "cacheRead": 50}})


REPORT_BASE = {"ok": True, "exit": 0, "changed": [], "wall_s": 1, "turns": 1, "tool_calls": 0, "tool_errors": 0,
               "pi_output_tokens": 1, "thinking_chars": 0, "session": "", "stopped": "", "logs": ["/s/run.jsonl"]}


def git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                   capture_output=True)


class WorkerTests(unittest.TestCase):
    def test_repeats_counts_the_most_frequent_run(self):
        self.assertEqual(worker.repeats("too short"), 0)
        self.assertEqual(worker.repeats(" ".join(f"w{i}" for i in range(40))), 1)
        loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
        self.assertGreaterEqual(worker.repeats("start of the reasoning " + loop * 7), 6)

    def test_a_loop_is_one_passage_back_to_back_not_an_idiom_that_comes_back(self):
        loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
        self.assertTrue(worker.looping("start of the reasoning " + loop * 30))
        self.assertFalse(worker.looping("start of the reasoning " + loop * 4))
        passage = "".join(f"point {i} of the plan needs a look at file {i * 7} before I go on. " for i in range(12))
        self.assertTrue(worker.looping("start of the reasoning " + passage * 7))
        self.assertFalse(worker.looping("start of the reasoning " + passage * 4))   # long enough, too few copies
        self.assertTrue(worker.looping("so " + "no " * 800))
        counted = "".join(f"attempt {i}: the parser still fails on the third line of the fixture, so try it again. "
                          for i in range(30))
        self.assertTrue(worker.looping(counted))
        # the stop this replaces: a model that drafts code in its reasoning writes the same guard in every branch
        idiom = 'if len(p) != 3: return "ERR args" try: q = int(p[2]) except ValueError: return "ERR parse" '
        draft = "".join(f"branch {i} of the command table takes its own {i * 7} arguments and returns case {i} here. "
                        + idiom + f"then it calls handler number {i} and formats the answer as the old code did. "
                        for i in range(9))
        self.assertGreaterEqual(worker.repeats(draft), 6)
        self.assertGreater(len(draft), worker.LOOP_CHARS)
        self.assertFalse(worker.looping(draft))
        self.assertFalse(worker.looping("too short"))
        self.assertFalse(worker.looping(" ".join(f"w{i}" for i in range(4000))))

    def test_a_drafted_grid_is_not_a_loop_wherever_the_check_falls(self):
        before = "".join(f"Step {i}: I place piece {i * 7} and look at row {i * 3} of the board again. " for i in range(30))
        for n in (16, 9):
            grid = "The board starts as:\n" + "\n".join("[" + ", ".join(["0"] * n) + "]," for _ in range(n)) + "\n"
            self.assertFalse(worker.looping(grid), n)
            text = before + grid + "Now I write the code that moves the pieces.\n"
            for end in range(len(before), len(text) + 1, 7):
                self.assertFalse(worker.looping(text[:end]), (n, end))

    def test_a_loop_in_text_without_spaces_is_found(self):
        for loop in ("\u7b49\u4e00\u4e0b\uff0c\u6211\u518d\u68c0\u67e5\u4e00\u904d\u8fd9\u4e2a\u51fd\u6570\uff0c\u5b83\u53ef\u80fd\u662f\u9519\u7684\u3002",
                     "\u7b49\u4e00\u4e0b\uff0c\u6211\u518d\u68c0\u67e5\u4e00\u904d parser \u8fd9\u4e2a\u51fd\u6570\u3002"):
            self.assertTrue(worker.looping((loop * 2000)[:20000]))
            self.assertTrue(worker.looping("start " + loop * 150))
            self.assertFalse(worker.looping("start " + loop * 5))
        honest = "".join(chr(0x4e00 + i * 7919 % 20000) for i in range(6000))   # no two alike
        self.assertFalse(worker.looping(honest))

    def test_a_refrain_in_a_long_text_is_not_a_loop(self):
        refrain = "So this case is covered, and I go on with the next one on the list of the task. "
        text = "".join(f"Case {i}: input {i * 13} goes to branch {i % 5}, which returns {i * i} after {i + 2} steps because "
                       f"table {i * 3} holds row {i * 11}. " + refrain for i in range(120))
        self.assertGreater(worker.repeats(text), 100)
        for end in range(2000, len(text), 501):
            self.assertFalse(worker.looping(text[:end][-20000:]), end)

    def test_a_loop_is_found_at_the_first_or_second_check(self):
        loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
        honest = " ".join(f"w{i}" for i in range(3000))
        for into in range(0, 2000, 250):   # how far into the 2000 characters between two checks the loop began
            text = honest[:4000 + into] + " " + loop * 60
            self.assertTrue(any(worker.looping(text[:end]) for end in (6000, 8000)), into)

    def test_events_are_summed_and_the_last_text_is_the_report(self):
        text = "\n".join([
            "not json",
            event("message_end", message={"role": "user", "content": [{"type": "text", "text": "task"}]}),
            assistant({"type": "thinking", "thinking": "plan " * 30}, {"type": "toolCall", "name": "bash"}),
            event("tool_execution_end", toolName="bash", isError=False),
            event("tool_execution_end", toolName="edit", isError=True),
            assistant({"type": "text", "text": "first note"}),
            assistant({"type": "text", "text": "Done: fixed it."}, output=7),
        ])
        r = worker.read_pi_events(text)
        self.assertEqual((r["turns"], r["tool_calls"], r["tool_errors"]), (3, 2, 1))
        self.assertEqual(r["final"], "Done: fixed it.")
        self.assertEqual(r["pi_output_tokens"], 27)
        self.assertEqual(r["thinking_chars"], 150)
        self.assertIn("first note", r["answer"])

    def test_changed_files_with_and_without_git(self):
        with tempfile.TemporaryDirectory() as d:
            cwd = Path(d)
            (cwd / "a.py").write_text("1\n")
            (cwd / "gone.py").write_text("x\n")
            before_git, before = worker.git_changes(cwd), worker.snapshot(cwd)
            self.assertIsNone(before_git)
            (cwd / "a.py").write_text("22\n")
            (cwd / "sub").mkdir()
            (cwd / "sub" / "b.py").write_text("3\n")
            (cwd / "gone.py").unlink()
            self.assertEqual(worker.changed_files(cwd, before_git, before), [" D gone.py", " M a.py", "?? sub/b.py"])
        with tempfile.TemporaryDirectory() as d:
            cwd = Path(d)
            subprocess.run(["git", "init", "-q", str(cwd)], check=True)
            (cwd / "old.py").write_text("already untracked\n")
            before_git, before = worker.git_changes(cwd), worker.snapshot(cwd)
            (cwd / "new.py").write_text("1\n")
            # what was dirty before the run is not the model's doing
            self.assertEqual(worker.changed_files(cwd, before_git, before), ["?? new.py"])

    def test_changed_files_includes_a_file_that_was_dirty_before(self):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            (top / "sub").mkdir()
            git(top, "init", "-q")
            names = ("a.py", "b.py", "sub/c.py", "sub/d.py")
            for n in names:
                (top / n).write_text("1\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "one")
            for n in names:
                (top / n).write_text("22\n")
            (top / "my file.py").write_text("u\n")
            before_git, before, head = worker.file_state(top / "sub")
            (top / "a.py").write_text("333\n")
            (top / "sub" / "c.py").write_text("1\n")       # reverted to HEAD
            (top / "sub" / "d.py").unlink()
            (top / "my file.py").write_text("uu\n")
            (top / "new.py").write_text("n\n")
            self.assertEqual(worker.changed_files(top / "sub", before_git, before, head),
                             [" D sub/d.py", " M a.py", " M sub/c.py", "?? my file.py", "?? new.py"])

    def test_changed_files_includes_what_the_worker_committed(self):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            git(top, "init", "-q")
            (top / "a.py").write_text("1\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "one")
            before_git, before, head = worker.file_state(top)
            (top / "a.py").write_text("22\n")
            (top / "n.py").write_text("n\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "two")
            self.assertEqual(worker.changed_files(top, before_git, before, head), ["A  n.py", "M  a.py"])
        with tempfile.TemporaryDirectory() as d:        # no commit yet
            top = Path(d)
            git(top, "init", "-q")
            before_git, before, head = worker.file_state(top)
            self.assertEqual(head, worker.EMPTY_TREE)
            (top / "n.py").write_text("n\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "one")
            self.assertEqual(worker.changed_files(top, before_git, before, head), ["A  n.py"])
        self.assertIn("HEAD moved during the run: aaaaaaa..bbbbbbb",
                      worker.format_report({**REPORT_BASE, "final": "f", "commits": "aaaaaaa..bbbbbbb"}))

    def test_a_git_status_that_fails_after_the_run_lists_no_false_changes(self):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            git(top, "init", "-q")
            (top / "a.py").write_text("1\n")
            (top / "b.py").write_text("1\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "one")
            (top / "a.py").write_text("22\n")
            before_git, before, head = worker.file_state(top)
            shutil.rmtree(top / ".git")
            self.assertEqual(worker.changed_files(top, before_git, before, head),
                             ["(file list unavailable: git status failed after the run)"])

    def test_delegate_reports_files_commits_and_commands_from_a_subdirectory(self):
        pi = ("#!/usr/bin/env python3\n"
              "import json, subprocess\n"
              "open('c.py', 'w').write('333\\n')\n"                     # dirty before the call, written again
              "open('n.py', 'w').write('n\\n')\n"
              "git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']\n"
              "subprocess.run(git + ['add', 'n.py'], check=True)\n"
              "subprocess.run(git + ['commit', '-qm', 'two'], check=True)\n"
              "def say(**e): print(json.dumps(e), flush=True)\n"
              "say(type='tool_execution_start', toolCallId='1', toolName='bash', args={'command': 'make'})\n"
              "say(type='tool_execution_end', toolCallId='1', toolName='bash', isError=False, result={'content': []})\n"
              "say(type='message_end', message={'role': 'assistant', 'content': [{'type': 'text', 'text': 'done'}]})\n")
        with tempfile.TemporaryDirectory() as d:
            bin_dir, top = Path(d) / "bin", Path(d) / "work"
            bin_dir.mkdir()
            (top / "sub").mkdir(parents=True)
            (bin_dir / "pi").write_text(pi)
            (bin_dir / "pi").chmod(0o755)
            git(top, "init", "-q")
            (top / "sub" / "c.py").write_text("1\n")
            git(top, "add", "-A")
            git(top, "commit", "-qm", "one")
            (top / "sub" / "c.py").write_text("22\n")
            with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                    mock.patch.object(worker, "server_ok", return_value=True):
                r = worker.delegate("task", top / "sub", port=8099, timeout=60, log_dir=Path(d) / "logs")
        self.assertEqual(r["changed"], [" M sub/c.py", "A  sub/n.py"])
        self.assertRegex(r["commits"], r"^[0-9a-f]{7}\.\.[0-9a-f]{7}$")
        self.assertEqual((r["closed"], r["commands"]), (True, [{"command": "make", "status": "ok"}]))

    def test_bash_arguments_that_are_not_an_object_do_not_lose_the_report(self):
        for args in ("ls", ["ls"], None):
            r = worker.read_pi_events(event("tool_execution_start", toolCallId="1", toolName="bash", args=args))
            self.assertEqual(r["commands"], [{"command": "", "status": "did not finish"}])

    def test_the_report_is_capped_and_points_at_the_log(self):
        text = worker.format_report({**REPORT_BASE, "final": "A" * 1400 + "B" * 3000 + "C" * 600})
        self.assertIn("A" * 1400 + "\n[... 3000 characters left out", text)
        self.assertIn("in /s/run.jsonl ...]\n" + "C" * 600, text)
        self.assertNotIn("BB", text)
        self.assertIn("A" * 2000, worker.format_report({**REPORT_BASE, "final": "A" * 2000}))

    def test_a_run_without_a_closing_message_is_marked(self):
        narrate = assistant({"type": "text", "text": "Now I run the tests."}, {"type": "toolCall", "name": "bash"})
        r = worker.read_pi_events(narrate)
        self.assertEqual((r["closed"], r["final"]), (False, "Now I run the tests."))
        text = worker.format_report({**REPORT_BASE, "final": r["final"], "closed": False})
        self.assertIn("(no closing report: the run ended without a final message", text)
        self.assertIn("Now I run the tests.", text)
        self.assertIn("the model wrote no text", worker.format_report({**REPORT_BASE, "final": "", "closed": False}))
        self.assertTrue(worker.read_pi_events(narrate + "\n" + assistant({"type": "text", "text": "Done."}))["closed"])
        self.assertFalse(worker.read_pi_events(assistant({"type": "thinking", "thinking": "hm"}))["closed"])

    def test_the_last_commands_are_listed_with_their_exit_status(self):
        def start(i, c):
            return event("tool_execution_start", toolCallId=i, toolName="bash", args={"command": c})

        def end(i, t, bad):
            return event("tool_execution_end", toolCallId=i, toolName="bash", isError=bad,
                         result={"content": [{"type": "text", "text": t}]})

        r = worker.read_pi_events("\n".join([
            start("1", "a"), end("1", "fine", False), start("2", "python3 t.py\necho"),
            end("2", "boom\n\nCommand exited with code 1", True), start("3", "x"), end("3", "aborted", True),
            start("4", "sleep 999")]))
        self.assertEqual(r["commands"], [{"command": "a", "status": "ok"},
                                         {"command": "python3 t.py echo", "status": "exit 1"},
                                         {"command": "x", "status": "failed"},
                                         {"command": "sleep 999", "status": "did not finish"}])
        many = [x for i in range(7) for x in (start(str(i), f"c{i}"), end(str(i), "", False))]
        self.assertEqual([c["command"] for c in worker.read_pi_events("\n".join(many))["commands"]],
                         ["c2", "c3", "c4", "c5", "c6"])
        self.assertIn("- exit 1: python3 t.py echo",
                      worker.format_report({**REPORT_BASE, "final": "f", "commands": r["commands"]}))
        self.assertIn("(the worker ran no command)",
                      worker.format_report({**REPORT_BASE, "final": "f", "commands": []}))

    def test_a_fix_round_brings_its_own_commands(self):
        first = {"ok": True, "exit": 0, "final": "did it", "changed": [], "wall_s": 1, "closed": False,
                 "commands": [{"command": "a", "status": "ok"}]}
        review = {"ok": True, "final": "1. a.py: wrong", "changed": [], "wall_s": 1}
        fix = {"ok": True, "exit": 0, "final": "fixed", "changed": [], "wall_s": 1, "closed": True,
               "commands": [{"command": "b", "status": "exit 1"}]}
        with mock.patch.object(worker, "delegate", side_effect=[first, review, fix]):
            r = worker.delegate_reviewed("task", Path("."), rounds=1)
        self.assertEqual((r["closed"], r["commands"]), (fix["closed"], fix["commands"]))

    def test_a_review_that_did_not_finish_is_not_shown_as_a_verdict(self):
        half = {"ok": False, "final": "Let me run the tests first.", "changed": [], "wall_s": 1}
        for review, reason in (({**half, "exit": 125, "stopped": "loop", "error": ""}, "loop"),
                               ({**half, "exit": 124, "stopped": "timeout", "error": ""}, "timeout"),
                               ({**half, "exit": 123, "stopped": "answer cut", "error": ""}, "answer cut"),
                               ({**half, "exit": 1, "stopped": "", "error": "the model request\nfailed: 500"},
                                "the model request failed: 500"),
                               ({**half, "exit": 7, "stopped": "", "error": ""}, "pi exit 7"),
                               ({"ok": False, "error": "no Qwen4 server on port 1"}, "no Qwen4 server on port 1")):
            with self.subTest(reason=reason), \
                    mock.patch.object(worker, "delegate", side_effect=[{**REPORT_BASE, "final": "did it"}, review]):
                r = worker.delegate_reviewed("task", Path("."), rounds=1)
                text = worker.format_report(r)
                self.assertEqual((r["ok"], r["exit"], r["reviews"][0]["ok"]), (True, 0, False))
                self.assertTrue(text.startswith("DELEGATE DONE"))
                self.assertIn("## Review 1 (a second conversation of the same model)\n(the review did not finish: "
                              f"{reason}; the work is NOT reviewed; its last text follows)\n"
                              + (review.get("final") or "(no verdict)"), text)
        with mock.patch.object(worker, "delegate", side_effect=[{**REPORT_BASE, "final": "did it"},
                                                                {**REPORT_BASE, "final": "LGTM"}]):
            text = worker.format_report(worker.delegate_reviewed("task", Path("."), rounds=1))
        self.assertIn("same model)\nLGTM", text)
        self.assertNotIn("did not finish", text)

    def test_the_skill_asks_for_quiet_and_no_sleep_polling(self):
        skill = (Path(worker.__file__).resolve().parents[1]
                 / "integrations/claude-code/redlite-worker/SKILL.md").read_text()
        skill = " ".join(skill.split())                                   # the file wraps its lines
        self.assertIn("--session NAME --quiet --task-file -", skill)
        self.assertIn("Do not poll it with `sleep`", skill)
        self.assertIn("fix that point", skill)
        self.assertIn("(the review did not finish: ", skill)   # the line format_report writes

    def test_pi_command(self):
        cmd = worker.pi_command("qwen4-35b-a3b", "do it", "high", None, None, True)
        self.assertEqual(cmd[-2:], ["-p", "do it"])
        self.assertIn("--no-session", cmd)
        self.assertNotIn("--no-context-files", cmd)
        self.assertEqual(cmd[cmd.index("--thinking") + 1], "high")
        cmd = worker.pi_command("m", "t", None, ("/s", "fix1"), "extra", False)
        self.assertNotIn("--thinking", cmd)
        self.assertEqual(cmd[cmd.index("--session-id") + 1], "fix1")
        self.assertIn("--no-context-files", cmd)

    def test_a_prompt_that_looks_like_an_option_or_a_file_reaches_pi_as_text(self):
        for prompt in ("- a", "--dry-run x", "@a.py x"):
            with self.subTest(prompt=prompt):
                last = worker.pi_command("m", prompt, None, None, None, True)[-1]
                self.assertNotIn(last[0], "-@")
                self.assertEqual(last.lstrip(), prompt)
        self.assertEqual(worker.pi_command("m", "fix - and @a.py", None, None, None, True)[-1], "fix - and @a.py")

    def test_report_text(self):
        base = {"ok": True, "exit": 0, "final": "All tests pass.", "changed": [" M a.py"], "wall_s": 6.7, "turns": 5,
                "tool_calls": 4, "tool_errors": 0, "pi_output_tokens": 517, "thinking_chars": 45, "session": "", "stopped": ""}
        text = worker.format_report(base)
        self.assertTrue(text.startswith("DELEGATE DONE"))
        self.assertIn(" M a.py", text)
        self.assertIn("All tests pass.", text)
        self.assertIn("looping", worker.format_report({**base, "ok": False, "exit": 125, "stopped": "loop"}))
        self.assertIn("time limit", worker.format_report({**base, "ok": False, "exit": 124, "stopped": "timeout"}))
        self.assertIn("--session s1", worker.format_report({**base, "session": "s1"}))
        self.assertTrue(worker.format_report({"ok": False, "error": "no server"}).startswith("DELEGATE FAILED: no server"))
        stopped = {**base, "ok": False, "exit": 124, "stopped": "timeout"}
        self.assertIn(" M a.py\nThe worker's write and edit tools changed no file (changes made by shell commands are "
                      "not seen).\n", worker.format_report({**stopped, "last_write": None}))
        wrote = {"path": "port.c", "at_s": 181.2, "run_s": 1200.3}
        self.assertIn(" M a.py\nThe last write or edit was port.c, 181 s into a run of 1200 s: none in the last 1019 s "
                      "(changes made by shell commands are not seen).\n",
                      worker.format_report({**stopped, "last_write": wrote}))
        for other in (stopped, {**base, "last_write": wrote}, {**stopped, "stopped": "loop", "last_write": wrote}):
            self.assertNotIn("write", worker.format_report(other))

    def test_the_help_lists_the_exit_codes_of_an_interruption(self):
        from redlite.cli import DELEGATE_EPILOG
        self.assertIn("129, 130, 143  interrupted (SIGHUP, Ctrl-C, SIGTERM)", DELEGATE_EPILOG)

    def test_a_wrong_option_exits_2_and_the_help_says_so(self):
        from redlite import cli
        self.assertIn("\n  2    a wrong option, a key or task file that is not there, a skill folder or MCP file that "
                      "cannot be used, an\n       unknown build to start: nothing started, the reason on stderr, no "
                      "report\n", cli.DELEGATE_EPILOG)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                mock.patch.object(worker, "delegate", side_effect=AssertionError("started")), \
                self.assertRaises(SystemExit) as stop:
            cli.main(["delegate", "--no-start", "--port", "1", "--api-key-file", "/no/such/key", "x"])
        self.assertEqual((stop.exception.code, out.getvalue()), (2, ""))
        self.assertEqual(err.getvalue().count("\n"), 1, err.getvalue())

    def test_cli_arguments(self):
        args = build_parser().parse_args(["delegate", "--cwd", "/tmp/x", "--session", "s", "fix", "the", "bug"])
        self.assertEqual((args.task, args.thinking, args.port, args.session), (["fix", "the", "bug"], "high", 8080, "s"))
        self.assertIsNone(args.tool_timeout)   # no option: delegate takes it from the time left
        self.assertEqual(build_parser().parse_args(["delegate", "--tool-timeout", "0", "x"]).tool_timeout, 0)

    def run_fake_pi(self, ends_after_kill: bool):
        """A fake pi: starts a tool call whose command (`sleep 1000`, in a group of its own as pi does) never returns,
        and ends the call only when the command dies, or never."""
        body = f"""
import json, subprocess, sys, time
def say(**e): print(json.dumps(e), flush=True)
say(type="tool_execution_start", toolCallId="c1", toolName="bash", args={{"command": "sleep 1000"}})
child = subprocess.Popen(["sleep", "1000"], start_new_session=True)
child.wait()
if not {ends_after_kill}:
    time.sleep(1000)
say(type="tool_execution_end", toolCallId="c1", toolName="bash", isError=True)
say(type="message_end", message={{"role": "assistant", "content": [{{"type": "text", "text": "it hung, moved on"}}]}})
"""
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "pi.py"
            fake.write_text(body)
            lines = []
            t0 = time.monotonic()
            out = worker.run_pi([sys.executable, str(fake)], Path(d), d, timeout=60, progress=lines.append,
                                tool_timeout=0.5, grace=1.0)
            return out, time.monotonic() - t0, lines

    def test_a_hung_tool_call_is_killed_and_the_run_goes_on(self):
        (text, rc, reason, killed), elapsed, lines = self.run_fake_pi(ends_after_kill=True)
        self.assertEqual((rc, killed), (0, 1))
        self.assertEqual(worker.read_pi_events(text)["final"], "it hung, moved on")
        self.assertTrue(any("killed" in line for line in lines))
        self.assertLess(elapsed, 10)

    def test_a_tool_call_that_survives_the_kill_stops_the_run(self):
        (text, rc, reason, killed), elapsed, _ = self.run_fake_pi(ends_after_kill=False)
        self.assertEqual((rc, reason, killed), (126, "tool call hung", 1))
        self.assertLess(elapsed, 10)
        base = {"ok": False, "exit": 126, "stopped": reason, "final": "", "changed": [], "wall_s": 2, "turns": 0,
                "tool_calls": 0, "tool_errors": 0, "pi_output_tokens": 0, "thinking_chars": 0, "tool_timeouts": 1}
        text = worker.format_report(base)
        self.assertIn("tool call hung", text)
        self.assertIn("1 tool call(s) killed", text)

    def test_a_looping_run_is_started_again_and_its_events_are_kept(self):
        fake = '''#!/usr/bin/env python3
import json, os, sys, time
with open("argv.txt", "a") as f:
    f.write(" ".join(sys.argv[1:]).replace("\\n", " ") + "\\n")
def out(**e):
    print(json.dumps(e), flush=True)
if not os.path.exists("second"):
    open("second", "w").close()
    out(type="message_start")
    loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
    for _ in range(60):
        out(type="message_update", assistantMessageEvent={"type": "thinking_delta", "delta": loop})
    time.sleep(60)
else:
    open("result.txt", "w").write("done")
    out(type="message_end", message={"role": "assistant", "content": [{"type": "text", "text": "done on the second try"}],
                                     "usage": {"input": 7, "output": 5, "cacheRead": 0}})
'''
        with tempfile.TemporaryDirectory() as d:
            bin_dir, work, logs = Path(d) / "bin", Path(d) / "work", Path(d) / "logs"
            bin_dir.mkdir(), work.mkdir()
            (bin_dir / "pi").write_text(fake)
            (bin_dir / "pi").chmod(0o755)
            lines = []
            with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                    mock.patch.object(worker, "server_ok", return_value=True):
                kw = dict(port=1, start_server=False, timeout=120, log_dir=logs, progress=lines.append)
                r = worker.delegate("write result.txt", work, retries=1, **kw)
                (work / "second").unlink()
                alone = worker.delegate("write result.txt", work, **kw)    # retries defaults to 0: the stop is reported
            argv = (work / "argv.txt").read_text().splitlines()
            self.assertEqual((r["ok"], r["exit"], r["retried"], r["final"]), (True, 0, ["loop"], "done on the second try"))
            self.assertEqual((r["turns"], r["pi_output_tokens"], len(r["logs"])), (1, 5, 2))
            self.assertIn("thinking_delta", Path(r["logs"][0]).read_text())
            self.assertTrue(any(c.endswith("result.txt") for c in r["changed"]))
            self.assertNotIn("previous attempt", argv[0])
            self.assertIn("previous attempt at this task", argv[1])
            self.assertIn("write result.txt", argv[1])
            self.assertTrue(any("starting again (1 of 1)" in line for line in lines))
            self.assertIn("started again 1 time(s) after a stop (loop)", worker.format_report(r))
            self.assertEqual((alone["ok"], alone["exit"], alone["stopped"], alone["retried"]), (False, 125, "loop", []))
            self.assertEqual(len(list(logs.glob("*.jsonl"))), 3)

    def test_an_answer_cut_at_the_output_limit_is_a_stop_and_is_started_again(self):
        fake = '''#!/usr/bin/env python3
import json, os, sys
with open("argv.txt", "a") as f:
    f.write(" ".join(sys.argv[1:]).replace("\\n", " ") + "\\n")
first = not os.path.exists("second")
open("second", "w").close()
text = "Now I write the file.<tool_call>\\n<function=write>" if first else "written in two steps"
if not first:
    open("result.txt", "w").write("done")
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "stopReason": "length" if first else "stop",
                  "content": [{"type": "text", "text": text}], "usage": {"input": 7, "output": 32768 if first else 5}}}), flush=True)
'''
        with tempfile.TemporaryDirectory() as d:
            bin_dir, work = Path(d) / "bin", Path(d) / "work"
            bin_dir.mkdir(), work.mkdir()
            (bin_dir / "pi").write_text(fake)
            (bin_dir / "pi").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                    mock.patch.object(worker, "server_ok", return_value=True):
                kw = dict(port=1, start_server=False, timeout=120, log_dir=Path(d) / "logs")
                r = worker.delegate("write result.txt", work, retries=1, **kw)
                (work / "second").unlink()
                alone = worker.delegate("write result.txt", work, **kw)
            argv = (work / "argv.txt").read_text().splitlines()
            self.assertEqual((r["ok"], r["exit"], r["retried"], r["final"]), (True, 0, ["answer cut"], "written in two steps"))
            self.assertIn("reached the output limit", argv[1])
            self.assertNotIn("cut", r)
            self.assertEqual((alone["ok"], alone["exit"], alone["stopped"]), (False, 123, "answer cut"))
            self.assertTrue(worker.format_report(alone).startswith("DELEGATE STOPPED: the model's answer was cut"))
            long_cut = worker.format_report({**alone, "final": "x" * 5000 + "the end"})
            self.assertIn("(the cut answer, 5007 characters; its end:)", long_cut)
            self.assertLess(len(long_cut), 1500)

    def test_a_missing_cwd_fails_before_any_server_is_probed_or_started(self):
        from redlite import cli
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker.shutil, "which", return_value="/x/pi"), \
                mock.patch.object(worker, "foreign_server", return_value=None) as probe, \
                mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(worker, "ensure_server", return_value=False) as ensure:
            missing = Path(d) / "typo"
            r = worker.delegate("task", missing, port=1)
            self.assertEqual(r, {"ok": False, "error": f"--cwd {missing}: not a directory"})
            for flags in ([], ["--json"], ["--review", "1"]):
                with self.subTest(flags=flags), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(cli.main(["delegate", "--port", "1", "--cwd", str(missing), *flags, "x"]), 1)
                if flags == ["--json"]:
                    self.assertEqual(json.loads(out.getvalue()), r)
                else:
                    self.assertEqual(out.getvalue(), f"DELEGATE FAILED: {r['error']}\n")
            ensure.assert_not_called()
            probe.assert_not_called()

    def test_no_server_and_no_start_is_a_clear_failure(self):
        with tempfile.TemporaryDirectory() as d:
            r = worker.delegate("task", Path(d), port=1, start_server=False)
        self.assertFalse(r["ok"])
        self.assertTrue("pi coding agent" in r["error"] or "no Qwen4 server" in r["error"])


FAKE_PI = """#!/usr/bin/env python3
import json
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "done"}],
                                                       "usage": {"input": 1, "output": 1, "cacheRead": 0}}}), flush=True)
"""

FAKE_PI_REFUSED = """#!/usr/bin/env python3
import json
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "error",
                                                       "errorMessage": "401: invalid API key"}}), flush=True)
"""


class PrivateStateTests(unittest.TestCase):
    """What delegate keeps quotes tasks, source files and command output: no other account of the Mac reads it."""

    def run_in(self, d: str, **kw) -> Path:
        """One run with the fake pi and a state folder that is there already, open to everybody; returns that folder."""
        bin_dir, work, state = Path(d) / "bin", Path(d) / "work", Path(d) / "state"
        for folder in (bin_dir, work, state):
            folder.mkdir()
        self.assertEqual(state.stat().st_mode & 0o777, 0o755)
        (bin_dir / "pi").write_text(FAKE_PI)
        (bin_dir / "pi").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch.object(worker, "STATE_DIR", state), mock.patch.object(worker, "foreign_server", return_value=None), \
                mock.patch.object(worker, "server_ok", return_value=True):
            r = worker.delegate("task", work, port=8099, timeout=60, **kw)
        self.assertTrue(r["ok"], r)
        self.log = Path(r["logs"][0])
        return state

    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))

    def test_the_state_folder_is_closed_before_logs_and_sessions_are_written(self):
        with tempfile.TemporaryDirectory() as d:
            state = self.run_in(d)
            self.assertEqual(self.log.parent, state / "delegate-logs")
            self.assertEqual(state.stat().st_mode & 0o077, 0)
        with tempfile.TemporaryDirectory() as d:
            state = self.run_in(d, session="s", log_dir=Path(d) / "logs")
            self.assertTrue((state / "delegate-sessions").is_dir())
            self.assertEqual(state.stat().st_mode & 0o077, 0)

    def test_a_log_in_a_folder_the_caller_names_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            logs = Path(d) / "logs"
            logs.mkdir()
            self.run_in(d, log_dir=logs)
            self.assertEqual(self.log.parent, logs)
            self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
            self.assertEqual(logs.stat().st_mode & 0o777, 0o755)   # the caller's folder is left as it is

    def test_the_state_folder_is_closed_before_the_server_log_is_written(self):
        for there in (True, False):
            with self.subTest(there=there), tempfile.TemporaryDirectory() as d:
                state = Path(d) / "state"
                if there:
                    state.mkdir()
                modes = []

                def popen(*a, **k):
                    modes.append(state.stat().st_mode & 0o777)
                    return mock.Mock(poll=lambda: None)

                with mock.patch.object(worker, "STATE_DIR", state), \
                        mock.patch.object(worker, "server_ok", side_effect=[False, False, True]), \
                        mock.patch.object(worker.subprocess, "Popen", side_effect=popen), \
                        mock.patch("redlite.service.serves", return_value=False), \
                        mock.patch("redlite.service.port_busy", return_value=None), \
                        mock.patch("sys.stderr", new_callable=io.StringIO):
                    self.assertTrue(worker.ensure_server(8099, 1024))
                self.assertEqual(modes, [0o700])

    def test_a_state_folder_of_another_owner_does_not_lose_the_report(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker.os, "chmod", side_effect=PermissionError(1, "no")), \
                mock.patch.object(worker, "STATE_DIR", Path(d)), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertTrue(Path(worker.save_log("x")).is_file())
        self.assertIn(f"{d} may be readable by other users", err.getvalue())


class RefusedRequestTests(unittest.TestCase):
    """pi exits 0 when the server refuses the request (a key it was not given, a server error): not a DONE."""

    def test_a_refused_request_is_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            bin_dir, work = Path(d) / "bin", Path(d) / "work"
            bin_dir.mkdir(), work.mkdir()
            (bin_dir / "pi").write_text(FAKE_PI_REFUSED)
            (bin_dir / "pi").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                    mock.patch.object(worker, "server_ok", return_value=True):
                r = worker.delegate("task", work, port=8099, timeout=60, log_dir=Path(d) / "logs")
        self.assertEqual((r["ok"], r["exit"]), (False, 1))
        text = worker.format_report(r)
        self.assertTrue(text.startswith("DELEGATE FAILED: the model request failed: 401"), text)
        self.assertIn("--api-key-file", text)

    def test_an_error_pi_recovered_from_is_not_a_failure(self):
        refused = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "error"}})
        fine = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}})
        self.assertEqual(worker.read_pi_events(refused)["model_error"], "the request failed")
        self.assertEqual(worker.read_pi_events(refused + "\n" + fine)["model_error"], "")



class StartedServerTests(unittest.TestCase):
    """The server `redlite delegate` starts by itself: its command line, checked without starting anything."""

    def test_server_command(self):
        base = [sys.executable, "-I", "-c", worker.LAUNCH, str(Path(worker.__file__).resolve().parents[1]), "serve", "--qwen4"]
        self.assertEqual(worker.server_command(8080, 131072), base + ["--port", "8080", "--context", "131072"])
        self.assertEqual(worker.server_command(8090, None, "/m/ISTA.gguf", 600),
                         base + ["/m/ISTA.gguf", "--port", "8090", "--idle-unload", "600"])

    def delegate_with_fake_server(self, exits: bool = False, **kw):
        started = []
        real_popen = subprocess.Popen

        def popen(cmd, *a, **k):
            if "serve" not in cmd:
                return real_popen(cmd, *a, **k)    # the fake pi
            started.append(cmd)
            return mock.Mock(poll=lambda: 3 if exits else None, returncode=3)

        with tempfile.TemporaryDirectory() as d:
            bin_dir, work = Path(d) / "bin", Path(d) / "work"
            bin_dir.mkdir(), work.mkdir()
            (bin_dir / "pi").write_text(FAKE_PI)
            (bin_dir / "pi").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), \
                    mock.patch.object(worker, "STATE_DIR", Path(d) / "state"), \
                    mock.patch.object(worker, "server_ok", side_effect=lambda port, host="127.0.0.1": bool(started) and not exits), \
                    mock.patch.object(worker.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(worker.time, "sleep"), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                r = worker.delegate("task", work, port=8099, timeout=60, log_dir=Path(d) / "logs", **kw)
        return r, started, err.getvalue()

    def test_build_and_idle_unload_reach_the_started_server(self):
        r, started, err = self.delegate_with_fake_server()
        self.assertTrue(r["ok"])
        self.assertEqual(started[0][5:], ["serve", "--qwen4", "--port", "8099", "--context", "131072"])   # defaults unchanged
        self.assertIn("waiting up to 600 s", err)
        r, started, _ = self.delegate_with_fake_server(build="/m/ISTA.gguf", idle_unload=900, context=65536)
        self.assertEqual((r["ok"], r["final"]), (True, "done"))
        self.assertEqual(started[0][5:], ["serve", "--qwen4", "/m/ISTA.gguf", "--port", "8099", "--context", "65536",
                                          "--idle-unload", "900"])

    def test_a_server_that_exits_fails_at_once(self):
        r, started, err = self.delegate_with_fake_server(exits=True)
        self.assertFalse(r["ok"])
        self.assertIn("qwen4-server-8099.log", r["error"])
        self.assertIn("none answered", r["error"])
        self.assertNotIn("in time", r["error"])   # dev89: it exited at once
        self.assertIn("exited with code 3", err)

    def test_an_installed_service_is_waited_for(self):
        from redlite import service
        for host in ("127.0.0.1", "0.0.0.0", "::"):   # all of them answer on 127.0.0.1
            with self.subTest(host=host), \
                    mock.patch.object(service, "installed_address", return_value=(host, 8099)), \
                    mock.patch.object(service, "loaded", return_value=True), \
                    mock.patch.object(service, "start", return_value=0) as start, \
                    mock.patch.object(worker, "server_ok", side_effect=[False, False, True]), \
                    mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a second server")), \
                    mock.patch.object(worker.time, "sleep"), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertTrue(worker.ensure_server(8099, 1024))
                start.assert_called_once_with()   # a cleanly stopped service is loaded and does not run
                self.assertIn("the login service is loaded for port 8099", err.getvalue())
                self.assertEqual(worker.server_log(8099), service.log_path())
        with mock.patch.object(service, "installed_address", return_value=("127.0.0.1", 8080)), \
                mock.patch.object(service, "loaded") as loaded:
            r, started, _ = self.delegate_with_fake_server()   # another port: started as always, launchd not asked
        self.assertTrue(r["ok"] and len(started) == 1)
        loaded.assert_not_called()

    def test_the_installed_service_is_never_doubled(self):
        from redlite import service
        patches = (mock.patch.object(service, "installed_address", return_value=("127.0.0.1", 8099)),
                   mock.patch.object(service, "loaded", return_value=True), mock.patch.object(service, "start", return_value=0))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a second server")), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertFalse(worker.ensure_server(8099, 1024, wait=0))
            with mock.patch.object(worker.shutil, "which", return_value="/x/pi"), \
                    mock.patch.object(worker.time, "monotonic", side_effect=[0, 10 ** 9]):
                error = worker.delegate("x", Path("."), port=8099, context=1024)["error"]
        self.assertIn("the login service did not answer", error)
        self.assertIn("redlite service status", error)
        self.assertNotIn("redlite serve --qwen4", error)
        for host, loaded in (("127.0.0.1", False), ("192.168.1.2", True)):   # neither is waited for
            with self.subTest(host=host, loaded=loaded), \
                    mock.patch.object(service, "installed_address", return_value=(host, 8099)), \
                    mock.patch.object(service, "loaded", return_value=loaded):
                r, started, _ = self.delegate_with_fake_server()
                self.assertTrue(r["ok"] and len(started) == 1)

    def delegate_kw(self, argv, command):
        from redlite import cli, service
        seen = {}
        with mock.patch.object(service, "installed_command", return_value=command), \
                mock.patch.object(service, "loaded", return_value=True), \
                mock.patch.object(cli, "detect", return_value=mock.Mock(ram_bytes=48 * 1024 ** 3)), \
                mock.patch.object(worker, "delegate", side_effect=lambda task, cwd, **kw: seen.update(kw) or
                                  {"ok": True, "error": "x"}), \
                mock.patch.object(worker, "format_report", return_value=""), \
                mock.patch("sys.stdout", new_callable=io.StringIO), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            cli.main(["delegate", "--quiet", "--port", "8099", *argv, "x"])
        return seen, err.getvalue()

    def test_a_running_service_overrides_the_options_of_a_server_delegate_would_start(self):
        command = ["/x/llama-server", "-m", "/m.gguf", "--port", "8099", "-c", "65536"]
        with tempfile.TemporaryDirectory() as d:
            kw, err = self.delegate_kw(["--build", d, "--context", "131072", "--native", "--state-dir", d], command)
        self.assertEqual(kw["context"], 65536)
        self.assertEqual(err.count("\n"), 1, err)
        for word in ("login service", "--build", "--context", "--native", "--state-dir", "65536"):
            self.assertIn(word, err)
        kw, err = self.delegate_kw([], [*command, "--ctx-size", "32768"])   # the engine takes the last one
        self.assertEqual((kw["context"], err), (32768, ""))
        kw, err = self.delegate_kw([], command[:-2])   # no context on its command line: delegate's own
        self.assertEqual((kw["context"], err), (131072, ""))
        kw, err = self.delegate_kw(["--context", "4096", "--port", "8100"], command)   # not the service's port
        self.assertEqual((kw["context"], err), (4096, ""))

    def test_a_service_that_cannot_be_started_is_not_waited_for(self):
        from redlite import service
        with mock.patch.object(service, "serves", return_value=True), \
                mock.patch.object(service, "start", return_value=5), \
                mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(worker.time, "sleep", side_effect=AssertionError("waited")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertFalse(worker.ensure_server(8099, 1024))
        self.assertIn("kickstart failed (exit 5)", err.getvalue())

    def test_a_second_delegate_waits_for_the_first_ones_server(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker, "server_ok", side_effect=[False, False, True]), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a second server")), \
                mock.patch.object(worker.time, "sleep"), mock.patch("sys.stderr", new_callable=io.StringIO), \
                open(Path(d) / "qwen4-server-8099.lock", "w") as first:
            fcntl.flock(first, fcntl.LOCK_EX)
            self.assertTrue(worker.ensure_server(8099, 1024))

    def test_the_lock_is_held_while_the_server_loads(self):
        from redlite import service
        seconds = []   # what a second caller got at each wait of the first one

        def second_caller(_):
            seconds.append(worker.ensure_server(8099, 1024, wait=0))

        proc = mock.Mock(pid=4242, returncode=None, poll=lambda: None, wait=mock.Mock(return_value=0))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker, "server_ok", side_effect=lambda port: len(seconds) == 2), \
                mock.patch.object(service, "port_busy", return_value=None), \
                mock.patch.object(worker.subprocess, "Popen", return_value=proc) as start, \
                mock.patch.object(worker.time, "sleep", side_effect=second_caller), \
                mock.patch.object(worker.os, "killpg"), mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertTrue(worker.ensure_server(8099, 1024))
        self.assertEqual(seconds, [False, False])
        self.assertEqual(start.call_count, 1, "a second server was started while the first one loaded")

    def test_a_server_somebody_else_loads_is_waited_for(self):
        from redlite import service
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker, "server_ok", side_effect=[False, False, True]), \
                mock.patch.object(service, "port_busy", return_value="in use"), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a second server")), \
                mock.patch.object(worker.time, "sleep"), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertTrue(worker.ensure_server(8099, 1024))
        self.assertIn("port 8099", err.getvalue())

    def test_the_wait_for_somebody_elses_server_ends(self):
        from redlite import service
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(service, "port_busy", return_value="in use"), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a second server")), \
                mock.patch.object(worker.time, "monotonic", side_effect=[0, 3, 6]), \
                mock.patch.object(worker.time, "sleep", side_effect=[None, AssertionError("still waiting")]) as sleep, \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertFalse(worker.ensure_server(8099, 1024, wait=5))
            sleep.assert_called_once_with(2)   # it waited, then gave up

    def test_a_port_nobody_can_take_is_not_waited_for(self):
        from redlite import service
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker.shutil, "which", return_value="/x/pi"), \
                mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(worker, "foreign_server", return_value=None), \
                mock.patch.object(service.socket.socket, "bind", side_effect=OSError(errno.EACCES, "Permission denied")), \
                mock.patch.object(service.socket, "create_connection", side_effect=ConnectionRefusedError), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=AssertionError("a server")), \
                mock.patch.object(worker.time, "sleep", side_effect=AssertionError("waited")):
            r = worker.delegate("x", Path(d), port=81, context=1024)
        self.assertEqual(r, {"ok": False, "error": "cannot listen on 127.0.0.1:81: Permission denied"})

    def test_a_server_that_never_answers_is_stopped(self):
        for waits, signals in (([0], [signal.SIGTERM]), ([subprocess.TimeoutExpired("x", 30), 0], [signal.SIGTERM, signal.SIGKILL])):
            proc = mock.Mock(pid=4242, returncode=None, poll=lambda: None, wait=mock.Mock(side_effect=waits))
            with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                    mock.patch.object(worker, "server_ok", return_value=False), \
                    mock.patch.object(worker.subprocess, "Popen", return_value=proc), \
                    mock.patch.object(worker.os, "killpg") as kill, mock.patch("sys.stderr", new_callable=io.StringIO):
                self.assertFalse(worker.ensure_server(8099, 1024, wait=0))
            self.assertEqual(kill.mock_calls, [mock.call(4242, s) for s in signals])

    def test_an_interrupted_wait_stops_the_server_it_started(self):
        proc = mock.Mock(pid=4242, returncode=None, poll=lambda: None, wait=mock.Mock(return_value=0))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(worker, "STATE_DIR", Path(d)), \
                mock.patch.object(worker, "server_ok", return_value=False), \
                mock.patch.object(worker.subprocess, "Popen", return_value=proc), \
                mock.patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt), \
                mock.patch.object(worker.os, "killpg") as kill, mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(KeyboardInterrupt):
                worker.ensure_server(8099, 1024)
            kill.assert_called_once_with(4242, signal.SIGTERM)
            with open(Path(d) / "qwen4-server-8099.lock") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)   # freed for the next one

    def test_cli_options_and_environment(self):
        args = build_parser().parse_args(["delegate", "x"])
        self.assertEqual((args.build, args.idle_unload), (None, None))
        env = {"REDLITE_DELEGATE_BUILD": "ista-iq3s", "REDLITE_DELEGATE_IDLE_UNLOAD": "600"}
        with mock.patch.dict(os.environ, env):
            args = build_parser().parse_args(["delegate", "x"])
            self.assertEqual((args.build, args.idle_unload), ("ista-iq3s", 600))
            args = build_parser().parse_args(["delegate", "--build", "swift-q4", "--idle-unload", "30", "x"])
            self.assertEqual((args.build, args.idle_unload), ("swift-q4", 30))
        for bad in ({"REDLITE_DELEGATE_IDLE_UNLOAD": "0"}, {}):
            with mock.patch.dict(os.environ, bad), mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                    self.assertRaises(SystemExit):
                build_parser().parse_args(["delegate", "x"] + ([] if bad else ["--idle-unload", "-5"]))
            self.assertIn("--idle-unload", err.getvalue())

    def test_the_build_is_resolved_as_redlite_serve_resolves_it(self):
        from redlite import cli
        with tempfile.TemporaryDirectory() as d:
            part1 = Path(d) / "qwen4" / "ISTA-IQ3_S" / "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
            part1.parent.mkdir(parents=True)
            part1.write_bytes(b"x")
            seen = {}
            with mock.patch.object(cli, "NATIVE_MODELS_DIR", Path(d)), \
                    mock.patch.object(worker, "delegate", side_effect=lambda task, cwd, **kw: seen.update(kw) or
                                      {"ok": True, "error": "x"}), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(cli.main(["delegate", "--build", "ISTA-IQ3_S", "--idle-unload", "60", "x"]), 0)
                self.assertEqual((seen["build"], seen["idle_unload"]), (str(part1), 60))
                with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
                    cli.main(["delegate", "--build", "no-such-build", "x"])
                self.assertIn("No Qwen4 model 'no-such-build'", err.getvalue())
                cli.main(["delegate", "--no-start", "--build", "no-such-build", "x"])   # nothing is started: not checked
                self.assertIsNone(seen["build"])

    def test_native_and_key_file_reach_the_started_server(self):
        base = [sys.executable, "-I", "-c", worker.LAUNCH, str(Path(worker.__file__).resolve().parents[1]), "serve", "--qwen4"]
        self.assertEqual(worker.server_command(8080, 65536, "/m/a.gguf", native=True, state_dir="/s", api_key_file="/k"),
                         base + ["/m/a.gguf", "--port", "8080", "--context", "65536", "--native", "--state-dir", "/s",
                                 "--api-key-file", "/k"])
        with tempfile.TemporaryDirectory() as d:
            keyfile = Path(d) / "key"
            keyfile.write_text(FAKE_KEY + "\n")
            r, started, err = self.delegate_with_fake_server(native=True, context=65536, api_key_file=str(keyfile))
        self.assertTrue(r["ok"])
        self.assertEqual(started[0][5:], ["serve", "--qwen4", "--port", "8099", "--context", "65536", "--native",
                                          "--api-key-file", str(keyfile)])
        self.assertNotIn(FAKE_KEY, " ".join(started[0]) + err + json.dumps(r))


FAKE_KEY = "fake-key-for-tests-0123456789"


class DelegateNativeAndKeyTests(unittest.TestCase):
    def run_cli(self, argv, env=None, ram_gib=48):
        from redlite import cli
        seen = {}
        with mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(cli, "detect", return_value=mock.Mock(ram_bytes=ram_gib * 1024 ** 3)), \
                mock.patch.object(worker, "delegate", side_effect=lambda task, cwd, **kw: seen.update(kw) or
                                  {"ok": True, "error": "x"}), \
                mock.patch("sys.stdout", new_callable=io.StringIO), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            try:
                cli.main(["delegate", *argv, "x"])
            except SystemExit:
                pass
        return seen, err.getvalue()

    def test_delegate_context_below_40_gib(self):
        self.assertEqual(self.run_cli([], {}, ram_gib=24)[0]["context"], 32768)
        self.assertEqual(self.run_cli([], {}, ram_gib=48)[0]["context"], 131072)
        self.assertEqual(self.run_cli(["--native"], {}, ram_gib=24)[0]["context"], 65536)

    def test_context_native_state_dir_and_errors(self):
        seen, _ = self.run_cli([])
        self.assertEqual((seen["context"], seen["native"], seen["api_key_file"]), (131072, False, None))
        seen, _ = self.run_cli(["--native"])   # dev87: the native server's default, 131072 from 40 GiB of RAM
        self.assertEqual((seen["context"], seen["native"]), (131072, True))
        seen, _ = self.run_cli(["--native"], ram_gib=24)
        self.assertEqual((seen["context"], seen["native"]), (65536, True))
        seen, _ = self.run_cli([], {"REDLITE_DELEGATE_NATIVE": "1"})
        self.assertEqual((seen["context"], seen["native"]), (131072, True))
        self.assertEqual(self.run_cli(["--native", "--context", "32768"])[0]["context"], 32768)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_cli(["--native", "--state-dir", d])[0]["state_dir"], str(Path(d).resolve()))
        self.assertEqual(self.run_cli(["--native", "--idle-unload", "60"])[0]["idle_unload"], 60)
        for argv, word in ((["--state-dir", "/tmp"], "--state-dir"),
                           (["--api-key-file", "/no/such/key"], "API key file not found")):
            seen, err = self.run_cli(argv)
            self.assertEqual(seen, {}, argv)
            self.assertIn(word, err)

    def test_the_probe_sends_no_key_and_delegate_writes_only_the_command(self):
        got = []

        class Health(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok","model":"qwen4-35b-a3b"}')

            def log_message(self, *a):
                pass

        # a fake pi that keeps the models.json it was given and is refused
        fake = '''#!/usr/bin/env python3
import json, os, shutil
shutil.copy(os.path.join(os.environ["PI_CODING_AGENT_DIR"], "models.json"), "models.json")
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "error",
                                                       "errorMessage": "401: invalid API key"}}), flush=True)
'''
        srv = QuickHTTPServer(("127.0.0.1", 0), Health)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                bin_dir, work, keyfile = Path(d) / "bin", Path(d) / "work", Path(d) / "my key"
                bin_dir.mkdir(), work.mkdir()
                (bin_dir / "pi").write_text(fake)
                (bin_dir / "pi").chmod(0o755)
                keyfile.write_text(FAKE_KEY + "\n")
                kw = dict(port=srv.server_port, timeout=60, log_dir=Path(d) / "logs", start_server=False)
                with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}):
                    r = worker.delegate("task", work, api_key_file=str(keyfile), **kw)
                    models = (work / "models.json").read_text()   # what pi was given
                    bare = worker.delegate("task", work, **kw)
                written = [p.read_text() for p in Path(d).rglob("*") if p.is_file() and p != keyfile]
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(set(got), {None})
        self.assertEqual(json.loads(models)["providers"]["redlite"]["apiKey"], f"!head -n 1 '{keyfile}'")
        self.assertNotIn(FAKE_KEY, "".join(written) + json.dumps(r) + worker.format_report(r))
        self.assertIn("refused the key", r["error"])
        self.assertIn("--api-key-file FILE", bare["error"])


class SkillAndMcpTests(unittest.TestCase):
    """dev89: --skill and --mcp-config. The fake pi keeps what it was given, and answers `pi mcp list` from a file."""
    PI = """#!/usr/bin/env python3
import json, os, sys
agent = os.environ["PI_CODING_AGENT_DIR"]
if sys.argv[1:3] == ["mcp", "list"]:
    answer = os.path.join(os.path.dirname(os.path.realpath(__file__)), "mcp_list")
    if os.path.exists(answer):
        print(open(answer).read())
        sys.exit(1)
    if os.path.exists(answer + "_hangs"):   # a server in a group of its own, as pi starts them, that never answers
        import subprocess, time
        child = subprocess.Popen(["sleep", "60"], start_new_session=True)
        with open(answer + "_child.new", "w") as f:
            f.write(str(child.pid))
        os.rename(answer + "_child.new", answer + "_child")
        time.sleep(60)
    try:
        servers = json.load(open(os.path.join(agent, "mcp.json")))["mcpServers"]
    except OSError:   # as pi does: no file is no server, and no error
        servers = {}
    print(json.dumps({"servers": [{"name": n, "enabled": s.get("enabled", True), "state": "connected"}
                                  for n, s in servers.items()], "errors": []}))
    sys.exit(0)
link = os.path.join(agent, "mcp.json")
with open("seen", "a") as f:
    f.write(json.dumps([sys.argv[1:], os.path.islink(link) and os.readlink(link)]) + "\\n")
""" + FAKE_PI.split("\n", 1)[1]

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        (self.d / "bin").mkdir(), (self.d / "work").mkdir(), (self.d / "skill").mkdir()
        (self.d / "skill" / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n")
        (self.d / "bin" / "pi").write_text(self.PI)
        (self.d / "bin" / "pi").chmod(0o755)
        self.config = self.d / "servers.json"
        self.config.write_text(json.dumps({"mcpServers": {"stock": {"command": "x", "env": {"T": FAKE_KEY}}}}))

    def run_cli(self, *argv):
        from redlite import cli
        with mock.patch.dict(os.environ, {"PATH": f"{self.d / 'bin'}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch.object(worker, "STATE_DIR", self.d / "state"), \
                mock.patch.object(worker, "foreign_server", return_value=None), \
                mock.patch.object(worker, "server_ok", return_value=True) as asked, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            try:
                code = cli.main(["delegate", "--cwd", str(self.d / "work"), *argv, "task"])
            except SystemExit as e:
                code = e.code
        seen = self.d / "work" / "seen"
        self.asked = asked.called
        return code, out.getvalue() + err.getvalue(), [json.loads(x) for x in seen.read_text().splitlines()] if seen.exists() else []

    def test_without_the_options_pi_gets_neither(self):
        _, _, [(argv, link)] = self.run_cli()
        self.assertIn("--no-extensions", argv)
        self.assertIn("--no-skills", argv)
        self.assertFalse({"--skill", "-e", "--no-approve"} & set(argv))
        self.assertFalse(link)

    def test_the_worker_gets_them_and_the_reviewer_does_not(self):
        _, text, runs = self.run_cli("--skill", str(self.d / "skill"), "--mcp-config", str(self.config), "--review", "1")
        (argv, link), (review, review_link) = runs[:2]   # a third is the fix: the fake never says LGTM
        self.assertEqual(argv[argv.index("--skill") + 1], str(self.d / "skill"))
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "-e"],
                         ["builtin:mcp", "builtin:codemode", "builtin:tool-search"])
        self.assertIn("--no-approve", argv)      # a .pi/mcp.json of the task's directory starts nothing
        self.assertEqual(link, str(self.config))   # a link, not a copy of its tokens
        self.assertFalse({"--skill", "-e"} & set(review))
        self.assertFalse(review_link)
        self.assertEqual(runs[2][1], str(self.config))
        self.assertNotIn(FAKE_KEY, text)

    def test_a_server_that_does_not_start_ends_the_call_before_the_model(self):
        (self.d / "bin" / "mcp_list").write_text(json.dumps({"servers": [
            {"name": "stock", "enabled": True, "state": "failed", "error": "exit 1\n" + FAKE_KEY, "transport": "x"},
            {"name": "other", "enabled": True, "state": "connected"},
            {"name": "off", "enabled": False, "state": "disabled"}], "errors": []}))
        code, text, runs = self.run_cli("--mcp-config", str(self.config))
        self.assertEqual((code, runs, self.asked), (1, [], False))
        self.assertIn("DELEGATE FAILED", text)
        self.assertIn("not connected: stock (failed); pi's message is in", text)   # neither "other" nor "off"
        self.assertNotIn(FAKE_KEY, text)
        [log] = (self.d / "state" / "delegate-logs").iterdir()
        self.assertIn(FAKE_KEY, log.read_text())
        self.assertEqual((self.d / "state").stat().st_mode & 0o077, 0)
        (self.d / "bin" / "mcp_list").write_text("unknown command mcp")   # a pi from before MCP
        self.assertIn("needs a pi with MCP support", self.run_cli("--mcp-config", str(self.config))[1])

    def test_a_file_whose_servers_are_all_off_is_no_success(self):
        self.config.write_text('{"mcpServers": {"stock": {"command": "x", "enabled": false}}}')
        code, text, runs = self.run_cli("--mcp-config", str(self.config))
        self.assertEqual((code, runs), (1, []))
        self.assertIn("no server of it is on", text)

    def test_a_check_that_is_stopped_leaves_no_server_behind(self):
        (self.d / "bin" / "mcp_list_hangs").touch()
        child = self.d / "bin" / "mcp_list_child"

        def gone(pid):
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                time.sleep(0.05)
            os.kill(pid, signal.SIGKILL)
            return False

        with mock.patch.object(worker, "MCP_WAIT", 3.0):
            code, text, _ = self.run_cli("--mcp-config", str(self.config))
        self.assertEqual(code, 1)
        self.assertIn("did not answer within 3 s", text)
        self.assertTrue(gone(int(child.read_text())), "after the time limit")
        child.unlink()

        def stop():
            while not child.exists():
                time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGTERM)
        threading.Thread(target=stop, daemon=True).start()
        self.assertEqual(self.run_cli("--mcp-config", str(self.config))[0], 143)
        self.assertTrue(gone(int(child.read_text())), "after SIGTERM")

    def test_a_fix_that_never_ran_is_not_a_pi_exit_0(self):
        real, calls = worker.mcp_problem, []

        def second_fails(*a):
            calls.append(a)
            return real(*a) if len(calls) == 1 else "not connected: stock (failed)"
        with mock.patch.object(worker, "mcp_problem", second_fails):
            code, text, _ = self.run_cli("--mcp-config", str(self.config), "--review", "1")
        self.assertEqual((code, len(calls)), (1, 2))
        self.assertIn("DELEGATE FAILED: --mcp-config", text)
        self.assertNotIn("pi exit 0", text)

    def test_wrong_files_are_refused_before_anything_starts(self):
        bad, empty, pipe = self.d / "bad.json", self.d / "empty.json", self.d / "pipe"
        bad.write_text('{"mcpServers": ' + FAKE_KEY)
        empty.write_text('{"servers": {}}')
        os.mkfifo(pipe)     # what `<(cat FILE)` gives: pi would read it a second time and find nothing

        def skill(folder, text):
            (self.d / folder).mkdir()
            (self.d / folder / "SKILL.md").write_text(text)
            return "--skill", str(self.d / folder)
        for argv, word in ((("--skill", str(self.d / "work")), "no SKILL.md"), (("--mcp-config", str(bad)), "not JSON"),
                           (("--skill", str(self.d / "skill" / "SKILL.md")), "no SKILL.md"),
                           (skill("plain", "Do this.\n"), "description"),
                           (skill("none", "---\nname: n\n---\ndescription: below\n"), "description"),
                           (skill("blank", "---\ndescription:\nname: n\n---\n"), "description"),
                           (skill("colon", "---\ndescription: Use when: this\n---\n"), "quotes"),
                           (skill("hidden", "---\ndescription: d\ndisable-model-invocation: true\n---\n"), "disable-model"),
                           (skill("end ", "---\ndescription: d\n---\n"), "blank"),
                           (skill("twin", "---\nname: s\ndescription: d\n---\n") + ("--skill", str(self.d / "skill")),
                            "same name"),
                           (("--mcp-config", str(pipe)), "not a regular file"),
                           (("--mcp-config", '{"mcpServers": {"s": {"env": {"T": "%s"}}}}' % FAKE_KEY), "a file, not JSON"),
                           (("--mcp-config", str(empty)), "mcpServers"), (("--mcp-config", "/no/such"), "cannot read")):
            with self.subTest(word=word):
                code, text, runs = self.run_cli(*argv)
                self.assertEqual((code, runs), (2, []))
                self.assertIn(word, text)
                self.assertNotIn(FAKE_KEY, text)


class FakeEngine(http.server.BaseHTTPRequestHandler):
    """Answers GET /health and GET /v1/models with a (status, body) each."""
    health = models = (404, "")

    def do_GET(self):
        status, body = {"/health": self.health, "/v1/models": self.models}.get(self.path, (404, ""))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


def serve_fake(test: unittest.TestCase, health: tuple[int, str], models: tuple[int, str] = (404, "")) -> int:
    """Starts a FakeEngine for the rest of the test; returns its port."""
    srv = QuickHTTPServer(("127.0.0.1", 0), type("Engine", (FakeEngine,), {"health": health, "models": models}))
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_port


class ForeignServerTests(unittest.TestCase):
    OK = (200, '{"status":"ok"}')

    def test_who_answers_on_the_port(self):
        mine = (200, '{"data":[{"id":"qwen4-35b-a3b"}]}')
        for health, models, want in (
                ((200, '{"status":"ok","model":"qwen4-35b-a3b"}'), (404, ""), None),
                ((200, '{"status":"ok","model":"other"}'), mine, "it serves other"),
                (self.OK, mine, None),
                ((503, '{"error":{"message":"Loading model"}}'), mine, None),
                (self.OK, (200, '{"data":[{"id":"other"}]}'), "it serves other"),
                (self.OK, (200, '{"data":[]}'), "it is not a Red Lite server"),
                (self.OK, (200, "<html>"), "it is not a Red Lite server"),
                ((200, "[1]"), (200, '{"data":[7]}'), "it is not a Red Lite server"),
                ((404, ""), (404, ""), "it is not a Red Lite server"),
                (self.OK, (401, ""), None),
                ((503, ""), (503, ""), None)):
            with self.subTest(health=health, models=models):
                self.assertEqual(worker.foreign_server(serve_fake(self, health, models), "qwen4-35b-a3b"), want)

    def test_nobody_or_a_server_still_loading_is_no_stranger(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.listen()   # it lets the probe wait and never answers
            self.assertIsNone(worker.foreign_server(port, "qwen4-35b-a3b"))
        self.assertIsNone(worker.foreign_server(port, "qwen4-35b-a3b"))   # nobody there

    def test_delegate_refuses_a_stranger(self):
        port = serve_fake(self, (200, '{"status":"ok","model":"other"}'))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "pi").write_text(FAKE_PI)
            (Path(d) / "pi").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}"}):
                r = worker.delegate("task", Path(d), port=port, timeout=60, log_dir=Path(d) / "logs")
        self.assertFalse(r["ok"])
        self.assertIn(f"port {port} is taken by another server (it serves other): stop it or pass another --port", r["error"])

    def test_a_stranger_is_looked_for_before_and_after_the_wait(self):
        for answers, waited in ((["it serves other"], 0), ([None, "it serves other"], 1)):
            with self.subTest(answers=answers), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(worker.shutil, "which", return_value="/x/pi"), \
                    mock.patch.object(worker, "server_ok", return_value=False), \
                    mock.patch.object(worker, "foreign_server", side_effect=answers), \
                    mock.patch.object(worker, "ensure_server", return_value=True) as ensure, \
                    mock.patch.object(worker, "run_pi", side_effect=AssertionError("pi was started")):
                r = worker.delegate("x", Path(d), port=8099)
            self.assertIn("port 8099 is taken by another server (it serves other)", r["error"])
            self.assertEqual(ensure.call_count, waited)


class PiStreamTests(unittest.TestCase):
    """Whole `delegate` runs with fake pi scripts that write what a real pi can: raw Unicode, broken bytes, floods, and
    processes that do not end when they are told to."""
    HEAD = """#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
def raw(b): sys.stdout.buffer.write(b), sys.stdout.buffer.flush()
def say(**e): raw(json.dumps(e, ensure_ascii=False).encode() + b"\\n")   # as JSON.stringify: U+2028 is not escaped
def answer(text, stop="stop"): say(type="message_end", message={"role": "assistant", "stopReason": stop,
                                   "content": [{"type": "text", "text": text}]})
def note(pid):
    with open(os.path.join(os.path.dirname(sys.argv[0]), "pids"), "a") as f: f.write(f"{pid}\\n")
note(os.getpid())
"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.bin, self.work = self.top / "bin", self.top / "work"
        self.bin.mkdir(), self.work.mkdir()

    def pids(self):
        f = self.bin / "pids"
        return [int(x) for x in f.read_text().split()] if f.is_file() else []

    def alive(self, pid):
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] \
            not in ("", "Z")

    def kill_all(self):
        for pid in self.pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def run_fake(self, body, limit=60, call=worker.delegate, stays=0, **kw):
        """The report of one call with this fake pi. A call still running after `limit` seconds fails the test, and
        no process the fake noted outlives it: `left` are those delegate let live (`stays` of them are expected)."""
        (self.bin / "pi").write_text(self.HEAD + body)
        (self.bin / "pi").chmod(0o755)
        got = []

        def target():
            try:
                got.append(call("task", self.work, **{"port": 8099, "timeout": 50, "log_dir": self.top / "logs", **kw}))
            except BaseException as e:   # shown by the test, not by the thread
                got.append(e)

        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch.object(worker, "STATE_DIR", self.top / "state"), \
                mock.patch.object(worker, "STOP_WAIT", 2.0), \
                mock.patch.object(worker, "foreign_server", return_value=None), \
                mock.patch.object(worker, "server_ok", return_value=True):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            t.join(limit)
            late = t.is_alive()
            end = time.monotonic() + 10   # a killed process may take a moment to go
            while len(left := [p for p in self.pids() if self.alive(p)]) > stays and time.monotonic() < end:
                time.sleep(0.05)
            self.left = left
            self.kill_all()
            t.join(30)
        self.assertFalse(late, f"delegate was still running after {limit} s")
        if isinstance(got[0], BaseException):
            raise got[0]
        return got[0]

    def test_line_separators_inside_an_event_do_not_split_it(self):
        for c in "\u2028\u2029\u0085":
            with self.subTest(c=ascii(c)):
                r = self.run_fake(f"answer('Now I write{c}and then', 'length')")
                self.assertEqual((r["exit"], r["stopped"], r["turns"]), (123, "answer cut", 1))
                r = self.run_fake(f"""
say(type="tool_execution_start", toolCallId="1", toolName="bash", args={{"command": "printf x"}})
say(type="tool_execution_end", toolCallId="1", toolName="bash", isError=False,
    result={{"content": [{{"type": "text", "text": "a{c}b"}}]}})
answer("Done: it breaks at {c} too.")""")
                self.assertEqual((r["exit"], r["final"], r["closed"]), (0, f"Done: it breaks at {c} too.", True))
                self.assertEqual((r["tool_calls"], r["commands"]), (1, [{"command": "printf x", "status": "ok"}]))

    def test_bytes_that_are_not_utf8_do_not_lose_the_report(self):
        dies = "raw('{\"type\": \"message_update\", \"x\": \"perch\\u00e9'.encode()[:-1]); os.kill(os.getpid(), signal.SIGKILL)"
        for last, code in ((dies, -9), ("raw(b'{\"type\": \"odd \\xff\"}\\n')", 0)):
            with self.subTest(code=code):
                shutil.rmtree(self.top / "logs", ignore_errors=True)
                r = self.run_fake("open('made.py', 'a').write('1')\nanswer('Perch\\u00e9 no')\n" + last)
                self.assertEqual((r["exit"], r["final"]), (code, "Perch\u00e9 no"))
                self.assertEqual([c[3:] for c in r["changed"]], ["made.py"])
                log = Path(r["logs"][0]).read_bytes().decode("utf-8")
                self.assertIn("Perch\u00e9 no", log)
                self.assertIn("\ufffd", log)

    def test_a_flood_on_stderr_does_not_block_pi(self):
        t0 = time.monotonic()
        r = self.run_fake("sys.stderr.write('w' * 200_000); sys.stderr.flush()\nanswer('finished')", timeout=40)
        self.assertEqual((r["exit"], r["final"]), (0, "finished"))
        self.assertLess(time.monotonic() - t0, 30)
        r = self.run_fake("raw(b''); sys.stderr.buffer.write(b'w' * 200_000 + b'\\xff the cause\\n'); sys.exit(3)", timeout=40)
        self.assertEqual((r["exit"], r["error"][-12:]), (3, "\ufffd the cause\n"))
        self.assertLessEqual(len(r["error"]), 400)

    # ignores SIGTERM, and starts another command a second after one was killed
    STUBBORN = """
signal.signal(signal.SIGTERM, signal.SIG_IGN)
while True:
    child = subprocess.Popen(["sleep", "701"], start_new_session=True)
    note(child.pid)
    child.wait()
    time.sleep(1)
"""

    def test_a_pi_that_ignores_sigterm_is_killed_at_the_time_limit(self):
        r = self.run_fake("open('made.py', 'w').close()\nanswer('half way')" + self.STUBBORN, timeout=3)
        self.assertEqual((r["exit"], r["stopped"], r["final"]), (124, "timeout", "half way"))
        self.assertEqual([c[3:] for c in r["changed"]], ["made.py"])
        self.assertEqual(self.left, [])

    def test_a_run_stopped_by_the_limit_names_the_last_write(self):
        r = self.run_fake("""
say(type="tool_execution_start", toolCallId="1", toolName="write", args={"path": "port.c", "content": "x"})
say(type="tool_execution_end", toolCallId="1", toolName="write", isError=False)
say(type="tool_execution_start", toolCallId="2", toolName="edit", args={"path": "b.c"})
say(type="tool_execution_end", toolCallId="2", toolName="edit", isError=True)
say(type="tool_execution_start", toolCallId="3", toolName="edit", args={"path": "last.c"})
say(type="tool_execution_end", toolCallId="3", toolName="edit", isError=False)
say(type="tool_execution_start", toolCallId="4", toolName="read", args={"path": "read.c"})
say(type="tool_execution_end", toolCallId="4", toolName="read", isError=False)
time.sleep(60)""", timeout=3)
        self.assertEqual((r["exit"], r["stopped"]), (124, "timeout"))
        self.assertEqual(r["last_write"]["path"], "last.c")   # the last, an edit counts, a read does not
        self.assertLess(r["last_write"]["at_s"], 2)
        self.assertGreaterEqual(r["last_write"]["run_s"], 3)
        self.assertIn("The last write or edit was last.c, ", worker.format_report(r))

    # the task writes a file, the review finds a defect, and FIX is what the fix does before it is done or stopped
    REVIEWED = """
def wrote(path):
    say(type="tool_execution_start", toolCallId=path, toolName="write", args={"path": path})
    say(type="tool_execution_end", toolCallId=path, toolName="write", isError=False)
if sys.argv[-1].startswith("You are reviewing"):
    answer("1. task.py: wrong")
elif sys.argv[-1].startswith("A reviewer"):
    FIX
else:
    wrote("task.py"), answer("did it")
"""

    def test_a_fix_that_wrote_nothing_keeps_the_write_from_before_the_review(self):
        r = self.run_fake(self.REVIEWED.replace("FIX", "time.sleep(60)"), call=worker.delegate_reviewed, timeout=3)
        self.assertEqual((r["exit"], r["stopped"]), (124, "timeout"))
        self.assertEqual((r["last_write"]["path"], r["last_write"]["before_review"]), ("task.py", True))
        text = worker.format_report(r)
        self.assertRegex(text, r"\nThe last write or edit before the last review was task\.py, \d+ s into a run of "
                               r"\d+ s; the fix after that review made none \(changes made by shell")
        self.assertNotIn("changed no file", text)

    def test_the_last_write_of_a_fix_replaces_the_tasks(self):
        r = self.run_fake(self.REVIEWED.replace("FIX", "wrote('fix.py'), time.sleep(60)"),
                          call=worker.delegate_reviewed, timeout=3)
        self.assertEqual((r["last_write"]["path"], "before_review" in r["last_write"]), ("fix.py", False))
        self.assertIn("The last write or edit was fix.py, ", worker.format_report(r))

    def test_a_pi_that_ignores_sigterm_is_killed_after_a_hung_tool_call(self):
        with mock.patch.object(worker, "TOOL_GRACE", 1.0):
            r = self.run_fake("say(type='tool_execution_start', toolCallId='1', toolName='bash', args={'command': 'x'})"
                              + self.STUBBORN, tool_timeout=0.5)
        self.assertEqual((r["exit"], r["stopped"], r["tool_timeouts"]), (126, "tool call hung", 1))
        self.assertEqual(self.left, [])

    def test_the_tool_limit_follows_the_time_left(self):
        r = self.run_fake("""say(type="tool_execution_start", toolCallId="1", toolName="bash", args={"command": "sleep 1000"})
child = subprocess.Popen(["sleep", "1000"], start_new_session=True)
note(child.pid)
child.wait()
say(type="tool_execution_end", toolCallId="1", toolName="bash", isError=True)
answer("it hung, moved on")""", timeout=8)
        self.assertEqual(r["exit"], 0)
        self.assertEqual((r["tool_timeouts"], r["final"]), (1, "it hung, moved on"))

    def test_a_call_with_its_own_timeout_gets_more(self):
        # `true` is no number: the limit of 0.5 s prints as 0, a `true` counted as 1 s would print as 1
        def timeout(value):
            return '{"command": "x", "timeout": %s}' % value

        for base, args, printed, least in ((1, timeout("60"), "3", 2.5), (0.5, timeout("true"), "0", 0.0),
                                           (1, timeout("2"), "2", 1.5),      # between the two: as asked
                                           (1, timeout("0.1"), "1", 0.5),    # never less than the base
                                           (1, timeout('"60"'), "1", 0.5),   # no number
                                           (1, "[1]", "1", 0.5)):            # no object
            with self.subTest(args=args):
                body = f"""
say(type="tool_execution_start", toolCallId="1", toolName="bash", args=json.loads({args!r}))
child = subprocess.Popen(["sleep", "703"], start_new_session=True)
note(child.pid)
child.wait()
say(type="tool_execution_end", toolCallId="1", toolName="bash", isError=True)"""
                fake = self.bin / "pi.py"
                fake.write_text(self.HEAD + body)
                lines = []
                self.addCleanup(self.kill_all)
                t0 = time.monotonic()
                _, rc, _, killed = worker.run_pi([sys.executable, str(fake)], self.work, str(self.work), timeout=60,
                                                 progress=lines.append, tool_timeout=base, own_limit=3)
                elapsed = time.monotonic() - t0
                self.assertEqual((rc, killed), (0, 1))
                self.assertIn(f"still running after {printed} s:", "\n".join(lines))
                self.assertGreater(elapsed, least)
                self.assertLess(elapsed, 30)

    def test_an_explicit_tool_limit_is_used_as_given(self):
        got = []

        def run_pi(cmd, cwd, agent_dir, timeout, loop_guard, progress, tool_timeout, own_limit=0, writes=None):
            got.append((tool_timeout, own_limit))
            return "", 0, "", 0

        with mock.patch.object(worker, "run_pi", run_pi):
            for given in (700, 0, None):
                self.run_fake("", tool_timeout=given, timeout=1200)
            self.run_fake("", tool_timeout=None, timeout=3600)
        for value, expected in zip(got[3], (600, 1800)):   # the ceiling of the limit
            self.assertAlmostEqual(value, expected, delta=1)
        self.assertEqual(got[:2], [(700, 0), (0, 0)])
        for value, expected in zip(got[2], (300, 600)):   # a quarter and a half of the time left
            self.assertAlmostEqual(value, expected, delta=1)

    def test_the_worker_is_told_the_tool_limit(self):
        got = []

        def run_pi(cmd, cwd, agent_dir, timeout, loop_guard, progress, tool_timeout, own_limit=0, writes=None):
            got.append(cmd[-1])
            return "", 0, "", 0

        def told(n, own=""):
            return (f"task\n\nA command that runs longer than {n} s{own} is killed and shows exit code 137: that is the "
                    "time limit, not memory.")

        with mock.patch.object(worker, "run_pi", run_pi):
            for given in (None, 700, 0, float("inf"), 2.9):   # 0 and inf never kill
                self.run_fake("", tool_timeout=given, timeout=1200)
        own = " without a timeout of its own"
        self.assertIn(got[0], (told(299, own), told(300, own)))
        self.assertEqual(got[1:], [told(700), "task", "task", told(2)])   # rounded down

    def stopped_and_retried(self, timeout, first_takes, writes_at=((), ()), **kw):
        """`delegate` with a patched run_pi and clock: the first attempt takes `first_takes` seconds and is stopped as a
        loop, the second reaches the time limit at once; each makes the writes `writes_at` gives it, as (seconds into
        it, path). Returns the report and per attempt (prompt, tool limit, limit of a call that asks for more)."""
        calls, clock, real = [], [0.0], time.monotonic

        def run_pi(cmd, cwd, agent_dir, timeout, loop_guard, progress, tool_timeout, own_limit=0, writes=None):
            calls.append((cmd[-1], tool_timeout, own_limit))
            writes.extend(writes_at[len(calls) - 1])
            if len(calls) == 1:
                clock[0] += first_takes
                return "", 125, "loop", 0
            return "", 124, "timeout", 0

        with mock.patch.object(worker, "run_pi", run_pi), \
                mock.patch.object(time, "monotonic", lambda: real() + clock[0]):
            report = self.run_fake("", timeout=timeout, retries=1, **kw)
        return report, calls

    def test_a_retry_takes_its_numbers_from_the_time_left(self):
        _, calls = self.stopped_and_retried(1230, 610, note="{minutes}")
        for (prompt, limit, own), left, minutes in zip(calls, (1230, 620), (20, 10)):
            self.assertAlmostEqual(limit, left / 4, delta=1)
            self.assertAlmostEqual(own, left / 2, delta=1)
            self.assertIn(f"longer than {int(limit)} s ", prompt)
            self.assertTrue(prompt.endswith(f"\n\n{minutes}"), prompt)
        self.assertEqual(len(calls), 2)

    def test_the_minutes_of_a_note_are_rounded_down_and_at_least_one(self):
        for timeout in (59, 119):
            with self.subTest(timeout=timeout):
                _, calls = self.stopped_and_retried(timeout, 0, note="{minutes}")
                self.assertTrue(calls[0][0].endswith("\n\n1"), calls[0][0])

    def test_the_last_write_counts_over_all_attempts(self):
        for writes_at, path, at in ((([(1.0, "first")], []), "first", 1),
                                    (([(1.0, "first")], [(2.0, "second")]), "second", 102)):
            with self.subTest(path=path):
                report, _ = self.stopped_and_retried(1200, 100, writes_at)
                self.assertEqual(report["last_write"]["path"], path)
                self.assertAlmostEqual(report["last_write"]["at_s"], at, delta=1)

    def test_a_note_ends_the_prompt_of_every_attempt_and_the_review_gets_no_text(self):
        cmds = []

        def run_pi(cmd, cwd, agent_dir, timeout, loop_guard, progress, tool_timeout, own_limit=0, writes=None):
            cmds.append(cmd)
            if len(cmds) == 1 and looped:
                return "", 125, "loop", 0
            text = "1. a.py: wrong" if cmd[-1].startswith("You are reviewing") else "did it"
            return json.dumps({"type": "message_end", "message": {"role": "assistant", "stopReason": "stop",
                                                                  "content": [{"type": "text", "text": text}]}}), 0, "", 0

        with mock.patch.object(worker, "run_pi", run_pi):
            looped = True
            self.run_fake("", note="N {minutes} {x}", timeout=125, retries=1)
            for c in cmds:   # the task, the tool limit, the note
                self.assertIn("task\n\nA command that runs longer than ", c[-1])
                self.assertTrue(c[-1].endswith("that is the time limit, not memory.\n\nN 2 {x}"), c[-1])
            self.assertEqual(len(cmds), 2)
            looped, cmds[:] = False, []
            self.run_fake("", call=worker.delegate_reviewed, note="NOTE", append_system="SYSTEM")
        first, review, fix = cmds
        self.assertTrue(review[-1].startswith("You are reviewing"))
        self.assertFalse([a for a in review if "NOTE" in a or "SYSTEM" in a])
        self.assertNotIn("--append-system-prompt", review)
        for cmd in cmds:   # the review and the fix are told the tool limit too
            self.assertIn("exit code 137", cmd[-1])
        for cmd in (first, fix):
            self.assertEqual(cmd[cmd.index("--append-system-prompt") + 1], "SYSTEM")
            self.assertTrue(cmd[-1].endswith("\n\nNOTE"), cmd[-1])

    def test_a_pi_that_ignores_sigterm_is_killed_after_a_loop(self):
        r = self.run_fake("""signal.signal(signal.SIGTERM, signal.SIG_IGN)
loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
for _ in range(120): say(type="message_update", assistantMessageEvent={"type": "thinking_delta", "delta": loop})
""" + self.STUBBORN)
        self.assertEqual((r["exit"], r["stopped"]), (125, "loop"))
        self.assertEqual(self.left, [])

    def test_a_process_pi_left_behind_does_not_hold_the_report(self):
        for own_session in (False, True):   # one in a session of its own is not pi's any more: it is let be
            with self.subTest(own_session=own_session):
                r = self.run_fake(f"note(subprocess.Popen(['sleep', '702'], start_new_session={own_session}).pid)\n"
                                  "answer('all done')", limit=40, stays=int(own_session))
                self.assertEqual((r["exit"], r["final"]), (0, "all done"))
                self.assertEqual(len(self.left), int(own_session))

    def test_only_the_last_update_of_a_tool_call_is_kept(self):
        r = self.run_fake("""
def update(i, call): say(type="tool_execution_update", toolCallId=call, toolName="bash", partialResult=f"{call}#{i} " + "x" * 50_000)
say(type="tool_execution_start", toolCallId="1", toolName="bash", args={"command": "make"})
update(0, "other")
for i in range(1000): update(i, "1")
say(type="tool_execution_end", toolCallId="1", toolName="bash", isError=False, result={"content": []})
answer("built")""")
        self.assertEqual((r["exit"], r["final"], r["tool_calls"], r["commands"]),
                         (0, "built", 1, [{"command": "make", "status": "ok"}]))
        log = Path(r["logs"][0])
        self.assertLess(log.stat().st_size, 200_000)
        events = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([e["type"] for e in events], ["tool_execution_start", "tool_execution_update", "tool_execution_update",
                                                       "tool_execution_end", "message_end"])
        self.assertEqual([e["partialResult"].split()[0] for e in events[1:3]], ["other#0", "1#999"])

    # commits a file per turn as the worker; `REVIEW` is what the reviewer does, and the first review finds a defect
    TURNS = """
prompt, work = sys.argv[-1], os.getcwd()
def commit(name):
    open(name, "w").close()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["add", name], check=True), subprocess.run(git + ["commit", "-qm", name], check=True)
if prompt.startswith("You are reviewing"):
    REVIEW
elif prompt.startswith("A reviewer"):
    commit("fix.py"), answer("fixed")
else:
    commit("task.py"), answer("did it")
"""

    def head(self):
        return subprocess.run(["git", "-C", str(self.work), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout[:7]

    def repository(self):
        git(self.work, "init", "-q")
        (self.work / "keep.py").write_text("1\n")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "one")
        return self.head()

    def test_the_commit_range_covers_the_task_and_its_fixes(self):
        before = self.repository()
        r = self.run_fake(self.TURNS.replace("REVIEW", "answer('1. task.py: wrong')"), call=worker.delegate_reviewed)
        self.assertEqual((r["ok"], r["final"], r["changed"]), (True, "fixed", ["A  fix.py", "A  task.py"]))
        self.assertIn(f"HEAD moved during the run: {before}..{self.head()}\n", worker.format_report(r))

    def test_files_the_reviewer_changed_are_reported_and_its_logs_kept(self):
        for verdict, final, prompts in (("LGTM", "did it", ["task", "You are"]),
                                        ("1. task.py: wrong", "fixed", ["task", "You are", "A review"])):
            with self.subTest(verdict=verdict):
                shutil.rmtree(self.work), self.work.mkdir()
                self.repository()
                r = self.run_fake("say(type='prompt', text=sys.argv[-1])" + self.TURNS.replace(
                    "REVIEW", f"open('keep.py', 'w').write('22\\n'), answer({verdict!r})"), call=worker.delegate_reviewed)
                self.assertEqual(r["reviews"][0]["changed"], [" M keep.py"])
                self.assertIn(f"{verdict}\n(the reviewer changed 1 file(s) itself)\n M keep.py\n", worker.format_report(r))
                logs = [Path(p).read_text() for p in r["logs"]]
                heads = [json.loads(t.split("\n")[0])["text"].split("\n")[0][:8].strip() for t in logs]   # first line
                self.assertEqual(sorted(heads), sorted(prompts))
                self.assertIn(f'"text": "{final}"', logs[-1])   # the file a capped report names

    def test_the_reviewers_files_are_capped_as_the_main_list_is(self):
        review = {"verdict": "LGTM", "ok": True, "changed": [f" M f{i:02}.py" for i in range(70)]}
        text = worker.format_report({**REPORT_BASE, "final": "f", "reviews": [review]})
        self.assertIn("LGTM\n(the reviewer changed 70 file(s) itself)\n M f00.py\n", text)
        self.assertIn(" M f59.py\n... and 10 more\n", text)
        self.assertNotIn("f60.py", text)
        self.assertNotIn("itself", worker.format_report({**REPORT_BASE, "final": "f", "reviews": [{**review, "changed": []}]}))


class StoppedDelegateTests(unittest.TestCase):
    FAKE_PI_THAT_HANGS = """#!/usr/bin/env python3
import os, subprocess, time
child = subprocess.Popen(["sleep", "1000"], start_new_session=True)   # as pi starts a bash command
with open("pids.new", "w") as f:
    f.write(f"{os.getpid()} {child.pid}")
os.rename("pids.new", "pids")
time.sleep(1000)
"""

    def wait_for(self, test, seconds: float, what: str):
        end = time.monotonic() + seconds
        while not (value := test()):
            self.assertLess(time.monotonic(), end, what)
            time.sleep(0.05)
        return value

    def gone(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    @contextlib.contextmanager
    def running_delegate(self, pi: str, server: str | None = None, hangup=signal.SIG_DFL, setup: str = ""):
        """`redlite delegate` in a process of its own with this fake pi, once it (or `server`, the program it starts as
        its server) has written `pids`. `setup` is Python that runs in it first. Yields the process, the pids and the
        working directory; leaves nothing behind."""
        with tempfile.TemporaryDirectory() as d:
            bin_dir, work = Path(d) / "bin", Path(d) / "work"
            bin_dir.mkdir(), work.mkdir()
            (bin_dir / "pi").write_text(pi)
            (bin_dir / "pi").chmod(0o755)
            code = f"import sys\nfrom redlite import cli, worker\n{setup}\n"
            if server is None:
                port = serve_fake(self, (200, '{"status":"ok","model":"qwen4-35b-a3b"}'))
            else:
                (Path(d) / "server.py").write_text(server)
                code += f"worker.server_command = lambda *a: [sys.executable, {str(Path(d) / 'server.py')!r}]\n"
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    port = s.getsockname()[1]

            def signals():   # a test run started with `&` or nohup hands down ignored ones
                signal.signal(signal.SIGINT, signal.SIG_DFL)
                signal.signal(signal.SIGHUP, hangup)

            pids: list[int] = []
            proc = subprocess.Popen(
                [sys.executable, "-c", code + "sys.exit(cli.main(sys.argv[1:]))", "delegate", "--context", "4096",
                 "--port", str(port), "--cwd", str(work), "x"],
                preexec_fn=signals, cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": d,
                     "PYTHONPATH": str(Path(worker.__file__).resolve().parents[1]),
                     "REDLITE_STATE_DIR": str(Path(d) / "state")})
            try:
                pids = [int(p) for p in self.wait_for(
                    lambda: (work / "pids").is_file() and (work / "pids").read_text().split(), 60, "nothing started")]
                yield proc, pids, work
            finally:   # a run that fails must not leave them either
                for pid in (proc.pid, *pids):
                    try:
                        if pid != proc.pid or proc.poll() is None:
                            os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.wait()

    STOPS = ((signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129))

    def test_ctrl_c_sigterm_and_a_hangup_stop_pi(self):
        for sig, code in self.STOPS:
            with self.subTest(sig=sig), self.running_delegate(self.FAKE_PI_THAT_HANGS) as (proc, pids, _):
                proc.send_signal(sig)
                self.assertEqual(proc.wait(60), code)
                for pid in pids:
                    self.wait_for(lambda: self.gone(pid), 30, f"process {pid} was left behind")

    def test_ctrl_c_sigterm_and_a_hangup_stop_a_server_still_loading(self):
        for sig, code in self.STOPS:   # the same program, now as the server: it never answers /health
            with self.subTest(sig=sig), self.running_delegate(FAKE_PI, self.FAKE_PI_THAT_HANGS.replace(
                    ", start_new_session=True", "")) as (proc, pids, _):
                proc.send_signal(sig)
                self.assertEqual(proc.wait(60), code)
                for pid in pids:
                    self.wait_for(lambda: self.gone(pid), 30, f"process {pid} was left behind")

    def test_a_further_signal_does_not_cut_the_clean_up_short(self):
        slow = self.FAKE_PI_THAT_HANGS.replace("import os,", "import os, signal,").replace("child =", """
def leave(*_):
    open("leaving", "w").close()
    time.sleep(1.5)
    os._exit(0)
signal.signal(signal.SIGTERM, leave)
child =""")
        for sig, code in self.STOPS:
            with self.subTest(sig=sig), self.running_delegate(slow) as (proc, pids, work):
                proc.send_signal(sig)
                self.wait_for((work / "leaving").is_file, 30, "pi was not stopped")
                for again, _ in self.STOPS:
                    proc.send_signal(again)
                    time.sleep(0.1)
                self.assertEqual(proc.wait(60), code)
                self.assertTrue(self.gone(pids[0]), "delegate did not wait for pi")

    def test_a_signal_while_delegate_waits_for_a_stopped_pi_leaves_nothing(self):
        # stopped for a loop, which needs no waiting; it notes the SIGTERM and goes on
        stuck = self.FAKE_PI_THAT_HANGS.replace("import os,", "import json, os, signal,").replace(
            "child =", 'signal.signal(signal.SIGTERM, lambda *_: open("asked", "w").close())\nchild =').replace(
            "time.sleep(1000)", """
loop = "wait, hold on, let me reconsider this step once more because it may be wrong. "
for _ in range(120):
    print(json.dumps({"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": loop}}))
sys.stdout.flush()
while True:
    time.sleep(1)""").replace("subprocess, time", "subprocess, sys, time")
        for sig, code in self.STOPS:   # a long STOP_WAIT: a slow runner still sends the signal inside it
            with self.subTest(sig=sig), self.running_delegate(stuck, setup="worker.STOP_WAIT = 20") as (proc, pids, work):
                self.wait_for((work / "asked").is_file, 60, "pi was not stopped")
                time.sleep(0.5)   # delegate looks every 50 ms whether it stopped pi, and only then waits for it
                proc.send_signal(sig)
                self.assertEqual(proc.wait(60), code)
                for pid in pids:
                    self.wait_for(lambda: self.gone(pid), 30, f"process {pid} was left behind")

    def test_a_signal_while_delegate_waits_for_the_output_of_an_ended_pi_leaves_nothing(self):
        # pi answers and exits; what it left in its own process group still holds its output open
        ended = self.FAKE_PI_THAT_HANGS.replace("import os,", "import json, os,").replace(
            '"1000"], start_new_session=True', '"703"]').replace("time.sleep(1000)", """
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "stopReason": "stop",
                  "content": [{"type": "text", "text": "all done"}]}}))""")
        for sig, code in self.STOPS:   # a long STOP_WAIT: a slow runner still sends the signal inside it
            with self.subTest(sig=sig), self.running_delegate(ended, setup="worker.STOP_WAIT = 20") as (proc, pids, _):
                pi, left = pids
                self.wait_for(lambda: self.gone(pi), 60, "pi did not exit")   # so delegate has seen its exit
                time.sleep(0.5)   # and gets to the wait for the output
                self.assertFalse(self.gone(left), "nothing held the output open")
                self.assertIsNone(proc.poll(), "delegate did not wait for the output")
                proc.send_signal(sig)
                self.assertEqual(proc.wait(60), code)
                self.wait_for(lambda: self.gone(left), 30, f"process {left} was left behind")

    def test_a_hangup_ignored_at_the_start_stays_ignored(self):
        waits = """#!/usr/bin/env python3
import os, time
with open("pids.new", "w") as f:
    f.write(str(os.getpid()))
os.rename("pids.new", "pids")
while not os.path.exists("go"):
    time.sleep(0.05)
""" + FAKE_PI.split("\n", 1)[1]
        with self.running_delegate(waits, hangup=signal.SIG_IGN) as (proc, _, work):   # as nohup starts it
            proc.send_signal(signal.SIGHUP)
            time.sleep(0.3)
            self.assertIsNone(proc.poll())
            (work / "go").touch()
            self.assertEqual(proc.wait(60), 0)


if __name__ == "__main__":
    unittest.main()
