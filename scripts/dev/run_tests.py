#!/usr/bin/env python3
"""dev89: the test files side by side, one process each: run_tests.py [-j N] [--dir DIR] [PATTERN].

The tests wait more than they compute. Each file is `python -m unittest discover -s DIR -p FILE -v`, and its output
comes out whole when it ends, after a line "== FILE (S s)". What failed is said again at the end, for a reader who
sees only the end of the log (the hosted CI). The last line counts them all. Exit 0, 1 (a file failed or ran no
test), 2 (no file matches), 130 / 143 / 129 (Ctrl-C / TERM / HUP: every child is ended first, and what the running
files had written is printed).
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# longest first; a wrong order costs only time
LONGEST = ("test_gpu_job.py", "test_native_server_idle.py", "test_native_server_clients.py", "test_worker.py",
           "test_native_server_clients2.py", "test_native_server_anthropic.py", "test_xhard_run.py",
           "test_release_script.py", "test_service.py", "test_agent_eval.py")
# these run alone, after the others have ended. A file that turns out unstable side by side goes here, with the
# reason; its deadlines are not made longer
SERIAL = ("test_gpu_job.py",        # it times windows of milliseconds
          # it takes a free port, closes it and asks the launcher for it: another process took it once in ten runs
          "test_native_cli_options.py")
GRACE = 5.0   # seconds from a signal to SIGKILL


def say(data: bytes) -> None:
    sys.stdout.buffer.write(data if data.endswith(b"\n") else data + b"\n")
    sys.stdout.buffer.flush()


def signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):   # macOS: EPERM when only zombies are left
        pass


def descendants() -> list:
    """Every process below this one, also those in a session of their own."""
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
    below = {}
    for line in out.splitlines():
        pid, parent = map(int, line.split())
        below.setdefault(parent, []).append(pid)
    found = list(below.get(os.getpid(), []))
    for pid in found:   # grows as it goes
        found += below.get(pid, [])
    return found


def show(name: str, started: float, out) -> bytes:
    out.seek(0)
    data = out.read()
    out.close()
    say(f"== {name} ({time.monotonic() - started:.0f} s)".encode())
    if data:
        say(data)
    return data


def counts(data: bytes) -> tuple:
    """(tests, skipped) of unittest's last lines; (0, 0) when it never got there."""
    ran = list(re.finditer(rb"^Ran (\d+) tests? in ", data, re.M))
    if not ran:
        return 0, 0
    skipped = re.search(rb"^(?:OK|FAILED|NO TESTS RAN) \(.*?skipped=(\d+)", data[ran[-1].end():], re.M)
    return int(ran[-1][1]), int(skipped[1]) if skipped else 0


def stop(running: dict) -> None:
    """SIGINT to each file's process group, SIGTERM to what left the group; SIGKILL to what is left after GRACE."""
    others = descendants()
    groups = [p.pid for p in running]
    for pid in others:
        try:
            if os.getpgid(pid) not in groups:
                os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    for pid in groups:
        signal_group(pid, signal.SIGINT)
    end = time.monotonic() + GRACE
    while time.monotonic() < end and any(p.poll() is None for p in running):
        time.sleep(0.05)
    for pid in groups:
        signal_group(pid, signal.SIGKILL)
    for pid in others + descendants():
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    for p, (name, started, out) in running.items():
        p.wait()
        show(name, started, out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the test files side by side.")
    ap.add_argument("-j", type=int, default=min(4, os.cpu_count() or 1), help="files at a time (default %(default)s)")
    ap.add_argument("--dir", default="tests")
    ap.add_argument("pattern", nargs="?", default="test*.py")
    args = ap.parse_args()
    # ponytail: top folder only; discover also walks packages below it, and there are none
    files = sorted((p.name for p in Path(args.dir).glob(args.pattern)),
                   key=lambda n: (LONGEST.index(n) if n in LONGEST else len(LONGEST), n))
    if not files:
        print(f"run_tests: no file matches {args.pattern} in {args.dir}", file=sys.stderr)
        return 2

    got = []
    signals = [signal.SIGINT, signal.SIGTERM]
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:   # nohup
        signals.append(signal.SIGHUP)
    for sig in signals:
        signal.signal(sig, lambda signum, _frame: got.append(signum))

    tests = skipped = 0
    failed, running = {}, {}
    for waiting, jobs in (([n for n in files if n not in SERIAL], max(1, args.j)),
                          ([n for n in files if n in SERIAL], 1)):
        while (waiting or running) and not got:
            while waiting and len(running) < jobs:
                name = waiting.pop(0)
                out = tempfile.TemporaryFile()   # not a pipe: a process the file leaves behind cannot hold us
                p = subprocess.Popen([sys.executable, "-m", "unittest", "discover", "-s", args.dir, "-p", name, "-v"],
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                     start_new_session=True)   # a group of its own, to end what it started
                running[p] = (name, time.monotonic(), out)
            time.sleep(0.05)
            for p in [p for p in running if p.poll() is not None]:
                signal_group(p.pid, signal.SIGKILL)   # what the file left behind
                name, started, out = running.pop(p)
                data = show(name, started, out)
                ran, skips = counts(data)
                tests += ran
                skipped += skips
                if p.returncode or not ran:
                    first = data.find(b"\n" + b"=" * 70 + b"\n")   # unittest's list of failures
                    failed[name] = data[first + 1:] if first >= 0 else b"\n".join(data.splitlines()[-20:])
                    say(f"run_tests: {name}: exit {p.returncode}, {ran} tests".encode())
    if got:
        stop(running)
        say(f"run_tests: stopped by {signal.Signals(got[0]).name}".encode())
        return 128 + got[0]
    for name, data in sorted(failed.items()):
        say(f"run_tests: {name} failed:".encode())
        say(data)
    result = "FAILED: " + " ".join(sorted(failed)) if failed else "OK"
    say(f"run_tests: {len(files)} files, {tests} tests, {skipped} skipped, {result}".encode())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
