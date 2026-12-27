# dev89 plan, track N: what a 24 GiB Mac must show

> **For the implementer:** read sections 4 and 5 of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) first, then this
> page up to "WP list", then only your work package. One work package at a time, in the order of the list.

**Goal:** when somebody with a 24 GiB Mac gives the project an hour, that hour produces a verdict and numbers that can
be published. Until then nothing in the pages says more about 24 GiB than what was measured there.

**The fact behind the whole track.** The project has no 24 GiB Mac since 2026-12-20. Every 24 GiB number it owns was
measured on an Apple M4 Pro 24 GiB before that day, the newest on 2026-10-09 with release 0.9.5. The only machine is
an Apple M4 Max 48 GiB (macOS 27.3.1). Nothing in this track can be called measured, validated or tried on 24 GiB
until the runbook of N5 has run on such a Mac. A faked 24 GiB Mac shows what the launcher chooses, not how the engine
behaves.

## Where this comes from

Lens `24gib` of the study of 2026-12-27 (`.deps/dev89/study/24gib_findings.md`, not in git): 12 items, all confirmed
by the second reader with corrections. Four of them (24G-1, 24G-5, 24G-6, 24G-7) are in [track
L](REDLITE_DEV89_PLAN_L_LAUNCHER.md). Line numbers are those of 2026-12-27 (commit `18658f5`); search for the quoted
string beside each. No statement below rests on a run on 24 GiB. "Ran" means a dry run or a planner call on the M4
Max.

Names used on this page: **REF** = `models/Qwen_Qwen3-Next-80B-A3B-Instruct-IQ2_XXS.gguf` (19,298,972,128 bytes),
**ISTA** = `models/qwen4/ISTA-IQ3_S/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`,
**TABLE** = `models/qwen4/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf`,
**the GPU limit** = `sysctl iogpu.wired_limit_mb` (0 = the macOS default).

## WP list

1. **N1** `fake_mac.sh`: a simulated smaller Mac for the launcher, with a test (24G-8, first half). S.
2. **N2** The regression suite asks the launcher's rule, not the RAM, what it can run (24G-3). S to M.
3. **N3** Reference hashes: a verdict without llama.cpp (24G-9). S. Same branch and same GPU run as N2.
4. **N4** The session script: today's default, Qwen4, PASS or FAIL, one result file (24G-4). M.
5. **N5** The runbook for a tester, in full below (24G-2). S to M. The track's product.
6. **N6** The 24 GiB statements of the pages (24G-12). S. After track L's L1, with P1 of
   [track P](REDLITE_DEV89_PLAN_P_PAGES.md).
7. **N7** Uncached expert reads of Qwen4 on the M4 Max: an experiment with a stop rule (24G-8, second half). S.
8. **N8** Two honest sentences: what "field validation" is, and what a 24 GiB Mac can hold (24G-10, 24G-11). S.

The second reader ranks the session script, the suite and the hashes before the shim. The shim comes first here
because the tests of N2 and N4 and the rehearsal of N4 use it. N8 depends on nothing and may be done at any time.

---

## N1: `fake_mac.sh`, a simulated smaller Mac for the launcher

- **Source:** 24G-8 (first half). **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** none.

**What is wrong today.** What the launcher chooses on 24 GiB can only be seen with a hand-made trick. `_sysctl` in
`redlite/hardware.py` looks `sysctl` up in PATH, so a script of that name put first in PATH is enough; the native
code reads neither `hw.memsize` nor the RAM size (grep of `native/`: no hit). Ran with such a script: `redlite
doctor` prints `RAM           : 24.00 GiB`, and `serve --qwen4 ista-iq3s --native --dry-run` prints `context 65536,
expert cache 4096 MiB, MTP off, K/V f32`. The study's script answers "Apple M4 Pro", so `small_mac_ab.sh` run under
it printed `machine: Apple M4 Pro 24 GiB` on the M4 Max: a log that claims a Mac that is gone.

**Files.**
- Create `scripts/dev/fake_mac.sh`.
- Create `tests/test_fake_mac.py`.

**Decisions.**
- Usage: `scripts/dev/fake_mac.sh [--ram GIB] [--wired MIB] [--chip NAME] COMMAND ARGS...`. Defaults: 24, 0, and the
  chip string `SIMULATED 24 GiB (real: Apple M4 Max)`, built from the RAM asked for and the real brand string.
- It writes an executable `sysctl` into a `mktemp -d` folder, puts that folder first in PATH, runs COMMAND as a child
  (not `exec`), removes the folder on exit with a trap, and returns COMMAND's exit code.
- The fake `sysctl` answers only the form `-n NAME` with NAME one of `hw.memsize` (GIB x 1073741824),
  `machdep.cpu.brand_string` and `iogpu.wired_limit_mb`. Everything else goes to `/usr/sbin/sysctl "$@"`.
- `--chip "Apple M4 Pro"` exists for dry runs of the special case of that chip in `redlite/planner.py` only. The help
  says: `never record anything with --chip`.
- No COMMAND, an unknown option, or a value that is not a whole number: usage on stderr, exit 2. Not macOS:
  `fake_mac.sh: macOS only`, exit 2.
- The header comment says what it cannot show: GPU memory limits, swap, SSD reads, speed.

**Steps.**
- [ ] Write `tests/test_fake_mac.py`, skipped unless `sys.platform == "darwin"`. In a temporary folder make empty
  executables `redlite-generate`, `redlite-server`, `redlite-qwen4-server`, `redlite-qwen4` (put in PATH: `_native`
  in `redlite/runner.py` falls back to PATH) and a models folder (`REDLITE_MODELS`) with empty files named
  `Qwen3-Next-80B-A3B-Instruct-RedLite-F2.gguf`, `Qwen3-Coder-Next-RedLite-CF2.gguf`, and ISTA and TABLE at the paths
  above without `models/`. HOME is temporary. Every command is `bash scripts/dev/fake_mac.sh bin/redlite ...`; look
  for the text in stdout and stderr together:
  - `test_doctor`: `RAM           : 24.00 GiB` and `SIMULATED 24 GiB (real: `.
  - `test_chat`: `chat --dry-run --prompt x` has `--cache-mib 4096` and ends in `--lookup`.
  - `test_coder`: `serve --native --coder --context 65536 --dry-run` has `--context 65536 --cache-mib 4096 --lookup`.
  - `test_qwen4_native`: `serve --qwen4 ista-iq3s --native --dry-run` has `context 65536, expert cache 4096 MiB, MTP
    off`.
  - `test_48`: the same with `--ram 48` has `context 131072, expert cache 18432 MiB, MTP on`.
  - `test_exit_code_and_cleanup`: `fake_mac.sh sh -c 'command -v sysctl; exit 7'` returns 7, and the printed file no
    longer exists.
  - `test_usage`: no command, and `--ram x true`, return 2.
- [ ] Run `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_fake_mac.py' -v`: it fails with
  `No such file or directory` for `scripts/dev/fake_mac.sh`.
- [ ] Write the script; the same command ends in `OK`.
- [ ] Add one line to the command list of `CLAUDE.md`. Commit `dev89: a simulated smaller Mac for the launcher`.
- [ ] Final: `$GPU scripts/dev/local_ci.sh`.

**Must not change:** `redlite/hardware.py`. The launcher must not know that it is being simulated.

**Done when:** the test file is `OK`, and `scripts/dev/fake_mac.sh ./bin/redlite doctor` prints
`Chip          : SIMULATED 24 GiB (real: ...)`.

**Not known:** whether the hosted macOS runner answers `machdep.cpu.brand_string` with an Apple name. The tests look
only for `real: `, so it does not matter.

---

## N2: the regression suite asks the launcher's rule what it can run

- **Source:** 24G-3. **Size:** S to M. **GPU:** the full suite once on the M4 Max, about 9 minutes.
  **Depends on:** N1. **Owner:** none.

**What is wrong today** (read, except the last line).
- `scripts/regress_m4.sh` has four gates `"$(sysctl -n hw.memsize)" -ge 42949672960` (lines 131, 168, 180, 269). But
  `redlite chat` keeps every expert resident on a 24 GiB Mac once the GPU limit is raised. The suite therefore skips
  GPU routing, MTP, the two-row verify and `--parallel` on the only class of Mac that needs the limit.
- The block at 131 (`== GPU-routed decode`) and the check at 269 are skipped without any line; the other two say
  `< 40 GiB`, not that the limit is not raised.
- `scripts/dev/quick_parity.sh` has no gate: `--cache-mib full` twice, also at the default limit of a 24 GiB Mac.
- Ran: `native_defaults` on the real REF file under a faked 24 GiB says bounded at limit 0 and full at 21741.

**Files.**
- Create `scripts/dev/suite_plan.py` and `tests/test_suite_plan.py`.
- Change `scripts/regress_m4.sh` (search `42949672960`, `QUICK=0`, `mkdir -p "$LOG"`, `skip()`).
- Change `scripts/dev/quick_parity.sh` (search `--cache-mib full`).

**Decisions.**
- `scripts/dev/suite_plan.py MODEL` prints exactly three lines, tab-separated: `KEY<TAB>0|1<TAB>REASON`, REASON empty
  when 1. It has a function `plan(ram_bytes, wired_mib, residency) -> dict[str, tuple[bool, str]]` that the test calls
  without a file. It imports `detect`, `gpu_wired_limit_mib` and the planner; it computes nothing of its own.
- The keys, and the need each is judged by (`native_full_residency_mib` / `native_full_residency_fits`):

  | KEY | context | chunk | MTP | need of REF, computed |
  |---|---|---|---|---:|
  | `full` | 8192 | 2048 | no | 19941 MiB |
  | `pair` | `native_plan_context(8192, 2)` | 2048 | no | 20397 MiB |
  | `mtp` | 4096 | 2048 | yes | 21536 MiB |

  `full` decides `engine.parity.gpu_routed`, `engine.verify_full`, `server.rewind_greedy`, `server.lookup_greedy`,
  `generate.lookup_greedy` and `logits.long_context_full_residency`; `pair` decides `engine.pair` and
  `server.parallel_greedy`; `mtp` decides `generate.mtp_greedy`. 8192 is the context `server_rewind_check.py` asks
  for. 21536 is what `gpu-limit` sets today with the MTP head there.
- With the limit at 0, a Mac below `NATIVE_FULL_RESIDENCY_MIN_RAM_GIB` is 0 for all three, as in `native_defaults`;
  above it `native_full_residency_fits` decides.
- The reasons, word for word: `GPU limit not raised: redlite gpu-limit` (limit 0, RAM below 40 GiB); `needs a GPU
  limit of N MiB, it is W: redlite gpu-limit`; `does not fit in 70 % of this Mac's RAM` (limit 0, 40 GiB or more; it
  applies to IQ3_XXS on 40 GiB and IQ3_M on 48 GiB, which today are tried and may run out of memory); `the expert
  payload of the file could not be read`.
- `regress_m4.sh` gets a real option loop after MODEL: `--quick`, `--plan`; anything else is the usage and exit 2.
  `--plan` exits 0 before the `mkdir` and before the build, and prints one line per gated check, `RUN   NAME` or
  `SKIP  NAME  (REASON)`, nine in all. `generate.mtp_greedy` without the head file: `(no MTP head file)`.
  `logits.long_context_full_residency`: `(no llama.cpp oracle)` without the library, `(--quick)` with that option.
  When several reasons apply, the planner's comes first, then the missing file, then `--quick`.
- In a real run every gated check that does not run calls `skip NAME REASON`. The missing oracle becomes one counted
  skip named `oracle`, with today's text as its reason.
- `quick_parity.sh`: when `full` is 0 the two checks that use it print `SKIP  NAME  (REASON)` and do not set `FAIL`.
- `suite_plan.py` failing (no Python, an exception) ends the suite with exit 2: a suite that skips by accident is the
  defect this package removes.

**Steps.**
- [ ] Write `tests/test_suite_plan.py`. Part 1 calls `plan` with `NativeResidency(17316, 1141830112)` (REF's real
  values): 24 GiB and limit 0: all False, reason `GPU limit not raised: redlite gpu-limit`; 24 GiB at 19749: all False
  and `full` says `needs a GPU limit of 19941 MiB, it is 19749: redlite gpu-limit`; at 20521: full and pair True, mtp
  False; at 21536: all True; 48 GiB and limit 0: all True; 36 GiB and limit 0: all False; residency `None`: all False
  with the payload reason.
- [ ] Part 2 (skipped unless `sys.platform == "darwin"`: the suite exits 2 on Linux before it reads an option, and the
  Linux CI runs every test file) runs the shell in a temporary tree, as `tests/test_xhard_run.py` does (`setUp` copies
  the script and puts fakes beside it): copy `regress_m4.sh`, put a fake `scripts/dev/suite_plan.py` that prints the
  three lines of `$FAKE_PLAN`, and an empty model file. `--plan` with all 1 and the oracle library and head present
  prints nine `RUN` lines; with all 0, nine `SKIP` lines; no `.deps/regress*` folder exists afterwards; an unknown
  option is exit 2. An empty model cannot test this through the real planner: its payload is unreadable, so the answer
  is always 0.
- [ ] Run `... -p 'test_suite_plan.py' -v`: it fails, `No such file or directory` and `ModuleNotFoundError`.
- [ ] Write `suite_plan.py`, then change the two scripts. The run ends in `OK`.
- [ ] `bash -n scripts/regress_m4.sh scripts/dev/quick_parity.sh`; `scripts/regress_m4.sh models/... --plan` on the M4
  Max prints nine `RUN` lines (the oracle and the head are there).
- [ ] Commit `dev89: the regression suite runs what the GPU limit allows and names what it skips`.
- [ ] Do N3 on the same branch, then the GPU runs of N3 (they are also this package's).

**Must not change:** the set of checks on the 48 GiB Mac with the oracle and the head: `pass=60 fail=0 skip=0`. The
names of the checks, the log paths, exit code 3 on a failure, `REDLITE_REGRESS_LOG`, `REDLITE_LLAMA_DIR`,
`REDLITE_MTP`.

**Done when:** `regression summary: pass=60 fail=0 skip=0` on the M4 Max, and
`scripts/dev/fake_mac.sh scripts/regress_m4.sh REF --plan` prints nine `SKIP` lines with the reason above.

**Not known:** whether these needs hold on a real 24 GiB Mac: they are the launcher's formula, fitted on the M4 Max.
Step 7 of the runbook tells. If a check runs out of memory there, raise its row of the table, not the formula.

---

## N3: reference hashes, a verdict without llama.cpp

- **Source:** 24G-9. **Size:** S. **GPU:** the full suite twice on the M4 Max, about 18 minutes, one of them N2's.
  **Depends on:** N2. **Owner:** none.

**What is wrong today.** The pinned llama.cpp runs out of GPU memory at the default limit of a 24 GiB Mac (`OOM_WHY`
in the suite; three failures for that reason in `benchmarks/m4pro-24gb-2026-10-02.json`). That session compared four
outputs with the M4 Max's instead, by hand. The four files exist only in `.deps/regress` of the owner's Mac, which
git ignores, and the suite writes them only inside the block `if [[ -f "$LLAMA_DIR/build/bin/libllama.dylib" ]]`:
without an oracle they are never made. Checked twice with `shasum -a 256` on the files of 2026-12-26 18:18:

```text
native.bin                  4bee21042e461bd4c709c7cfd06596c287cc69217fa470f39cf3f79f6205a291
native.long.bin             4df1ec0b80221c48829690d06f627d8244d7b78b15792e3b79001ad71d62dabe
gen.native.txt              0c88da9cdcd8611185527a79f403b1249859be4a1c86006a36598ff3184cc581
tokenize.corpus.native.txt  910492ae4c7d16943ed1bb983c6cbef6feb1daa17f14698e8abae675906a8130
```

The first, third and fourth were the same in three `--quick` runs of that day at other commits: the file will not
change every week.

**Files.**
- Create `tests/fixtures/regress_iq2_xxs.json`, `scripts/dev/compare_hashes.py`, `tests/test_compare_hashes.py`.
- Change `scripts/regress_m4.sh`: search `native.bin`, `gen.native.txt`, `tokenize.corpus.native.txt`,
  `native.long.bin`.

**Decisions.**
- The fixture is JSON: `{"model_bytes": 19298972128, "chip": "Apple M4 Max", "commit": ..., "date": ..., "sha256":
  {the four names}, "greedy_ids": [the integers of gen.native.txt]}`: 43 today, the 19 of the prompt first. No path,
  no user name. `commit` and `date` are those of the run of this package, not of 2026-12-26: which commit was checked
  out then is not recorded.
- The suite makes the four files before the oracle block, with today's commands word for word, in a section
  `== reference outputs ==`; the oracle block only reads them. `native.long.bin` only without `--quick`. The variables
  these commands use (`CORPUS`, `LONG_IDS`, `LONG_N`) move with them. The section first deletes the four files: a
  failed command must print `MISSING`, not `SAME` for the file of an earlier run.
- `compare_hashes.py FIXTURE DIR MODEL` prints one line per file:
  - `SAME       NAME`
  - `DIFFERENT  NAME  (from Apple M4 Max at COMMIT, DATE)`; for `gen.native.txt` also `, first at token N` (N counts
    from 0).
  - `MISSING    NAME`.
  - A model of another size: `not compared: this is not the reference file (BYTES bytes, expected 19298972128)`, exit
    0.
- Exit 1 only when `tokenize.corpus.native.txt` is different: token ids are exact on every chip. Logits may differ on
  another GPU family, and greedy ids flip at a near-tie, so those are information. Exit 2 on a bad call.
- The suite runs it only for the reference file (`MODEL_BASE`, as for `DEFAULT_LOG`), prints its lines, counts nothing
  for `SAME`, and on exit 1 records one failure named `tokenize.corpus_vs_reference`. So 60 stays 60.
- A native change that moves the outputs on purpose updates the fixture in the same commit. Say so in the script's
  header and in `CLAUDE.md`, next to the line of `regress_m4.sh`.
- Standard library only: `compare_dumps.py` needs numpy, which a tester does not have.

**Steps.**
- [ ] `tests/test_compare_hashes.py` with a small fixture and small files in a temporary folder: all the same (four
  `SAME`, exit 0); one byte of `native.bin` changed (`DIFFERENT`, exit 0); id 5 of the greedy file changed (`first at
  token 5`, exit 0); the tokenizer file changed (exit 1); a missing long dump (`MISSING`, exit 0); a model of another
  size (`not compared`, exit 0). A last test loads the real fixture: four hashes of 64 hex digits, a non-empty commit.
- [ ] Run it: it fails, the script does not exist. Write the script and move the four commands. It passes but for the
  last test.
- [ ] On the M4 Max, output to a file: `$GPU scripts/regress_m4.sh REF`, then `shasum -a 256` of the four files in
  `.deps/regress`; the whole twice. Both runs must give the same four hashes. Write them into the fixture with the
  commit.
- [ ] Commit `dev89: the suite compares its outputs with the M4 Max's without llama.cpp`. Then
  `$GPU scripts/dev/local_ci.sh`.

**Must not change:** the four commands and their file names (`quick_parity.sh` reads `gen.native.txt`), the oracle's
checks, `pass=60`.

**Done when:** the second run prints four `SAME` lines and `pass=60 fail=0 skip=0`.

**Not known:** if the two runs differ from each other, the outputs are not deterministic: leave the differing file out
of the fixture and record it in `docs/WHAT_DID_NOT_WORK.md`. If they agree but differ from the hashes above, a commit
moved them: that is allowed, take the new ones. How M1 to M3 and M5 answer is unknown.

---

## N4: the session script measures today's default, and can fail

- **Source:** 24G-4. **Size:** M. **GPU:** one rehearsal on the M4 Max, about 90 minutes (estimate).
  **Depends on:** N1, N2, N3. **Owner:** none.

**What is wrong today.**
- Read: `scripts/dev/small_mac_ab.sh` knows `default uniform bias05 nocache noprefetch`. None is what the launcher
  starts: with a bounded cache it passes `--lookup` and sets no routing bias (ran: `chat --dry-run` at a faked 24
  GiB).
- Ran with a fake `redlite-generate` that prints `the GPU could not hold the model` and exits 1: the output is a
  Python `JSONDecodeError` and `line 31: $1: unbound variable`. The engine's message is lost (`2>&1 >/dev/null | grep
  '^{'`). Out of memory is the likeliest failure on 24 GiB.
- Read: `scripts/dev/small_mac_session.sh` (October) has no Qwen4 step, no swap, no power state, no macOS version. Its
  last line is `echo "done: $D"`, so it exits 0 after `fail=3`. When REF is missing it says `redlite download 24gb`,
  which is F2 since dev58; REF is `bartowski-24gb`.

**Files.**
- Change `scripts/dev/small_mac_ab.sh` and `scripts/dev/small_mac_session.sh` (whole files, short).
- Change `scripts/dev/qwen4_ctx_mem.py` (search `> 1024`, `--limit-gib`). The branch `dev89/swap-locale` changes how
  this file reads swap: start after it is merged.
- Create `tests/test_small_mac_session.py`.

**Decisions, `small_mac_ab.sh`.**
- A new configuration `product`: the argument `--lookup`, no variable. Without names on the command line the list is
  `product default uniform bias05 nocache noprefetch`. The five old names keep their meaning: dated records name them.
- stderr goes to a temporary file. No JSON line, or an exit code that is not 0: print
  `CONFIG: FAILED (exit N): LAST LINE OF STDERR`, leave that configuration, go on with the next. At the end exit 1 if
  one failed. `set -u` stays; macOS's bash is 3.2, where an empty array under `set -u` is an error.
- The result line keeps its text and gets two fields at the end: `  footprint MiB F  swap MiB A -> B`. F is the
  largest `phys_footprint_mib` of the six prompts. A and B are the used swap before and after, from `sysctl -n
  vm.swapusage`, with a decimal comma read as a point.

**Decisions, `qwen4_ctx_mem.py`.** `--max-swap-mib N`, default 1024, replaces the fixed number. The text `swap growth`
stays.

**Decisions, `small_mac_session.sh`.**
- `scripts/dev/small_mac_session.sh [--no-qwen4]`. It runs steps 0 to 5 of the runbook (N5). The study asked for
  `--short` with 47.4 GB of files; that is what these steps need, so the option left is the one without Qwen4
  (19.3 GB). Not in it: the xhard tasks, idle unload, anything with `sudo`.
- `MODEL`, `QWEN4_MODEL`, `QWEN4_PLE` override REF, ISTA and TABLE. The folder stays `.deps/session-DATE`; correct the
  header comment, which gives another name.
- Refused before the build, exit 2, one line each: `not on AC power` (`pmset -g batt` without `AC Power`); `low power
  mode is on` (`pmset -g` with a line `lowpowermode 1` or `powermode 1`: the M4 Max prints no `lowpowermode` line but
  `powermode 2`; that 1 means low power there is not tried); `the GPU limit is raised (N MiB): redlite gpu-limit --off
  first`; `missing FILE: ./bin/redlite download NAME --dir models` with `bartowski-24gb`, `qwen4-ista-iq3s` or
  `qwen4-table`.
- Each step prints `PASS  NAME  (S s)`, `FAIL  NAME  (see LOG)` or `SKIP  NAME  (WHY)` and the script goes on, except
  that a failed build ends it. A last line `session: pass=P fail=F skip=S  DIR`; exit 1 when F is not 0.
- The steps, by name, with what makes them pass (exit 0 in all cases, plus):
  - `native`: `make native`.
  - `regress`: a line `regression summary: pass=... fail=0`.
  - `speed_ab`: `COOL=60 small_mac_ab.sh MODEL product bias05 default`.
  - `speed_decode4`, `speed_prefill4`: `bench_m4.sh MODEL --reps 3 --only NAME --cool 90 --json FILE`. Its exit 3 is
    `SKIP (the GPU is held back)`.
  - `chat`: `./bin/redlite chat --prompt "Why is the sky blue?" --stats </dev/null` (chat stays open after a prompt;
    the closed input ends it) shows `bounded 4 GiB expert cache`, and used swap grows by at most 100 MiB.
  - `qwen4_metal`: `qwen4_metal_check.sh`, with `REDLITE_QWEN4_PLE` and `REDLITE_QWEN4_THREADS` = `sysctl -n
    hw.perflevel0.physicalcpu`; five `metal-parity: OK` and `qwen4.metal_greedy_chat: OK`.
  - `qwen4_server`: `--cache-mib 4096` and `QWEN4 SERVER CHECK: YES`; `qwen4_state`: also `--state`, `QWEN4 STATE
    CHECK: YES`. The option is needed: the default is 18432.
  - `qwen4_c64k`, `qwen4_c64k_full`: `qwen4_ctx_mem.py --model ISTA --ple TABLE --context 65536 --no-mtp --cache-mib
    4096 --limit-gib 14 --max-swap-mib 256 --out DIR --tag NAME --tokens N`, N 20000 and 58000. In `DIR/NAME.json`
    `killed` is null and every entry of `requests[].found` is true: the tool's exit code does not say the second.
  - `qwen4_c64k_8g`: the same with 8192 MiB. It is a number for a decision: a failure is reported as `SKIP`.
- `result.json`: `chip`, `ram_gib`, `macos`, `commit`, `wired_limit_mib`, `date`, `steps` (name to `{"status", "s"}`),
  `numbers` (name to value: the medians of `speed_ab`, the two benches, footprints, swap growth, Qwen4 decode and
  prefill). `chip` is what `sysctl` says, so under `fake_mac.sh` it is `SIMULATED ...`. No path and no user name.
- The script calls no `gpu_job.sh` itself: the caller wraps the whole session in one job.

**Steps.**
- [ ] `tests/test_small_mac_session.py`, skipped unless `sys.platform == "darwin"` (the last check below calls macOS
  libraries), in a temporary tree as in `tests/test_xhard_run.py`. For `small_mac_ab.sh`
  (`COOL=0`, `BIN` = a folder with a fake `redlite-generate` that appends its arguments and `RL_*` variables to a
  log):
  - `test_product_is_the_launchers_default`: `product` passes `--lookup` and no `RL_` variable; `default` neither.
  - `test_a_failed_configuration_is_named`: the fake fails for `product` only: output has `product: FAILED (exit 1):
    the GPU could not hold the model`, then a normal `default:` line; exit 1; no `Traceback`, no `unbound variable`.
  - `test_footprint_and_swap`: a fake `sysctl` answers `total = 2048,00M  used = 10,50M  free = 2037,50M`: the line
    ends in `swap MiB 10.5 -> 10.5`.
- [ ] For the session, with fakes for `make`, `pmset`, `sysctl`, `bin/redlite` and every script it calls: a good run
  (exit 0, `fail=0`, `result.json` with the keys above and no temporary path in it); `regress` printing `fail=3`
  (exit 1, the later steps still run); a failed build (exit 1, nothing after it runs); battery, low power mode, a
  raised limit and a missing REF (exit 2, the exact line, `make` never called); `--no-qwen4` (no Qwen4 script called);
  `bench_m4.sh` with exit 3 (`SKIP`, exit 0).
- [ ] In the same file: `qwen4_ctx_mem.py --max-swap-mib 256 --selftest` exits 0.
- [ ] Run it: it fails first on `unknown config product`. Then the changes, then `OK`.
- [ ] Commit `dev89: the 24 GiB session measures today's default, covers Qwen4 and can fail`.
- [ ] Rehearsal on the M4 Max, in the background, output to a file: `$GPU scripts/dev/fake_mac.sh
  scripts/dev/small_mac_session.sh`. A worktree has no models: set `MODEL`, `QWEN4_MODEL`, `QWEN4_PLE` and, for
  `redlite chat`, `REDLITE_MODELS` to the main checkout's. Then `$GPU scripts/dev/local_ci.sh`.
- [ ] Put the seconds of each step into the runbook as `on the M4 Max` times.

**Must not change:** the meaning of the five old configurations; the exit code and text of `qwen4_ctx_mem.py` without
the new option; `regress_m4.sh`.

**Done when:** the rehearsal ends in `session: pass=... fail=0 ...` and `result.json` has `"chip": "SIMULATED 24 GiB
(real: Apple M4 Max)"`. Its numbers are M4 Max numbers, and no page quotes them as anything else.

**Not known:**
- Whether `chat` with a closed input ends with exit 0 (read: it leaves its loop at end of file; not run). If not, use
  `redlite-generate` with the arguments that `chat --dry-run` prints.
- Whether the simulated Mac makes `regress_m4.sh` skip a check that needs the real one: with limit 0 the nine checks
  of N2 are skipped, which is what a 24 GiB Mac shows.

---

## N5: the runbook for a tester with a 24 GiB Mac

- **Source:** 24G-2. **Size:** S to M. **GPU:** steps 6 and 8 rehearsed on the M4 Max: 8 about 15 minutes (estimate);
  6 only its start. **Depends on:** N1 to N4; step 7 also on L1 of track L (`gpu-limit`).
- **Owner:** QN5. May the page be published in the repository, and is a tester looked for (a public call, or somebody
  the owner knows)? Options: (a) publish the page and say so in the README; (b) publish the page, no call; (c) keep it
  out of the repository. Without an answer: the page is written on the branch and not merged; nobody is asked.

**What is wrong today.** README and FINDINGS say it: "the project has not run release 0.10.0 or later on a 24 GiB
Mac". Never run there: every expert slab allocated at open (0.9.8), the automatic half K/V cache (0.9.7), the server
core of 0.11.0, and all of Qwen4. The commands that would settle it are spread over seven scripts, and three have
options that are wrong for 24 GiB (read): `xhard_run.sh` fixes `--context 131072` in two places;
`qwen4_server_check.py --unload` fixes `context = ("--context", "131072")`; `qwen4_metal_check.sh` uses 12 threads.

**Files.**
- Create `docs/RUNBOOK_24GB.md`: the text below, ready to copy.
- Change `scripts/dev/xhard_run.sh` (search `--context 131072`, twice) and `tests/test_xhard_run.py`.
- Change `scripts/dev/qwen4_server_check.py` (search `context = ("--context", "131072")`).
- Create `tests/test_runbook.py`. Change `docs/README.md` (one row).

**Decisions.**
- `REDLITE_EVAL_CONTEXT`, default 131072, used by `xhard_run.sh` for the server and for `agent_eval.py`. A `--context`
  after RUN changes only the server, which is why it is not enough.
- `qwen4_server_check.py --unload-context N`, default 131072.
- Steps 0 to 5 are the page; 6 to 8 are an appendix. The page gives one command for 0 to 5 and the list says what it
  does. Every path is literal: a volunteer must not have to replace anything. `COMMIT_WE_NAMED` is the one exception:
  whoever hands the page to a tester puts the commit there.
- The first lines warn of a kernel panic. The page promises no speed.
- Times are given only where they were measured, with the machine. After N4's rehearsal fill in
  the "M4 Max" times; the first tester's times go beside them.

**The page, in full:**

````markdown
# Runbook: Red Lite on a 24 GiB Apple Silicon Mac

The project has no 24 GiB Mac. Its last numbers from one are of an M4 Pro, October 2026, release 0.9.5. This page is
what a volunteer runs so that the project can say what works today. It is written for somebody who has never seen the
code.

**Before you start.** These are heavy GPU programs. On macOS 27.0.1 Apple's GPU driver panicked and restarted the Mac
while Red Lite ran (README, "Limits"): do not run this on 27.0.1, and save your open work on any version. Steps 0 to 6
and step 8 change no system setting. Step 7 uses `sudo` and is optional.

## Rules

- Mains power, low power mode off, no other heavy program, the lid open.
- One step at a time, in order. In steps 0 to 5 the script goes on after a `FAIL`: let it finish. In the appendix stop
  at the first failure. Either way send what you have: a failure is a result.
- Do not repeat a step to get a better number.
- What you send holds the chip, the macOS version, the commit, dates and numbers. It should hold no user name and no
  path of yours: look through the folder before you send it.

## What to download

You need the Command Line Tools (`xcode-select -p` prints a path), Python 3.10 or later and the `hf` tool (README,
"Install"). Times are computed for 100 Mbit/s.

```bash
git clone https://github.com/alfofire2/dwarfstar-red-lite && cd dwarfstar-red-lite
git checkout COMMIT_WE_NAMED
./bin/redlite download bartowski-24gb --dir models     # 19.30 GB, 26 min
./bin/redlite download qwen4-ista-iq3s --dir models    # 16.61 GB, 22 min
./bin/redlite download qwen4-table --dir models        # 11.52 GB, 15 min
```

That is 47.4 GB; have 70 GB free, or 95 GB if you also want step 7. With 19.3 GB only, download the first file and add
`--no-qwen4` to the command below.

## Steps 0 to 5: one command

```bash
scripts/dev/gpu_job.sh scripts/dev/small_mac_session.sh
```

It refuses to start on battery, in low power mode, with a raised GPU limit or without the files. Then it prints a line
per step and ends with `session: pass=... fail=... skip=...` and a folder name.

- **Step 0: the machine.** Chip, RAM, macOS, power, swap, GPU limit. Passes with mains power, low power mode off and
  the GPU limit at 0.
- **Step 1: `native`.** `make native`: the programs build, and the Metal tests without a model pass on this GPU.
  Passes when it ends without an error. M4 Max: to fill in.
- **Step 2: `regress`.** `scripts/regress_m4.sh` on the first file. Qwen3-Next: CPU against GPU, the server, a
  restart. Passes with `fail=0`; the skipped checks name the GPU limit or the missing llama.cpp. M4 Max: about 9
  minutes, there with the checks that are skipped here.
- **Step 3: `speed_ab`, `speed_decode4`, `speed_prefill4`.** Six prompts and two benchmarks with the 4 GiB expert
  cache: the speed at the default GPU limit. It gives numbers; there is no target. M4 Max: to fill in.
- **Step 4: `chat`.** `redlite chat` with no option: what a new user gets. Passes with a 4 GiB expert cache and at
  most 100 MiB more swap. M4 Max: to fill in.
- **Step 5a: `qwen4_metal`.** `scripts/dev/qwen4_metal_check.sh` with a 4 GiB cache: Qwen4 on the GPU against the CPU
  reference. Passes with five `metal-parity: OK` lines and the chat answer. M4 Max: to fill in.
- **Step 5b: `qwen4_server`, `qwen4_state`.** `scripts/dev/qwen4_server_check.py` with a 4 GiB cache: the Qwen4
  server, tools, saved state. Passes with two `YES` lines. M4 Max: to fill in.
- **Step 5c: `qwen4_c64k`, `qwen4_c64k_full`.** A prompt of 20,000 tokens, then one of 58,000, in a context of
  65,536, which is the launcher's default here. Passes when the three hidden phrases are found, the footprint stays
  under 14 GiB and swap grows by at most 256 MiB. M4 Max: to fill in.
- **Step 5d: `qwen4_c64k_8g`.** 5c at 20,000 tokens with an 8 GiB cache: should the default be larger? A number for
  us; it cannot fail the session. M4 Max: to fill in.

If step 1 stops with `unknown architecture` in `native.log`, the installed SDK is newer than its linker: run the
command again with `REDLITE_SDK` set to an older SDK of `/Library/Developer/CommandLineTools/SDKs`.

In `regress.log`, lines that begin with `SAME` or `DIFFERENT` compare your Mac's outputs with an M4 Max's. A
`DIFFERENT` on another chip is information, not a failure, unless it names the tokenizer.

For an M4 Pro there is something to compare step 3 with (the same file, October 2026, release 0.9.3): 37.6 tok/s over
the six prompts, without prompt lookup, so compare it with the line `default`, not with `product`. More than 10 %
below that would be a regression to look into. Other chips have no earlier number.

**Send** the folder the last line names. `result.json` is the summary.

## Appendix: optional steps

**Step 6, the coding worker** (needs the `pi` agent; up to 3 h 20 min: ten tasks of at most 20 minutes).

```bash
REDLITE_EVAL_CONTEXT=65536 scripts/dev/gpu_job.sh scripts/dev/xhard_run.sh native 1
```

No pass or fail: we want the number of tasks solved, and how many ran into the 20 minutes. One run ranks nothing. Send
the file `xhard_*.json` in `.deps/eval`.

**Step 7, every expert in GPU memory** (needs `sudo`, about 22 GB more to download, about one hour). It raises
macOS's GPU memory limit until the next restart. Close every other program first: about 20 GiB will be in use.

```bash
./bin/redlite download coder --dir models              # 19.32 GB
./bin/redlite download mtp --dir models                # 2.42 GB
./bin/redlite gpu-limit --dry-run                      # prints the sudo command it will run
./bin/redlite gpu-limit
REDLITE_REGRESS_LOG=.deps/full scripts/dev/gpu_job.sh scripts/regress_m4.sh \
  models/Qwen_Qwen3-Next-80B-A3B-Instruct-IQ2_XXS.gguf 2>&1 | tee .deps/full.log
CACHE=full COOL=60 scripts/dev/gpu_job.sh scripts/dev/small_mac_ab.sh \
  models/Qwen_Qwen3-Next-80B-A3B-Instruct-IQ2_XXS.gguf product 2>&1 | tee -a .deps/full.log
./bin/redlite chat --prompt "Why is the sky blue?" --stats </dev/null 2>&1 | tee -a .deps/full.log
```

It passes when the summary says `fail=0`, no check is skipped for the GPU limit, the chat line says that MTP is on,
and `grep -rlE "OutOfMemory|Insufficient Memory" .deps/full .deps/full.log` prints nothing. Swap may grow once: 1.3 to
1.5 GB was normal on the M4 Pro.

Then the coding model alone, whose limit is computed separately, with the longest context the README recommends:

```bash
mkdir -p .deps/coder-only
ln -s "$PWD/models/Qwen3-Coder-Next-RedLite-CF2.gguf" .deps/coder-only/
./bin/redlite gpu-limit --off
REDLITE_MODELS=.deps/coder-only ./bin/redlite gpu-limit
REDLITE_MODELS=.deps/coder-only PYTHONUNBUFFERED=1 ./bin/redlite serve --native --coder --context 65536 \
  --port 8095 > .deps/coder.log 2>&1 &
# wait for "listening on" in .deps/coder.log, then:
python3 scripts/dev/needle_check.py --port 8095 --tokens 30000 --server-log .deps/coder.log
python3 scripts/dev/needle_check.py --port 8095 --tokens 60000 --server-log .deps/coder.log
kill %1
./bin/redlite gpu-limit --off
```

It passes when `.deps/coder.log` has `full expert residency` (not `bounded 4 GiB expert cache`) and no `OutOfMemory`,
and both checks find the three phrases. Send `.deps/full.log`, `.deps/coder.log` and the `.log` files of `.deps/full`.

**Step 8, idle unload** (last, once: it loads the model six times).

```bash
scripts/dev/gpu_job.sh python3 scripts/dev/qwen4_server_check.py \
  models/qwen4/ISTA-IQ3_S/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf \
  --ple models/qwen4/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf \
  --cache-mib 4096 --unload --unload-context 65536 2>&1 | tee .deps/unload.log
```

It passes with `QWEN4 UNLOAD CHECK: YES`.

## What a full pass lets the project say

"Field-validated on CHIP 24 GiB, macOS X, commit Y, DATE" for steps 2, 5a and 5b, and for step 7 if it ran. Steps 3, 4
and 5c give numbers for that Mac. None of it says anything about another chip.
````

**Steps.**
- [ ] `tests/test_runbook.py`, a text test of `docs/RUNBOOK_24GB.md`: every step name in backticks in the titles of
  steps 1 to 5 occurs in `small_mac_session.sh`; every `scripts/...` path named in the page exists; every `redlite`
  command in its fences parses with `build_parser()` and every `download` name resolves (use the loop of
  `documented_commands` in `tests/test_public_text.py`, and first cut the redirections and a final `&` from each
  command, which that loop leaves in: `re.sub(r"\s(?:\d?>>?|<)\s*\S+|\s&$", "", part)`); `--unload-context` and
  `REDLITE_EVAL_CONTEXT` occur in their scripts.
- [ ] `tests/test_xhard_run.py`, `test_the_context_reaches_both`: with `REDLITE_EVAL_CONTEXT=65536`, `serve_argv.json`
  and `eval_argv.json` both have `--context 65536`. The existing test keeps 131072 for the default.
- [ ] Run both: the first fails on the missing page, the second on `131072`. Make the changes. Both end in `OK`.
- [ ] On the M4 Max: step 8 as written, and step 6 stopped with Ctrl-C after its first task starts. Step 7 cannot be
  rehearsed: on 40 GiB or more `gpu-limit` says that no limit is needed and exits 2.
- [ ] A person or an agent who has not read this plan follows steps 0 to 5 from the page alone, under `fake_mac.sh`,
  and lists every question it had to ask. Answer each in the page.
- [ ] Commit `dev89: a runbook for a tester with a 24 GiB Mac`. Then wait for the owner.
- [ ] When a tester has run it: `benchmarks/CHIP-24gb-DATE.json` from `result.json`, FINDINGS section 12, the README's
  24 GiB note, each naming chip, commit and date.

**Must not change:** the default context of both scripts. No page may say that 24 GiB was tried because this page
exists.

**Done when:** the two tests are `OK`, the reader of the last step but two has no question left, and the owner has
answered QN5.

**Not known:** the time of steps 1, 5 and 8 on 24 GiB; the time of 5a, whose CPU reference sets it and whose files
(28 GB) do not fit the page cache there; the scratch space `sanitize_chat.sh` needs. A tester whose 5a runs over two
hours may stop it: that is a result. The expected footprint of 5c is about 9 GiB (the launcher's formula gives 11.84
GiB with about 3 of mapped weights), computed and never measured at 4096 MiB.

---

## N6: the 24 GiB statements of the pages

- **Source:** 24G-12 without its rows on cache-aware routing (PG1) and on `24gb` fetching E3 (PG5), which are in P1.
  **Size:** S. **GPU:** no. **Depends on:** L1 of track L (`gpu-limit`), which makes four of the statements true
  instead of rewording them, and N1 (its dry runs go through `fake_mac.sh`). Do it on the branch of P1 or right
  after it: both edit the same paragraphs. The branch
  `dev89/swap-locale` edits the README's launcher section and MEMORY 40-43; those are not touched here. **Owner:**
  none.

**What is wrong today** (read against the records and the code). The machine is an Apple M4 Pro 24 GiB throughout.
- README 41-42 and 375: "about 34 tok/s ... with the default settings", "with nothing to configure". It is dated, but
  the default was then cache-aware routing; since 0.9.1 it is prompt lookup with exact routing, never measured on F2.
- README 155-156: "On a 24 GiB Mac 64K no longer fits next to every expert with the float KV cache, so the server
  streams experts". The next bullet gives the half cache, which fits. Incomplete, not false.
- README 602-604: the prefetch "may help less there, or hurt". On the M4 Pro it was worth 12 % (29.22 to 32.68 tok/s,
  `benchmarks/m4pro-24gb-2026-10-02.json`), with most of the file still in the page cache.
- FINDINGS 264-266: the outputs "are bit-identical" to the M4 Max's: once, at commit 91481ea.

**Files.** `README.md`, `docs/FINDINGS.md`, `site/index.html` (lines 42 and 914), `tests/test_public_text.py`
(`STALE`). On the owner's pull request 110 the README sentences are in `docs/CODING_AGENTS.md` (64K) and stay in
`README.md` (34 tok/s, prefetch), the 32K ones in `docs/USAGE.md`; on 109 they move within `README.md`. Find them by
their words, but on both branches the first one reads `34 tok/s with the default settings; 45`: the same two words
("of that release") go in there.

**Decisions.** Old words, then the new sentence:
- `about 34 tok/s decode with the default settings`: "about 34 tok/s decode with the default settings of that
  release".
- `(4 October 2026)†, with nothing to configure`: "(4 October 2026, the default settings of that release)†".
  On the site line 42, `with nothing to configure (file F2, 4 October 2026;` becomes "with the default settings
  of that release (file F2, 4 October 2026;"; line 914 stays: that nothing has to be configured is true.
- `On a 24 GiB Mac 64K no longer fits next to every expert with the float KV cache, so the server streams experts`:
  "On a 24 GiB Mac at the default GPU limit, or with `--kv f32`, the server streams experts from the SSD at 64K
  (slower)."
- `may help less there, or hurt`: "On the M4 Pro 24 GiB it was worth 12 % (October 2026)†, with most of the file in
  the page cache; on a Mac that caches less of the file it was not measured."
- `and they are bit-identical: logits`: "and they were bit-identical at commit 91481ea (2 October 2026; not repeated
  since): logits, the long-context dump, greedy tokens and tokenizer".
- README 132 and 141 ("a 32K context runs (without MTP)", "it lets MTP run with a 32K context"), README 157-162 and
  FINDINGS 167-173 (the table at 21,741 MiB): run the command of each statement with `--dry-run` under `fake_mac.sh
  --wired N`, N being what the new `gpu-limit --dry-run` prints for the files in question. True: leave it. False:
  write the limit it needs beside it. Record the outputs in the commit message.
- No measured number changes. A dated number stays with its date even where newer code would do better.

**Steps.**
- [ ] Add to `STALE`: `with the default settings; about 45`, `2026)†, with nothing to configure`, `so the server
  streams experts from the SSD (slower)`, `may help less there, or hurt`, `and they are bit-identical: logits`.
  Whitespace is flattened before the search.
- [ ] `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_public_text*.py'` fails in
  `test_stale_claims_are_gone` with those five. Edit the pages. It ends in `OK`, `test_24gib_speeds_are_dated`
  included.
- [ ] Run `test_site*.py` and `test_charts.py`. Commit `dev89: the 24 GiB statements say which release and which
  limit`.

**Must not change:** the daggers and the note under them; the test's `DATED_PLACES`.

**Done when:** the test file is `OK` and every `gpu-limit` statement has a dry-run output beside it in the commit.

**Not known:** nothing that blocks it. By the table in L1 the command will set 20391 to 21756 MiB. By the launcher's
formula README 132 is then true for every file (32K without MTP and with chunks of 512 needs at most 20541), and
README 141 with the MTP head there (at most 21560). The dry runs confirm it or not.

---

## N7: uncached expert reads of Qwen4 on the M4 Max, an experiment

- **Source:** 24G-8 (second half). **Size:** S (a page and a record, no code). **GPU:** 12 runs on the M4 Max, about
  one hour with pauses. **Depends on:** the GPU at full speed (`gpu_clamp.sh`). Not urgent without a 24 GiB user.
  **Owner:** none.

**What is not known today.** Qwen4 with a bounded expert cache was measured once (M4 Max, 2026-12-20,
`docs/REDLITE_DEV86_QWEN4_PLAN.md`, search `Bounded expert cache`): 45.07 tok/s of decode and 640.98 of prompt with
4096 MiB, 48.23 and 586.02 with 8192. That page says that the file stayed in the page cache, so the 49.5 GB of expert
loads were memory copies. `RL_POOL_NOCACHE=1` (`native/redmetal_topk.m`, search the name) makes the pool's reads
uncached at any cache size; no Qwen4 run with it and a bounded cache is recorded. `redmetal_qwen4.m` has no expert
prefetch, unlike the Qwen3-Next engine.

**Files.** Create `docs/REDLITE_DEV89_UNCACHED.md`, `benchmarks/m4max-dev89-qwen4-uncached.json`. A row in
`docs/README.md`.

**Decisions.**
- One command, 200 tokens, greedy, the same prompt in all runs:
  `redlite-qwen4 generate ISTA --ple TABLE --chat --metal --batch 512 --max-tokens 200 --cache-mib N --prompt "Explain
  this C code: $(head -c 4500 native/redlite_native_sampler.c)"`, N 4096 and 8192. The prompt of 2026-12-20 is not in
  the repository, so these runs are compared with each other, not with that table.
- The uncached series first: three runs of 4096 and three of 8192, alternated, with `RL_POOL_NOCACHE=1`; then the same
  six with `RL_POOL_NOCACHE=0`. Alternating the two modes would not work: a cached run refills the page cache, and
  `F_NOCACHE` still serves pages that are already there.
- Before each uncached run `python3 scripts/dev/page_cache_resident.py ISTA` and note the figure. The mapped dense
  weights (about 3 GiB) are always there. More than 5 GiB resident: push the file out by reading other large files
  (`cat` of two other GGUFs to `/dev/null`), then look again. No `sudo purge`.
- `scripts/dev/gpu_clamp.sh` before each series, 60 s between runs, one job through `$GPU`.
- The rule, fixed now: compare the medians of decode at the same cache size. A loss of **15 % or less at both sizes**
  ends the matter: write that a prefetch for Qwen4 is not worth its code on this evidence. **More than 15 % at
  4096**: propose one work package, either a prefetch or, if 8192 loses less than half as much, an 8 GiB default to
  be tried in step 5d of the runbook. This package writes neither.
- Every sentence says "M4 Max, uncached expert reads". This is not a 24 GiB number: the n-gram table still comes from
  the page cache, and SSD, bandwidth and memory pressure are this Mac's.

**Steps.**
- [ ] Write the page with the rule and an empty table; commit it before the runs.
- [ ] Run the two series as one job. The answer must be the same text in all 12 runs; if not, stop and find out why.
- [ ] Fill table and record, apply the rule, add a line to `docs/WHAT_DID_NOT_WORK.md` if the result is "not worth
  it".
- [ ] Commit `dev89: Qwen4 with uncached expert reads on the M4 Max`.

**Must not change:** any default.

**Done when:** the page has 12 rows, the page-cache figure of each uncached run, and the rule's outcome in one
sentence.

**Not known:** whether the file can be kept under 5 GiB of the page cache on this Mac. If two attempts fail, write
that down and stop: an A/B with a cached "uncached" series compares nothing.

---

## N8: two honest sentences

- **Source:** 24G-10 and 24G-11, each reduced by the second reader. **Size:** S. **GPU:** no. **Depends on:**
  nothing. **Owner:** none here. The owner's question of 24G-11 (does `serve --qwen4` below 40 GiB print
  "unsupported" or a note) is asked in track L with 24G-6.

**What is wrong today** (read).
- `.github/workflows/mac-m4-field-validation.yml` says that its step list "is the record of what "field validation"
  means", and `CLAUDE.md` repeats it ("The full list of invocations"). The list has no Metal run of Qwen4 and no
  server of either engine; `regress_m4.sh --quick` sits after an `exit 0` that is taken without `REDLITE_LLAMA_DIR`.
- `docs/REDLITE_DEV86_QWEN4_TESTPLAN.md` (search `a 24 GiB Mac holds it whole`) supposes that ISTA IQ3_S stays
  resident on 24 GiB. llama.cpp takes 24.6 GiB for it on the M4 Max. The native formula, fitted on the M4 Max, gives
  for 17408 MiB of experts 22.34 GiB at a context of 16384, 23.17 at 32768 and 24.84 at 65536; the most `gpu-limit`
  allows on 24 GiB is 22.0.

**Files.** The workflow (header comment only), `CLAUDE.md` (search `constitute "field validation"` and `add its parity
step there`), the test plan, `tests/test_workflows.py`.

**Decisions.**
- Workflow header, first sentence: "This step list is older than the runtime: it has no Metal run of Qwen4 and starts
  no server. "Field validation" means `scripts/regress_m4.sh` on the reference file,
  `scripts/dev/qwen4_metal_check.sh`, and `scripts/dev/qwen4_server_check.py` plain and with `--state`." The
  sentences on the missing runner stay.
- `CLAUDE.md`: the same list instead of "is the step list in ..."; "When you add a new native stage, add its parity
  step to `scripts/regress_m4.sh` or `scripts/dev/qwen4_metal_check.sh`."
- Test plan, one sentence after the paragraph, dated: "2026-12-27: this did not survive the measured footprints.
  llama.cpp takes 24.6 GiB resident with this file on the M4 Max, and the native runtime's formula gives 22.3 GiB at a
  16K context against at most 22.0 that a 24 GiB Mac can give the GPU. On 24 GiB Qwen4 needs the bounded cache."
- No step of the workflow changes: nobody can run it.

**Steps.**
- [ ] `tests/test_workflows.py`, `test_field_validation_names_the_real_list`: the workflow's comment lines and
  `CLAUDE.md` both contain `regress_m4.sh`, `qwen4_metal_check.sh` and `qwen4_server_check.py`, and the workflow does
  not contain `is the record of what "field validation" means`. It fails today on that phrase.
- [ ] Edit, run it, commit `dev89: what field validation is, and what 24 GiB cannot hold`.

**Must not change:** the workflow's triggers and steps.

**Done when:** `test_workflows.py` is `OK`.

**Not known:** nothing.

---

## In work

None of this track's items. Neighbours: `dev89/swap-locale` (README launcher section, MEMORY, the swap reading of
`qwen4_ctx_mem.py`) and `dev89/download-models` (`redlite download`, its messages). N4 to N6 start after both merge.

## Not planned

- **A rewrite of the field-validation workflow** (the larger half of 24G-10): there is no runner. If one is
  registered, the workflow calls `small_mac_session.sh` and uploads its folder.
- **A process that locks 24 GiB of memory beside the engine** (24G-8): the GPU limit would still be that of 48 GiB,
  and this Mac has panicked under GPU load.
- **Full residency of Qwen4 on 24 GiB** (24G-11): the arithmetic in N8 rules it out for a useful context.

## Every item of the lens

| Item | Where |
|---|---|
| 24G-1 the README's 24 GiB recipe ends at the slow setting | track L |
| 24G-2 the runbook | N5 |
| 24G-3 the suite decides by RAM | N2 |
| 24G-4 the session script | N4 |
| 24G-5 the margin of the limit | track L |
| 24G-6 the context of `serve --qwen4` below 40 GiB | track L |
| 24G-7 the memory warning below 40 GiB | track L |
| 24G-8 what the 48 GiB Mac can stand in for | N1 and N7; the memory lock not planned |
| 24G-9 reference hashes | N3 |
| 24G-10 the workflow's definition | N8; the rewrite not planned |
| 24G-11 Qwen4 whole on 24 GiB | N8; the owner's question in track L |
| 24G-12 the statements of the pages | N6; two rows in P1 |
