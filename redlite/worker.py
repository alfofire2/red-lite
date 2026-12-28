"""dev86: the local model as a sub-agent. `redlite delegate TASK` hands one task to Qwen4 behind `redlite serve --qwen4`,
driven by the pi coding agent in a working directory, and reports what it did: its answer, the files it changed, the
tokens and the time. A stronger model (or a script) plans, calls this, reads the report and reviews the diff.

Nothing here talks to a model itself: pi does, over the server's OpenAI endpoint.
"""
from __future__ import annotations

import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error

from .service import LOCAL

LOOP_WORDS = 12        # a passage is found again by its last run of this many words...
LOOP_REPEATS = 6       # ...and this many copies of it back to back at the end of the reasoning are a loop
LOOP_MATCH = 0.9       # share of equal words that makes two copies the same (a counter may change between them)
# The copies must also fill this many characters at the end: a drafted 16 by 16 grid of zeros (about 780) is one row 16
# times, and no loop. The check runs every 2000 characters, so with 2000 a real loop is found at its first or second
# check when its passage is short (up to about 330 characters; a longer one at the first check after six copies are
# written), and with more only at a later one. A grid from about 24 by 24 on is still taken for a loop.
LOOP_CHARS = 2000
# What two copies are compared by: words, or single characters in scripts written without spaces (Thai, Lao, Myanmar,
# Khmer, Chinese and Japanese with their punctuation), where a word would be a whole sentence.
NO_SPACES = "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3001-\u30ff\u3400-\u9fff\uf900-\ufaff\uff01-\uff9f\U00020000-\U0003ffff"
UNIT = re.compile(rf"[{NO_SPACES}]|[^\s{NO_SPACES}]+")
TOOL_TIMEOUT = 600.0   # seconds: the most the tool limit that `delegate` takes from the time left can be
STOP_WAIT = 5.0        # seconds pi gets to obey a SIGTERM before SIGKILL, and its output to end once it has exited
TOOL_GRACE = 30.0      # seconds a tool call gets to return after its hung command was killed, before the run stops
STATE_DIR = Path(os.environ.get("REDLITE_STATE_DIR", Path.home() / ".cache" / "redlite"))
LOG_KEEP = 50          # event logs kept in the state folder (a folder the caller names is never pruned)
REPORT_CHARS = 2000    # the longest closing message the text report shows whole (--json keeps it whole)
COMMANDS_KEPT = 5      # the worker's last shell commands the report lists
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # git's tree with nothing in it: "HEAD" before a first commit
MCP_WAIT = 90.0        # seconds the check of --mcp-config may take; pi itself gives a server 60 s, or its own `timeout`
COUNTERS = ("turns", "tool_calls", "tool_errors", "thinking_chars", "text_chars", "pi_output_tokens",
            "pi_input_tokens", "pi_cached_tokens")
RETRY_NOTE = ("A previous attempt at this task in this directory was stopped ({why}). Files may already be partly "
              "changed: look at the current state first, then finish the task.\n\nThe task:\n")
KILL_NOTE = ("A command that runs longer than {n} s{own} is killed and shows exit code 137: that is the time limit, "
             "not memory.")


def repeats(text: str, words: int = LOOP_WORDS) -> int:
    """How often the most frequent run of `words` words occurs: a reasoning that loops repeats itself."""
    w = text.split()
    if len(w) < words:
        return 0
    counts: dict[tuple, int] = {}
    for i in range(len(w) - words + 1):
        k = tuple(w[i:i + words])
        counts[k] = counts.get(k, 0) + 1
    return max(counts.values())


def looping(text: str, words: int = LOOP_WORDS, copies: int = LOOP_REPEATS) -> bool:
    """True when the text ends in `copies` copies of one passage or more, back to back over LOOP_CHARS characters. A
    run of words that only comes back here and there (an idiom of the code the model drafts in its reasoning) is not a
    loop: counting those stopped a run that was working (docs/WHAT_DID_NOT_WORK.md)."""
    if len(text) < LOOP_CHARS:
        return False
    units = list(UNIT.finditer(text))[:-1]            # without the last word: the stream may stop inside it
    w = [u[0] for u in units]
    n = len(w)
    least = sum(len(text) - u.start() <= LOOP_CHARS for u in units)
    key = w[n - words:]
    for j in range(n - words - 1, -1, -1):            # earlier places of the last run, the nearest first
        if w[j:j + words] != key:
            continue
        period = n - words - j
        span = max((copies - 1) * max(period, words), least - period)
        if span + period > n:
            return False
        if sum(w[i] == w[i - period] for i in range(n - span, n)) >= LOOP_MATCH * span:
            return True
    return False


def read_pi_events(text: str) -> dict:
    """What `pi --mode json` reports of a run: the answer, turns, tool calls and errors, thinking and its loops."""
    out = {"answer": "", "turns": 0, "tool_calls": 0, "tool_errors": 0, "thinking_chars": 0, "text_chars": 0,
           "max_repeat": 0, "pi_output_tokens": 0, "pi_input_tokens": 0, "pi_cached_tokens": 0, "model_error": "",
           "cut": False, "closed": False}
    last_text = ""
    commands: list[dict] = []
    running: dict[str, dict] = {}
    for line in text.split("\n"):   # not splitlines(): pi writes U+2028, U+2029 and U+0085 as they are inside a line
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "tool_execution_start" and e.get("toolName") == "bash":
            args = e.get("args")    # pi sends them before it validates them: not always an object
            command = " ".join(str(args.get("command", "") if isinstance(args, dict) else "").split())[:120]
            running[str(e.get("toolCallId"))] = {"command": command, "status": "did not finish"}
            commands.append(running[str(e.get("toolCallId"))])
        if e.get("type") == "tool_execution_end":
            out["tool_calls"] += 1
            out["tool_errors"] += bool(e.get("isError"))
            call = running.pop(str(e.get("toolCallId")), None)
            if call:
                said = "".join(p.get("text", "") for p in (e.get("result") or {}).get("content", []))
                code = re.search(r"Command exited with code (\d+)\s*$", said)   # what pi's bash tool writes
                call["status"] = "ok" if not e.get("isError") else f"exit {code[1]}" if code else "failed"
        if e.get("type") != "message_end" or e.get("message", {}).get("role") != "assistant":
            continue
        out["turns"] += 1
        # pi exits 0 when the server refused or dropped the request: the last assistant message says so
        out["model_error"] = ((e["message"].get("errorMessage") or "the request failed")
                              if e["message"].get("stopReason") == "error" else "")
        # the last message stopped at the output limit: pi ends the run there, with a tool call left half written
        out["cut"] = e["message"].get("stopReason") == "length"
        usage = e["message"].get("usage", {})
        out["pi_output_tokens"] += usage.get("output", 0)
        out["pi_input_tokens"] += usage.get("input", 0)
        out["pi_cached_tokens"] += usage.get("cacheRead", 0)
        texts = []
        for part in e["message"].get("content", []):
            if part.get("type") == "thinking":
                t = part.get("thinking", "")
                out["thinking_chars"] += len(t)
                out["max_repeat"] = max(out["max_repeat"], repeats(t))
            elif part.get("type") == "text":
                out["text_chars"] += len(part.get("text", ""))
                texts.append(part.get("text", ""))
        # a closing report: the run's last message says something and asks for no tool
        out["closed"] = (any(t.strip() for t in texts)
                         and not any(p.get("type") == "toolCall" for p in e["message"].get("content", [])))
        if texts:
            last_text = "\n".join(texts)
        out["answer"] += "".join(t + "\n" for t in texts)
    out["final"] = last_text.strip()      # the last message with text: the report the caller reads
    out["commands"] = commands[-COMMANDS_KEPT:]
    return out


def private_state_dir() -> Path:
    """STATE_DIR, there and closed to other users (what is kept in it quotes tasks, source files and command output):
    called before the first write of the event logs, the sessions and the server log."""
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(STATE_DIR, 0o700)   # one made before dev88, with what is in it
    except OSError as e:             # somebody else's folder: a run is not lost for it
        print(f"[redlite] warning: {STATE_DIR} may be readable by other users: {e.strerror}", file=sys.stderr)
    return STATE_DIR


def save_log(text: str, log_dir: str | Path | None = None) -> str:
    """Keeps a run's pi event stream, so that a stopped run can be looked at afterwards. Returns the file's path."""
    d = Path(log_dir) if log_dir else private_state_dir() / "delegate-logs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{time.monotonic_ns() % 1000000:06d}.jsonl"
    with open(path, "w", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
        f.write(text)
    if not log_dir:
        for old in sorted(d.glob("*.jsonl"))[:-LOG_KEEP]:
            old.unlink(missing_ok=True)
    return str(path)


def server_ok(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with LOCAL.open(f"http://{host}:{port}/health", timeout=3) as r:
            return b'"ok"' in r.read()
    except (OSError, http.client.HTTPException):   # the second: something on the port that does not speak HTTP
        return False


def _get_json(url: str) -> tuple[int, object] | None:
    """Status and body (None when it is not JSON) of a GET sent without a key; None without an HTTP answer in 3 s."""
    try:
        with LOCAL.open(url, timeout=3) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, None
    except (OSError, http.client.HTTPException):
        return None
    try:
        return status, json.loads(body)
    except ValueError:
        return status, None


def foreign_server(port: int, model_id: str, host: str = "127.0.0.1") -> str | None:
    """dev88: why the server on the port is not one that serves `model_id`; None when it is, when nobody answers (or
    a server still loading), and when it cannot be told (it asks for a key: pi's request will say). Red Lite's servers
    name their model in /health; llama-server and older ones only in /v1/models, which wakes no sleeping model."""
    health = _get_json(f"http://{host}:{port}/health")
    if health is None:
        return None
    status, body = health
    model = body.get("model") if status == 200 and isinstance(body, dict) else None
    if not isinstance(model, str):
        models = _get_json(f"http://{host}:{port}/v1/models")
        if models is None or models[0] not in (200, 404):
            return None
        try:
            model = models[1]["data"][0]["id"]
        except (TypeError, LookupError):
            return "it is not a Red Lite server"
    return None if model == model_id else f"it serves {model}"


def stop_process(proc: subprocess.Popen, wait: float) -> None:
    """SIGTERM to the group `proc` leads, SIGKILL when it has not ended after `wait` seconds."""
    for sig, limit in ((signal.SIGTERM, wait), (signal.SIGKILL, None)):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            pass
        try:
            proc.wait(limit)
            return
        except subprocess.TimeoutExpired:
            pass


def _try_lock(f) -> bool:
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


SERVER_WAIT = 600      # seconds `ensure_server` waits for a server it started to answer /health


# bin/redlite's form, not -m: nothing is imported from the folder delegate is started in (dev88)
LAUNCH = "import sys; sys.path.insert(0, sys.argv.pop(1)); from redlite.cli import main; sys.exit(main())"


def server_command(port: int, context: int | None, build: str | None = None, idle_unload: int | None = None,
                   native: bool = False, state_dir: str | None = None, api_key_file: str | None = None) -> list[str]:
    """The `redlite serve --qwen4` command line of a server `ensure_server` starts: the default build for this Mac
    unless `build` names one (a path or a name `redlite serve --qwen4` takes), kept loaded unless `idle_unload`;
    llama.cpp unless `native` (redlite-qwen4-server, which alone takes `state_dir`)."""
    cmd = [sys.executable, "-I", "-c", LAUNCH, str(Path(__file__).resolve().parents[1]), "serve", "--qwen4"]
    cmd += ([build] if build else []) + ["--port", str(port)]
    if context:
        cmd += ["--context", str(context)]
    if idle_unload:
        cmd += ["--idle-unload", str(idle_unload)]
    if native:
        cmd += ["--native"]
    if state_dir:
        cmd += ["--state-dir", state_dir]
    if api_key_file:
        cmd += ["--api-key-file", api_key_file]
    return cmd


def server_log(port: int) -> Path:
    """The log of the server on `port`: the login service's when it serves that port, else the one delegate writes."""
    from . import service
    return service.log_path() if service.serves(port) else STATE_DIR / f"qwen4-server-{port}.log"


def ensure_server(port: int, context: int | None, wait: int = SERVER_WAIT, build: str | None = None,
                  idle_unload: int | None = None, native: bool = False, state_dir: str | None = None,
                  api_key_file: str | None = None) -> bool:
    """Starts `redlite serve --qwen4` detached when nothing answers on the port; its log goes to the state folder.
    Raises service.PortError when the port cannot be taken at all: waiting would not help.
    Returns False when the server has not answered after `wait` seconds (it is stopped then) or has exited (its log
    says why). dev88: a server another caller is starting, or that still loads on the port, is waited for.
    A login service loaded for the port (`redlite service`) is waited for instead: a second server would load the
    model twice."""
    t0 = time.monotonic()   # `wait` limits the whole call
    if server_ok(port):
        return True
    from . import service
    if service.serves(port):
        print(f"[redlite] the login service is loaded for port {port}: waiting up to {wait} s for it (log: "
              f"{service.log_path()})", file=sys.stderr)
        if rc := service.start():   # loaded is not running: after a clean stop launchd does not start it again by itself
            print(f"[redlite] the login service could not be started: launchctl kickstart failed (exit {rc})",
                  file=sys.stderr)
            return server_ok(port)
        while time.monotonic() - t0 < wait:
            if server_ok(port):
                return True
            time.sleep(2)
        return False
    private_state_dir()
    # one lock per port, held while the server is being started. The kernel frees it when its owner dies, so the file
    # is never deleted; closing it, on every way out, frees it too
    with open(STATE_DIR / f"qwen4-server-{port}.lock", "a") as lock:
        held = told = False
        while True:
            held = held or _try_lock(lock)
            if server_ok(port):
                return True
            if held and not service.port_busy("127.0.0.1", port):   # busy: a server started by hand, still loading
                break
            if time.monotonic() - t0 >= wait:
                return False
            if not told:
                print(f"[redlite] port {port}: another server is starting there, waiting up to {wait} s for it",
                      file=sys.stderr)
                told = True
            time.sleep(2)
        log = STATE_DIR / f"qwen4-server-{port}.log"
        print(f"[redlite] no server on port {port}: starting one, waiting up to {wait} s for it to load (log: {log})",
              file=sys.stderr)
        with open(log, "ab") as out:   # the server keeps its own copy of the descriptor
            cmd = server_command(port, context, build, idle_unload, native, state_dir, api_key_file)
            proc = subprocess.Popen(cmd, stdout=out, stderr=out,
                                    stdin=subprocess.DEVNULL, start_new_session=True,
                                    env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])})
        try:
            while time.monotonic() - t0 < wait:
                if server_ok(port):
                    return True
                if proc.poll() is not None:
                    print(f"[redlite] the server exited with code {proc.returncode}; see {log}", file=sys.stderr)
                    return False
                time.sleep(2)
        except BaseException:   # Ctrl-C, SIGTERM: nobody would wait for it any more
            stop_process(proc, 30)
            raise
        print(f"[redlite] the server did not answer within {wait} s: stopping it", file=sys.stderr)
        stop_process(proc, 30)
        return False


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """git in `cwd`; a file name that is not UTF-8 does not stop the report."""
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8", errors="replace")


def git_changes(cwd: Path) -> list[str] | None:
    """`git status --porcelain` lines ("XY path", paths from the repository's root) of the working directory, or None
    when it is not a git work tree."""
    r = git(cwd, "status", "--porcelain", "-z", "--untracked-files=all")    # -z gives the raw bytes of a name
    if r.returncode != 0:
        return None
    fields, out = iter(r.stdout.split("\0")), []
    for f in fields:
        if f:
            out.append(f)
            if "R" in f[:2] or "C" in f[:2]:
                next(fields, None)             # -z: the old path of a rename is its own field
    return out


def dirty_stats(cwd: Path, lines: list[str]) -> dict:
    """Porcelain path -> (mtime_ns, size) of the files git reports as changed, None for one that is not there."""
    root = Path(git(cwd, "rev-parse", "--show-toplevel").stdout.rstrip("\n"))
    out: dict = {}
    for line in lines:
        try:
            st = (root / line[3:]).stat()
            out[line[3:]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            out[line[3:]] = None
    return out


def git_head(cwd: Path) -> str | None:
    """The commit HEAD names, EMPTY_TREE before the first one, None outside a git work tree."""
    r = git(cwd, "rev-parse", "-q", "--verify", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else EMPTY_TREE if r.returncode == 1 else None


def head_range(cwd: Path, head: str | None) -> str | None:
    """The commits FROM..TO when HEAD is no longer `head` (what `git_head` said before), else None."""
    now = git_head(cwd) if head else None
    return f"{head[:7]}..{now[:7]}" if now and now != head else None


def snapshot(cwd: Path, limit: int = 20000) -> dict[str, tuple[int, int]]:
    """Path -> (mtime_ns, size) of the files under cwd (hidden directories skipped): the change list outside git."""
    out: dict[str, tuple[int, int]] = {}
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for f in files:
            p = Path(root) / f
            try:
                st = p.stat()
            except OSError:
                continue
            out[str(p.relative_to(cwd))] = (st.st_mtime_ns, st.st_size)
            if len(out) >= limit:
                return out
    return out


def file_state(cwd: Path) -> tuple[list[str] | None, dict, str | None]:
    """What `changed_files` compares against: the porcelain lines, the stats (of the dirty files in a git tree, of
    every file outside one) and HEAD."""
    lines = git_changes(cwd)
    return lines, snapshot(cwd) if lines is None else dirty_stats(cwd, lines), git_head(cwd)


def changed_files(cwd: Path, before_git: list[str] | None, before: dict, head: str | None = None) -> list[str]:
    after_git = git_changes(cwd)
    if before_git is not None and after_git is None:     # `before` holds only the dirty files: nothing to compare with
        return ["(file list unavailable: git status failed after the run)"]
    if before_git is not None:
        changed = set(after_git) - set(before_git)
        current = {line[3:]: line for line in after_git}
        for path, st in dirty_stats(cwd, before_git).items():    # dirty before: the same line may hide a new write
            if st != before.get(path):             # written again, deleted, or reverted to HEAD
                changed.add(current.get(path, f" {'M' if st else 'D'} {path}"))
        now = git_head(cwd) if head else None
        if now and now != head:                    # what the worker committed is no longer in the status
            f = git(cwd, "diff", "--name-status", "--no-renames", "-z", head, now).stdout.split("\0")
            seen = {line[3:] for line in changed}
            changed |= {f"{status}  {path}" for status, path in zip(f[::2], f[1::2]) if path not in seen}
        return sorted(changed)
    after = snapshot(cwd)
    return sorted([f"?? {p}" for p in after if p not in before] + [f" M {p}" for p in after if p in before and after[p] != before[p]]
                  + [f" D {p}" for p in before if p not in after])


def pi_command(model_id: str, prompt: str, thinking: str | None, session: tuple[str, str] | None,
               append_system: str | None, context_files: bool, exclude_tools: str | None = None,
               skills: list[str] | None = None, mcp: bool = False) -> list[str]:
    """pi with nothing of the user's own setup: only the skills named here, and with `mcp` the servers of its agent
    folder's mcp.json. --no-approve: a `.pi/mcp.json` in the directory of the task never starts a program."""
    cmd = ["pi", "--provider", "redlite", "--model", model_id, "--mode", "json", "--no-extensions", "--no-skills"]
    for path in skills or []:
        cmd += ["--skill", path]
    if mcp:   # after --no-extensions these three still load: how pi reaches a server's tools
        cmd += ["-e", "builtin:mcp", "-e", "builtin:codemode", "-e", "builtin:tool-search", "--no-approve"]
    if exclude_tools:
        cmd += ["--exclude-tools", exclude_tools]
    if not context_files:
        cmd.append("--no-context-files")
    cmd += ["--session-dir", session[0], "--session-id", session[1]] if session else ["--no-session"]
    if thinking:
        cmd += ["--thinking", thinking]
    if append_system:
        cmd += ["--append-system-prompt", append_system]
    # pi takes what follows -p as an option or a file when it starts with - or @ (and @ also after --)
    return cmd + ["-p", "\n" + prompt if prompt.startswith(("-", "@")) else prompt]


def descendants(pid: int) -> list[tuple[int, int]]:
    """(pid, pgid) of every process below `pid`, from one `ps` listing."""
    r = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid="], capture_output=True, text=True)
    kids: dict[int, list[tuple[int, int]]] = {}
    for line in r.stdout.splitlines():
        try:
            p, pp, g = map(int, line.split())
        except ValueError:
            continue
        kids.setdefault(pp, []).append((p, g))
    out, todo = [], [pid]
    while todo:
        for p, g in kids.get(todo.pop(), []):
            out.append((p, g))
            todo.append(p)
    return out


def kill_descendants(pid: int) -> int:
    """SIGKILLs the processes below pi (not pi itself) and their process groups: pi starts each bash command in a
    group of its own, so a killed group also takes the orphans a command left behind. Returns how many were found."""
    found = descendants(pid)
    for p, g in found:
        try:
            if g not in (pid, os.getpgrp()):     # never pi's own group (it leads it) nor ours
                os.killpg(g, signal.SIGKILL)
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    return len(found)


def run_pi(cmd: list[str], cwd: Path, agent_dir: str, timeout: float, loop_guard: bool = True,
           progress=None, tool_timeout: float = 600, grace: float | None = None,
           own_limit: float = 0, writes: list | None = None) -> tuple[str, int, str, int]:
    """Runs pi, reading its event stream as it comes. Returns (events text, exit code, reason, tool timeouts): reason
    is "" or "timeout" or "loop" (the reasoning ended in LOOP_REPEATS copies of one passage: the run is stopped, pi's work so
    far stays) or "tool call hung". A tool call still running after `tool_timeout` seconds (0: never) has the
    processes below pi killed, so that the call returns an error the model can react to. A call that asks for a longer
    `timeout` in its arguments gets it, up to `own_limit` seconds (0: what it asks is not looked at). When a killed
    call still does not end within `grace` seconds (TOOL_GRACE) the run is stopped. A stop is a SIGTERM, then a SIGKILL after STOP_WAIT seconds:
    pi cannot obey the first while a file it reads never opens (a FIFO).
    `writes` receives (seconds since this pi started, path) for every `write` or `edit` call that ended without error."""
    grace = TOOL_GRACE if grace is None else grace
    env = {**os.environ, "PI_CODING_AGENT_DIR": agent_dir, "PI_OFFLINE": "1"}
    said = tempfile.TemporaryFile()   # pi's stderr: a pipe nobody reads until the end blocks pi once it is full
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=said, start_new_session=True,
                            encoding="utf-8", errors="replace")   # a killed pi can end inside a character
    lines: list[str] = []
    reason = ""
    t0 = time.monotonic()

    def stop(why: str) -> None:
        nonlocal reason
        if reason:
            return             # the first cause is the one reported
        reason = why
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass

    import threading
    running: dict[str, list] = {}     # toolCallId -> [started, killed at or None, limit in seconds]
    lock = threading.Lock()
    done = threading.Event()
    failed: list[BaseException] = []
    tool_timeouts = 0

    def watch() -> None:
        nonlocal tool_timeouts
        while not done.wait(min(1.0, tool_timeout / 4)):
            now = time.monotonic()
            with lock:
                for call, (started, killed, limit) in list(running.items()):
                    if killed is None and now - started >= limit:
                        # ponytail: kills every process below pi, so a parallel tool call would go too; pi runs one
                        # bash at a time in practice. Upgrade: match the command line of the call's `args`.
                        n = kill_descendants(proc.pid)
                        running[call][1] = now
                        tool_timeouts += 1
                        if progress:
                            progress(f"{now - t0:6.0f} s  tool call still running after {limit:.0f} s: "
                                     f"killed {n} process(es)")
                    elif killed is not None and now - killed >= grace and not reason:
                        stop("tool call hung")

    if tool_timeout > 0:
        threading.Thread(target=watch, daemon=True).start()

    def read() -> None:
        thinking = ""
        updates: dict[str, int] = {}   # toolCallId -> where its newest update is in `lines`
        editing: dict[str, str] = {}   # toolCallId of a `write` or `edit` still running -> its path
        try:
            for line in proc.stdout:
                lines.append(line)
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                kind = e.get("type")
                if kind == "tool_execution_start":
                    args = e.get("args")   # pi sends them before it validates them: anything can be there
                    asked = args.get("timeout") if isinstance(args, dict) else None
                    limit = max(tool_timeout, min(asked, own_limit)) if type(asked) in (int, float) else tool_timeout
                    with lock:
                        running[str(e.get("toolCallId"))] = [time.monotonic(), None, limit]
                    if e.get("toolName") in ("write", "edit"):
                        editing[str(e.get("toolCallId"))] = str(args.get("path", "?")) if isinstance(args, dict) else "?"
                elif kind == "tool_execution_end":
                    with lock:
                        running.pop(str(e.get("toolCallId")), None)
                    path = editing.pop(str(e.get("toolCallId")), None)
                    if writes is not None and path is not None and not e.get("isError"):
                        writes.append((time.monotonic() - t0, path))
                elif kind == "tool_execution_update":   # up to ten a second, each with the last 50 KB of output
                    call = str(e.get("toolCallId"))
                    if call in updates:
                        lines[updates[call]] = ""
                    updates[call] = len(lines) - 1
                if kind == "tool_execution_start" and progress:
                    progress(f"{time.monotonic() - t0:6.0f} s  {e.get('toolName', 'tool')} {_brief(e.get('args'))}")
                elif kind == "message_start":
                    thinking = ""
                elif kind == "message_update" and loop_guard and not reason:
                    d = e.get("assistantMessageEvent") or {}
                    if d.get("type") == "thinking_delta":
                        thinking += d.get("delta", "")
                        # the check costs a pass over the block: run it every ~2000 characters of new reasoning
                        if len(thinking) % 2000 < len(d.get("delta", "")) and looping(thinking[-20000:]):
                            stop("loop")
        except BaseException as e:   # raised again below: a run nobody reads would only end at the time limit
            failed.append(e)

    # a thread, because the end of pi's output is not the end of pi: a process it left behind can hold the pipe open
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        while proc.poll() is None and not reason and not failed:
            if time.monotonic() - t0 >= timeout:
                stop("timeout")
            time.sleep(0.05)
    finally:
        done.set()
        if proc.poll() is None:
            if not reason:   # Ctrl-C, SIGTERM or an error here: pi and its commands are in sessions of their own
                kill_descendants(proc.pid)   # first, while pi is still their parent
                stop("interrupted")
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                pass
            finally:   # also when the first Ctrl-C or SIGTERM comes during that wait: nobody else would kill pi
                if proc.poll() is None:
                    try:
                        kill_descendants(proc.pid)
                    finally:
                        stop_process(proc, 0)
    ended = False
    try:
        reader.join(STOP_WAIT)
        ended = not reader.is_alive()
    finally:   # also when Ctrl-C or SIGTERM comes during that wait: is_alive() is then False up to Python 3.12
        if not ended:
            try:
                os.killpg(proc.pid, signal.SIGKILL)   # what pi left in its own group; one in another session is let be
            except OSError:
                pass
            reader.join(1)
    if failed:
        raise failed[0]
    # pread: a process pi left behind shares the file's position
    err = os.pread(said.fileno(), 4000, max(0, os.fstat(said.fileno()).st_size - 4000)).decode("utf-8", "replace")
    said.close()
    if not reader.is_alive():   # else close() would wait for it
        proc.stdout.close()
    rc = STOP_CODES[reason] if reason else proc.returncode
    return "".join(lines), rc, reason or err[-400:], tool_timeouts


STOP_CODES = {"timeout": 124, "loop": 125, "tool call hung": 126, "answer cut": 123}
RETRY_WHY = {"loop": "its reasoning was looping", "tool call hung": "a command never returned",
             "answer cut": "its answer reached the output limit before it finished: think less before acting and write "
                           "a long file in several smaller steps"}


def _brief(args) -> str:
    if not isinstance(args, dict):
        return ""
    for key in ("path", "command", "file_path"):
        if key in args:
            return str(args[key]).replace("\n", " ")[:100]
    return ""


def write_agent_dir(path: Path, port: int, context: int, host: str = "127.0.0.1",
                    api_key_file: str | None = None, mcp_config: str | None = None) -> None:
    from .cli import pi_key_command, pi_provider_qwen4
    path.mkdir(parents=True, exist_ok=True)
    provider = pi_provider_qwen4(port, context, host)
    if api_key_file:
        provider["apiKey"] = pi_key_command(api_key_file)
    (path / "models.json").write_text(json.dumps({"providers": {"redlite": provider}}, indent=2))
    if mcp_config:   # a link: the file can hold tokens, and delegate keeps no copy of them
        (path / "mcp.json").symlink_to(mcp_config)


def mcp_problem(mcp_config: str, cwd: Path, log_dir: str | Path | None = None) -> str:
    """Why the servers of `mcp_config` cannot all be used, or "". pi goes on without a word when one does not start, and
    the model then works without the tools the task counts on. The report goes to a planner elsewhere, and pi's message can
    quote what the server printed, a token too: it goes into a private log, and only names and states are returned."""
    with tempfile.TemporaryDirectory() as agent_dir:
        (Path(agent_dir) / "mcp.json").symlink_to(mcp_config)
        # a session of its own: a Ctrl-C must not end pi before the servers below it are found
        with subprocess.Popen(["pi", "mcp", "list", "--json"], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace", start_new_session=True,
                              env={**os.environ, "PI_CODING_AGENT_DIR": agent_dir, "PI_OFFLINE": "1"}) as p:
            try:
                out, err = p.communicate(timeout=MCP_WAIT)
            except BaseException as e:   # also Ctrl-C and SIGTERM: a killed pi does not stop the servers it started
                kill_descendants(p.pid)
                p.kill()
                if isinstance(e, subprocess.TimeoutExpired):
                    return f"its servers did not answer within {MCP_WAIT:.0f} s"
                raise
    try:
        found = json.loads(out)
        if p.returncode == 0:   # also without a server: the file is gone, or all of them are off
            return "" if any(s.get("enabled") for s in found["servers"]) else "no server of it is on"
        why = [f"{s['name']} ({s['state']})" for s in found["servers"] if s.get("enabled") and s["state"] != "connected"]
        why = ["not connected: " + ", ".join(why)] * bool(why) + ["wrong entries in the file"] * bool(found["errors"])
    except (ValueError, KeyError, TypeError):
        why = []
    log = save_log(out + err, log_dir)
    return ("; ".join(why)[:600] or f"`pi mcp list` failed (exit {p.returncode}): this needs a pi with MCP support") + (
        f"; pi's message is in {log} (it can quote a token: for the owner's eyes)")


def delegate(task: str, cwd: Path, port: int = 8080, context: int = 131072, thinking: str | None = "high",
             timeout: float = 3600, session: str | None = None, start_server: bool = True, loop_guard: bool = True,
             context_files: bool = True, append_system: str | None = None, model_id: str = "qwen4-35b-a3b",
             progress=None, exclude_tools: str | None = None, tool_timeout: float | None = None, retries: int = 0,
             log_dir: str | Path | None = None, build: str | None = None, idle_unload: int | None = None,
             native: bool = False, state_dir: str | None = None, api_key_file: str | None = None,
             note: str | None = None, skills: list[str] | None = None, mcp_config: str | None = None) -> dict:
    """One task for the local model. Returns the report dict (see `format_report`). A run stopped by the loop guard,
    by a hung tool call or by an answer cut at the output limit is started again up to `retries` times within the
    same `timeout`: at temperature 1.0 a loop is one sampled run's bad luck, and the files it changed stay. Every run's event stream is kept (`logs`).
    With `tool_timeout` None the limit of a tool call is a quarter of the time the run has left, at most TOOL_TIMEOUT,
    and a call that asks for more gets up to half of it; a number is used as it is.
    `build`, `idle_unload`, `native` and `state_dir` apply only to a server this call starts (`server_command`);
    `api_key_file` also reaches pi, which reads the file itself: only its path passes through here.
    When a tool limit is on, the prompt of every attempt says what it is and that exit code 137 is that limit.
    `note` ends the prompt of every attempt, after an empty line, with `{minutes}` replaced by the whole minutes the
    attempt has left (at least 1).
    `skills` (paths) and `mcp_config` (a file with `mcpServers`) are all the model gets beside pi's own tools: nothing of
    the user's own pi setup. A server that does not connect in the check ends the call before the model is asked
    anything; one that fails later is not noticed."""
    if not os.path.isdir(cwd):   # before a server is started for it
        return {"ok": False, "error": f"--cwd {cwd}: not a directory"}
    if not shutil.which("pi"):
        return {"ok": False, "error": "the pi coding agent is not installed (npm install -g @earendil-works/pi-coding-agent)"}
    if mcp_config and (why := mcp_problem(mcp_config, cwd, log_dir)):   # before a model is loaded
        return {"ok": False, "error": f"--mcp-config {mcp_config}: {why}"}

    def stranger() -> dict | None:
        why = foreign_server(port, model_id)
        return why and {"ok": False, "error": f"port {port} is taken by another server ({why}): stop it or pass another --port"}

    if refused := stranger():
        return refused
    from . import service
    try:
        up = server_ok(port) or (start_server and ensure_server(
            port, context, build=build, idle_unload=idle_unload, native=native, state_dir=state_dir,
            api_key_file=api_key_file))
    except service.PortError as e:
        return {"ok": False, "error": str(e)}
    if not up:
        if start_server and service.serves(port):   # waited for, none started: a second one would load the model twice
            return {"ok": False, "error": f"no Qwen4 server on port {port}: the login service did not answer: see "
                                          f"`redlite service status` and `redlite service logs` ({service.log_path()})"}
        started = f" (none answered; the log of one started here: {server_log(port)})" if start_server else ""
        return {"ok": False, "error": f"no Qwen4 server on port {port}{started}: start one with "
                                      f"`redlite serve --qwen4 --port {port}` (without Qwen4's llama.cpp, as in an "
                                      f"installed copy: `redlite delegate --native`, with --build NAME when needed)"}
    if refused := stranger():   # again: somebody else may have started it meanwhile
        return refused
    cwd = cwd.resolve()
    before_git, before, head = file_state(cwd)
    sess = None
    if session:
        sdir = private_state_dir() / "delegate-sessions"
        sdir.mkdir(parents=True, exist_ok=True)
        sess = (str(sdir), session)
    t0 = time.monotonic()
    prompt, retried, logs, total, tool_timeouts, max_repeat = task, [], [], dict.fromkeys(COUNTERS, 0), 0, 0
    last_write = None   # (seconds since t0, path) of the newest `write` or `edit`, over all attempts
    while True:
        left = max(1.0, timeout - (time.monotonic() - t0))
        with tempfile.TemporaryDirectory() as agent_dir:
            write_agent_dir(Path(agent_dir), port, context, api_key_file=api_key_file, mcp_config=mcp_config)
            limit, own = (min(TOOL_TIMEOUT, left / 4), left / 2) if tool_timeout is None else (tool_timeout, 0)
            sent = prompt
            if 0 < limit < float("inf"):   # in the user prompt: the system prompt must not change with the time left
                sent += "\n\n" + KILL_NOTE.format(n=int(limit),
                                                   own=" without a timeout of its own" if tool_timeout is None else "")
            if note:   # replace, not format: the text can hold other braces
                sent += "\n\n" + note.replace("{minutes}", str(max(1, int(left // 60))))
            cmd = pi_command(model_id, sent, thinking, sess, append_system, context_files, exclude_tools,
                             skills, bool(mcp_config))
            writes, since = [], time.monotonic() - t0
            text, rc, reason, killed = run_pi(cmd, cwd, agent_dir, left, loop_guard, progress, limit, own_limit=own,
                                              writes=writes)
        if writes:
            last_write = (since + writes[-1][0], writes[-1][1])
        logs.append(save_log(text, log_dir))
        report = read_pi_events(text)
        tool_timeouts += killed
        max_repeat = max(max_repeat, report["max_repeat"])
        for k in COUNTERS:
            total[k] += report[k]
        if rc == 0 and report["cut"]:
            rc, reason = STOP_CODES["answer cut"], "answer cut"
        if reason not in RETRY_WHY or len(retried) >= retries or timeout - (time.monotonic() - t0) < 60:
            break
        retried.append(reason)
        prompt = RETRY_NOTE.format(why=RETRY_WHY[reason]) + task
        if progress:
            progress(f"{time.monotonic() - t0:6.0f} s  stopped ({reason}): starting again ({len(retried)} of {retries})")
    if rc == 0 and report["model_error"]:
        hint = (" (the server refused the key: --api-key-file must name the file it was started with)" if api_key_file else
                " (the server asks for an API key: pass its key file with --api-key-file FILE)")
        rc, reason = 1, "the model request failed: " + report["model_error"][:200] + (
            hint if report["model_error"].startswith("401") else "")
    report.pop("answer")
    report.pop("cut")
    report.update(total)
    wall_s = round(time.monotonic() - t0, 1)
    report.update({
        "max_repeat": max_repeat, "retried": retried, "logs": logs,
        "last_write": last_write and {"path": last_write[1], "at_s": round(last_write[0], 1), "run_s": wall_s},
        "ok": rc == 0, "exit": rc, "wall_s": wall_s,
        "stopped": reason if rc in STOP_CODES.values() else "",
        "error": reason if rc != 0 and rc not in STOP_CODES.values() else "", "tool_timeouts": tool_timeouts,
        "changed": changed_files(cwd, before_git, before, head), "cwd": str(cwd), "session": session or "",
    })
    if moved := head_range(cwd, head):
        report["commits"] = moved
    return report


REVIEW_PROMPT = """You are reviewing work another engineer just did in this directory. Do not change any file.

The task they were given:
---
{task}
---

Check the result against every requirement of the task: read the code they wrote, run the tests or the verification
the task names, and try the edge cases the task mentions. Then answer in one of two ways, with nothing else:

- the single line `LGTM` when every requirement is met;
- or a numbered list of concrete defects, one per line: the file, what is wrong, and what the task requires instead.
  Only defects you verified. No style remarks, no suggestions beyond the task."""


def delegate_reviewed(task: str, cwd: Path, rounds: int = 1, review_thinking: str | None = "high", **kw) -> dict:
    """The offline supervised variant: the model does the task, then a second conversation with no memory of the
    first reviews the result against the task, and its list of defects goes back to the first. `rounds` reviews at most.
    `append_system`, `note`, `skills` and `mcp_config` are for the one who works, not for the one who reviews: a server's
    tool can change things outside the directory, where nobody would see it."""
    session = kw.pop("session", None) or f"auto-{int(time.time())}-{os.getpid()}"
    head = git_head(cwd)
    report = delegate(task, cwd, session=session, **kw)
    report["reviews"] = []
    total = report.get("wall_s", 0.0)
    for _ in range(rounds):
        if not report.get("ok"):
            break
        kw_review = {**kw, "thinking": review_thinking, "context_files": False, "exclude_tools": "edit,write",
                     "append_system": None, "note": None, "skills": None, "mcp_config": None}
        review = delegate(REVIEW_PROMPT.format(task=task), cwd, **kw_review)
        total += review.get("wall_s", 0.0)
        verdict = (review.get("final") or "").strip()
        tampered = review.get("changed") or []
        report["reviews"].append({"verdict": verdict[:4000], "wall_s": review.get("wall_s"), "ok": review.get("ok"),
                                  "stopped": review.get("stopped", ""),
                                  "error": review.get("error") or ("" if review.get("ok") or review.get("stopped")
                                                                   else f"pi exit {review.get('exit')}"),
                                  "pi_output_tokens": review.get("pi_output_tokens", 0), "changed": tampered})
        logs = report.get("logs", [])   # the last one stays the run that wrote `final`
        report["logs"] = logs[:-1] + review.get("logs", []) + logs[-1:]
        if not review.get("ok") or not verdict or verdict.splitlines()[0].strip().strip("`*. ").upper() == "LGTM":
            break
        written = report.get("last_write")
        fix = delegate("A reviewer checked your work against the task and found these defects. Fix each one, run the "
                       "verification again, and report what you changed.\n\n" + verdict, cwd, session=session, **kw)
        if "turns" not in fix:   # it never ran: the exit code of the run before it says nothing
            fix.update(exit=None, model_error=True)
        total += fix.get("wall_s", 0.0)
        for k in ("turns", "tool_calls", "tool_errors", "pi_output_tokens", "pi_input_tokens", "pi_cached_tokens",
                  "thinking_chars", "text_chars", "tool_timeouts"):
            report[k] = report.get(k, 0) + fix.get(k, 0)
        report["max_repeat"] = max(report.get("max_repeat", 0), fix.get("max_repeat", 0))
        for k in ("retried", "logs"):
            report[k] = report.get(k, []) + fix.get(k, [])
        report.update({k: fix[k] for k in ("ok", "exit", "stopped", "error", "model_error", "final", "closed", "commands",
                                           "last_write")
                       if k in fix})
        if written and "last_write" in fix and not fix["last_write"]:   # else the report would say no file was changed
            report["last_write"] = {**written, "before_review": True}
        report["commits"] = head_range(cwd, head) or ""   # the task's commits too, not only the fix's
        report["changed"] = sorted(set(report.get("changed", [])) | set(fix.get("changed", [])))
    report["wall_s"] = round(total, 1)
    return report


def capped(text: str, log: str) -> str:
    """The first 1400 and the last 600 characters of a text longer than REPORT_CHARS, and where the rest is."""
    if len(text) <= REPORT_CHARS:
        return text
    return (f"{text[:1400]}\n[... {len(text) - REPORT_CHARS} characters left out: the whole text is the last assistant "
            f"message in {log} ...]\n{text[-600:]}")


def listed(changed: list[str]) -> list[str]:
    return changed[:60] + ([f"... and {len(changed) - 60} more"] if len(changed) > 60 else [])


def format_report(r: dict) -> str:
    """The text a planner reads: short, the model's own summary first, then the facts it cannot fake."""
    if r.get("error") and "turns" not in r:
        return f"DELEGATE FAILED: {r['error']}"
    head = "DELEGATE DONE" if r["ok"] else {"timeout": "DELEGATE STOPPED: time limit reached",
                                            "loop": "DELEGATE STOPPED: the model's reasoning was looping",
                                            "tool call hung": "DELEGATE STOPPED: a tool call hung and did not return "
                                                              "after its command was killed",
                                            "answer cut": "DELEGATE STOPPED: the model's answer was cut at the output "
                                                          "limit before it finished"}.get(
                                                r.get("stopped", ""), f"DELEGATE FAILED: {r['error']}" if r.get("model_error")
                                                else f"DELEGATE FAILED: pi exit {r.get('exit')} {r.get('error', '')}")
    final = r.get("final") or ""
    if not final:
        final = "(no closing report: the model wrote no text)"
    elif r.get("stopped") == "answer cut":
        if len(final) > 600:      # not a report: the answer that was cut, raw
            final = f"(the cut answer, {len(final)} characters; its end:)\n..." + final[-600:]
    else:
        final = capped(final, (r.get("logs") or ["the run's event log"])[-1])
        if not r.get("closed", True):
            final = ("(no closing report: the run ended without a final message; the last text the model wrote "
                     "follows)\n" + final)
    lines = [head, "", "## The local model's report", final, "",
             f"## Files changed ({len(r['changed'])})"]
    lines += listed(r["changed"]) or ["(none)"]
    if r.get("commits"):
        lines.append(f"HEAD moved during the run: {r['commits']}")
    if r.get("stopped") == "timeout" and "last_write" in r:
        unseen = "(changes made by shell commands are not seen)."
        if w := r["last_write"]:
            at, run = round(w["at_s"]), round(w["run_s"])
            path = w["path"].replace("\n", " ")
            if w.get("before_review"):   # its times are those of the run before that review
                lines.append(f"The last write or edit before the last review was {path}, {at} s into a run of {run} s; "
                             f"the fix after that review made none {unseen}")
            else:
                lines.append(f"The last write or edit was {path}, {at} s into a run of {run} s: none in the last "
                             f"{run - at} s {unseen}")
        else:
            lines.append(f"The worker's write and edit tools changed no file {unseen}")
    if "commands" in r:
        lines += ["", "## Last commands"]
        lines += [f"- {c['status']}: {c['command']}" for c in r["commands"]] or ["(the worker ran no command)"]
    for i, rev in enumerate(r.get("reviews", []), 1):
        lines += ["", f"## Review {i} (a second conversation of the same model)"]
        if not rev.get("ok", True):   # its last text is not a verdict
            why = " ".join((rev.get("stopped") or rev.get("error") or "unknown").split())
            lines.append(f"(the review did not finish: {why}; the work is NOT reviewed; its last text follows)")
        lines.append(rev["verdict"] or "(no verdict)")
        if changed := rev.get("changed"):
            lines += [f"(the reviewer changed {len(changed)} file(s) itself)", *listed(changed)]
    lines += ["", "## Run", f"{r['wall_s']} s, {r['turns']} turns, {r['tool_calls']} tool calls ({r['tool_errors']} failed), "
              f"{r['pi_output_tokens']} tokens written, {r['thinking_chars']} characters of reasoning"
              + (f", {r['tool_timeouts']} tool call(s) killed after the tool timeout" if r.get("tool_timeouts") else "")
              + (f", started again {len(r['retried'])} time(s) after a stop ({', '.join(r['retried'])})" if r.get("retried") else "")
              + (f", session {r['session']} (pass --session {r['session']} to continue it)" if r.get("session") else "")]
    return "\n".join(lines)
