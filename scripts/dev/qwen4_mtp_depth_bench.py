#!/usr/bin/env python3
"""dev87: MTP depth 1 against depth 2 (--mtp-pmin 0.9) in redlite-qwen4-server on eight kinds of request, greedy;
dev88: or two values of one environment variable (--ab) at the setting of `redlite serve --qwen4 --native`.

    python3 scripts/dev/qwen4_mtp_depth_bench.py MODEL --ple TABLE --out DIR [--rounds 3] [--only TEXT] [--bin DIR] [--ab VAR[=V0,V1]]

One server at a time (cache 18432 MiB, context 32768); each server answers the requests once (400 tokens at most), then
stops. A discarded warm-up server, then the two alternate (1 2, 2 1, 1 2), 30 s apart. Decode tok/s and the MTP
counters come from the server's own log lines. The answers (text, reasoning, tool calls without their ids) must be the
same in every run. --only keeps the requests whose name contains TEXT. Development only: needs the real model.
"""
import argparse
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from server_check import post  # noqa: E402

CODE = ("Write a complete Python module that implements an interval tree with insert, delete and overlap "
        "query, with docstrings and a unittest class. Output only the code.")
PROSE = ("Explain, in plain prose without lists, how a mixture-of-experts language model routes a token "
         "through its layers and why only a few experts run for each token.")


def fn(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}


TOOLS = [
    fn("read", "Read a file from the project. Returns its text with line numbers.",
       {"path": {"type": "string", "description": "Path relative to the project root"}}, ["path"]),
    fn("bash", "Run a shell command in the project root and return its output.",
       {"command": {"type": "string"}, "timeout": {"type": "integer", "description": "Seconds"}}, ["command"]),
    fn("edit", "Replace one exact occurrence of old_text in a file with new_text.",
       {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, ["path", "old_text", "new_text"]),
    fn("write", "Create or overwrite a file with the given content.",
       {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
]
AGENT_SYS = ("You are a coding agent working in a Python repository. Use the tools to read files, run commands and edit "
             "code. Make the smallest change that does the task, then run the tests. Reply with tool calls until the "
             "task is done, then a short summary.")
PLANNER = (ROOT / "redlite/planner.py").read_text()
RUNNER = (ROOT / "redlite/runner.py").read_text()
SMALL = "\n".join((ROOT / "redlite/telemetry.py").read_text().splitlines()[:140])


def call(i, name, args):
    return {"id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


AGENT = [
    {"role": "system", "content": AGENT_SYS},
    {"role": "user", "content": "plan_for() should refuse a context above 262144 with a clear ValueError. Add that check and a unit test."},
    {"role": "assistant", "content": "", "tool_calls": [call(1, "read", {"path": "redlite/planner.py"})]},
    {"role": "tool", "tool_call_id": "call_1", "content": PLANNER},
    {"role": "assistant", "content": "", "tool_calls": [call(2, "read", {"path": "redlite/runner.py"})]},
    {"role": "tool", "tool_call_id": "call_2", "content": RUNNER},
]

REQS = [
    ("code", {"messages": [{"role": "user", "content": CODE}], "reasoning_effort": "off"}),
    ("prose", {"messages": [{"role": "user", "content": PROSE}], "reasoning_effort": "off"}),
    ("code, thinking", {"messages": [{"role": "user", "content": "Write a C function that splits one CSV line into fields, "
                        "with double-quoted fields and doubled quotes inside them. Then show a small main that tests it."}]}),
    ("italian", {"messages": [{"role": "user", "content": "Spiega in italiano, in tre paragrafi, come funziona un garbage "
                 "collector generazionale e perché conviene separare gli oggetti giovani da quelli vecchi."}], "reasoning_effort": "off"}),
    ("agent turn, 2 files read, thinking", {"messages": AGENT, "tools": TOOLS}),
    ("rewrite a file with type hints", {"messages": [{"role": "user", "content": "Rewrite this Python file completely, "
                                        "adding type hints to every function. Output only the code.\n\n" + SMALL}], "reasoning_effort": "off"}),
    ("json extraction", {"messages": [{"role": "user", "content": "Extract every person, organization, date and amount of "
                         "money from the text below into a JSON object with four arrays. Output only JSON.\n\nOn 3 March 2021 "
                         "Maria Keller of Northwind Trading signed a 4.2 million euro supply contract with Aldo Rinaldi, who "
                         "represented Fabbrica Rinaldi SpA. A second tranche of 1.1 million euros was agreed for 15 September "
                         "2021, when Jonas Weber from Keller's team and Lucia Ferri of the Banca del Tirreno met in Livorno. "
                         "Ferri confirmed a credit line of 750,000 euros on 2 October 2021."}], "reasoning_effort": "off"}),
    ("logic puzzle, thinking", {"messages": [{"role": "user", "content": "Five houses in a row are painted five different "
                                "colors. The green house is immediately left of the white one. The red house is at one end. "
                                "The blue house is next to the red one. The yellow house is not next to the blue one. "
                                "Give every possible order and explain how you found them."}]}),
]


def variants(ab):
    """The two configurations that alternate: (label, server arguments after --mtp, environment)."""
    if ab:   # one variable, at the setting of `redlite serve --qwen4 --native` (redlite/runner.py)
        var, _, values = ab.partition("=")
        return [(f"{var}={v}", ["--mtp-depth", "2", "--mtp-pmin1", "0.7"], {var: v}) for v in (values or "0,1").split(",")]
    return [("Depth 1", [], {}), ("Depth 2", ["--mtp-depth", "2"], {})]


def run_server(args, reqs, variant, out: Path):
    log = open(out, "w")
    cmd = [str(Path(args.bin) / "redlite-qwen4-server"), args.model, "--port", "0", "--cache-mib", "18432",
           "--context", "32768", "--mtp"] + (["--ple", args.ple] if args.ple else []) + variant[1]
    srv = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log, text=True, env={**os.environ, **variant[2]})
    assert srv.stdout is not None
    m = re.search(r":(\d+) ", srv.stdout.readline())
    if not m:
        srv.kill()
        sys.exit(f"server did not start, see {out}")
    port = int(m.group(1))
    texts = []
    try:
        for name, body in reqs:
            st, data = post(port, {**body, "temperature": 0, "max_tokens": 400})
            if st != 200:
                sys.exit(f"{name}: HTTP {st} {data[:300]!r}")
            msg = json.loads(data)["choices"][0]["message"]
            for c in msg.get("tool_calls") or []:
                c.pop("id", None)   # it carries the request's time
            texts.append(json.dumps(msg, sort_keys=True))
    finally:
        srv.send_signal(signal.SIGINT)
        srv.wait(timeout=60)
        log.close()
    rows = []
    for line in out.read_text().splitlines():
        m = re.search(r"prefill (\d+) tok .*decode (\d+) tok [\d.]+ ms \(([\d.]+) tok/s\)", line)
        if m:
            rows.append({"prompt": int(m.group(1)), "gen": int(m.group(2)), "tps": float(m.group(3)), "mtp": ""})
        m = re.search(r"MTP(?: depth 2)?: (.*)", line)
        if m and rows and "draft head" not in line:
            rows[-1]["mtp"] = m.group(1)
    assert len(rows) == len(reqs), (len(rows), out)
    return texts, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--ple")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--only")
    ap.add_argument("--bin", default=str(ROOT / ".deps" / "redmetal"))
    ap.add_argument("--ab", metavar="VAR[=V0,V1]", help="compare two values of an environment variable (0 and 1) at the "
                    "launcher's setting instead of the two depths")
    args = ap.parse_args()
    var = variants(args.ab)
    if len(var) != 2:
        ap.error("--ab takes two values")
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    reqs = [r for r in REQS if not args.only or args.only in r[0]]
    if subprocess.run(["pgrep", "-x", "redlite-qwen4-server|llama-server|redlite-qwen4"], capture_output=True).returncode == 0:
        sys.exit("another model process is running")
    res = {1: [], 2: []}
    ref = None
    mismatches = 0
    run_server(args, reqs, var[0], outdir / "warmup.log")   # discarded
    for r in range(args.rounds):
        for v in ((1, 2) if r % 2 == 0 else (2, 1)):
            time.sleep(30)
            texts, rows = run_server(args, reqs, var[v - 1], outdir / f"r{r}_v{v}.log")
            if ref is None:
                ref = texts
            for i, t in enumerate(texts):
                if t != ref[i]:
                    mismatches += 1
                    print(f"TEXT MISMATCH round {r} {var[v - 1][0]} request {reqs[i][0]}")
            res[v].append(rows)
            print(f"round {r} {var[v - 1][0]}: " + " ".join(f"{x['tps']:.1f}" for x in rows), flush=True)
    one, two = var[0][0], var[1][0]
    print(f"\n| Request | Prompt tokens | Generated | {one} tok/s | {two} tok/s | {two} over {one} | {one} counters | {two} counters |")
    print("|---|---|---|---|---|---|---|---|")
    ratios = []
    for i, (name, _) in enumerate(reqs):
        a = [rr[i]["tps"] for rr in res[1]]
        b = [rr[i]["tps"] for rr in res[2]]
        ma, mb = statistics.median(a), statistics.median(b)
        ratios.append(mb / ma)
        print(f"| {name} | {res[1][0][i]['prompt']} | {res[1][0][i]['gen']} | {' / '.join(f'{x:.2f}' for x in a)} | "
              f"{' / '.join(f'{x:.2f}' for x in b)} | {100 * (mb / ma - 1):+.1f} % | {res[1][0][i]['mtp']} | {res[2][0][i]['mtp']} |")
    print(f"\ngeometric mean of {two} over {one}: {100 * (statistics.geometric_mean(ratios) - 1):+.2f} %; "
          f"answers that differ from the first run's: {mismatches}")
    keys = ("first", "second") if args.ab else ("depth1", "depth2")
    json.dump({"requests": [n for n, _ in reqs], **({"ab": args.ab} if args.ab else {}), keys[0]: res[1], keys[1]: res[2],
               "mismatches": mismatches}, open(outdir / "result.json", "w"), indent=1)
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
