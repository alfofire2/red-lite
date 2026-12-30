# dev89 plan, track L: the launcher and its memory policy

Read sections 4 and 5 of `REDLITE_DEV89_PLAN.md` first (the rules for every work package, and the format of the
report). Do one work package at a time, in the order below, each on its own branch.

## Where this comes from

The read-only study of 2026-12-27: lens `control-plane` (`.deps/dev89/study/control-plane_findings.md`, not in git),
twelve items CP1 to CP12 and NEW1 found by the second reader; and four items of lens `24gib`
(`24gib_findings.md`): 24G-1, 24G-5, 24G-6 and 24G-7. Seventeen items in all. Line numbers are those of 2026-12-27; a
string to search for stands beside each. "Ran by the study" means that the study ran the command on the Apple M4 Max
48 GiB, with other Macs simulated by a patched `detect`; "read, not run" means that only the code was read. No number
here was measured on a 24, 32 or 36 GiB Mac unless the sentence names the machine.

Used in every work package:

- One test file: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_NAME.py' -k WORD -v`.
- **Final checks**, one sequence through the GPU job lock (`$GPU` is `scripts/dev/gpu_job.sh` of the main checkout):
  `"$GPU" bash -c 'ruff check redlite tests --select E9,F63,F7,F82 && python3 -m compileall -q redlite && make test'`.
- `CHANGELOG.md`, `CLAUDE.md`, `ROADMAP.md` and `docs/WHAT_DID_NOT_WORK.md` are shared by all tracks: write the entry
  in your report, do not edit them. `README.md` is edited only where the package names it. The owner's pull requests
  109 and 110 are open on it (110 moves the launcher sections to `docs/LAUNCHER.md`, the usage to `docs/USAGE.md`).

## The work packages, in order

1. In work: swap telemetry under every locale, and the published sentences that rested on it (CP1, NEW1).
2. In work: what is not a servable model file is refused before an engine starts (CP6).
3. L1: `gpu-limit` gives the value the documented uses need (24G-1, 24G-5, CP8 step 1).
4. L2: the Qwen4 memory warning also below 40 GiB (24G-7).
5. L3: the Qwen4 context below 40 GiB (24G-6).
6. L4: MTP is checked against the GPU limit with `--batch` too (CP3).
7. L5: an Intel Python on Apple Silicon (CP9).
8. L6: a warning for options the chosen engine ignores (CP10).
9. L7: three small ones (CP12).
10. L8: what the llama.cpp launcher commands are (CP11; a question for the owner, the marks need no answer).
11. L9: `ssd-cpu` cannot run (CP2; waits for the owner).
12. L10: `kill` and Ctrl-C for `run`, `bench` and `sweep` (CP4; waits for L8's answer).
13. L11: `sweep` keeps its results and says when it measured nothing (CP5 parts 1 and 2; waits for L8's answer).

L1, L2, L3 and L4 edit neighbouring functions of `redlite/cli.py` and `redlite/planner.py`: one after the other.

## L0a, in work: swap telemetry and its sentences

- **Source**: CP1, NEW1.
- **State**: in work since 2026-12-27 on branch `dev89/swap-locale`, which reaches `main` through
  `dev89/first-fixes`. Do not plan or write it again.
- **Decisions taken there**: the tools of `redlite/telemetry.py` run with `LC_ALL=C`, and the parser also reads a
  decimal comma. The pages and records that said "zero swap growth" for the M4 Pro sweep of 2026-09-02 now give what
  its raw text shows: about 16.6 GiB of swap already in use, and growth of about 0.17, 0.02 and 0.01 GiB. They also
  say that the GPU limit was very likely raised to 20480 MiB that day, marked as derived from the working set
  llama.cpp printed.
- **For the owner**: does he remember setting that limit on 2026-09-02? See L8 for the 4096 default built on it.

## L0b, in work: what is not a servable model file

- **Source**: CP6.
- **State**: in work since 2026-12-27 on branch `dev89/download-models` (then `dev89/first-fixes`), with PK7 of
  track I.
- **Decisions taken there**: a folder, one part of a split model and a Qwen4 file given to a Qwen3 command are refused
  in one line before an engine starts; a Qwen4 file gets the `serve --qwen4` command to use. The new helpers are
  `planner.refuse_qwen4` and `expert_map.read_architecture`.

## L1: `gpu-limit` gives the value the documented uses need

**Source**: 24G-1, 24G-5, CP8 step 1. **Size**: M. **GPU**: no. **Depends on**: nothing.
**Owner**: none (it changes a value the user asks for with a command; a higher limit in force is never lowered).

### What is wrong today

Ran by the study with a simulated 24 GiB Mac, `redlite gpu-limit --dry-run`:

- With only the coder file CF2 in `models/`: `No GPU limit to set: no 24 GiB native model`, exit 2. `_gpu_limit_need`
  looks only in `NATIVE_SMALL_MODELS`.
- With F2 and CF2 and no MTP head it sets 19749. Then `serve --native --coder --context 65536` says that full
  residency needs 22057 MiB and takes the bounded 4 GiB cache, and `gpu-limit` answers `nothing to do`.
- With the IQ2_XXS file and the head it sets 21536, at which a 16K context (it needs 21540) and `--kv f16
  --context 32768` lose MTP, although the README offers the second.
- On simulated 32 and 36 GiB Macs it sets 19743. macOS's default there is probably higher: it was 17.76 GiB of 24 on
  the M4 Pro and 37.44 of 48 on the M4 Max. The command would lower the limit.
- Which sizes these are: 19749, 21536 and 21540 follow from the header of the real IQ2_XXS file, which also stood in
  for F2 and CF2 (by their own size, in the table below, they get 19769 today); 19743 from the 1083 MiB of dense
  weights that the tests use for that file (its header gives 1089).
- With `--boot`, a daemon file that exists is enough for `nothing to do`, whatever value it holds.

### Files

- `redlite/planner.py`: `native_kv_mib_per_pos`, `native_full_residency_mib`, `native_full_residency_fits`,
  `NATIVE_SMALL_MODELS`, `NATIVE_CODER_SMALL`.
- `redlite/cli.py`: `_gpu_limit_need`, `_no_gpu_limit_reason`, `_print_gpu_advice`, `_gpu_limit_tip`, `cmd_gpu_limit`,
  the help of `gpu-limit`; the calls of `_gpu_limit_tip` in `cmd_chat` and `_serve_native`.
- `README.md`: search `21741` (the "by hand" line) and `gpu-limit`.
- `tests/test_native_defaults.py`: `GpuLimitCliTests`, `GpuPlanTests`; `_hw(ram)` makes the hardware.

### Decisions

- `native_full_residency_mib(residency, context=4096, batch=2048, mtp=False, kv_half=None)` and
  `native_kv_mib_per_pos(half=None)`: `None` means the variable `RL_KV_F16`, as today; true or false decides.
- `_gpu_limit_need(hw, model=None)` keeps its return value, `(need, need_mtp or None)` or `None`:
  - Without `model` it looks at every file of `NATIVE_SMALL_MODELS + NATIVE_CODER_SMALL` that is in `models/`, and
    takes the largest value of each kind.
  - `need` of one file: the larger of context 4096 with float K/V and chunks of 2048, and context 65536 with half K/V
    and chunks of 512; plus a margin of 200 MiB.
  - `need_mtp`: only for a file whose name has `Qwen3-Next-80B-A3B-Instruct` and with the head present: context 4096
    with chunks of 2048 and MTP, plus 200 MiB, and at least 21741. This also covers MTP at 16K and, with half K/V, at
    32K, both with chunks of 512.
  - Both are capped at `RAM in MiB - 2048 - 1`, because `cmd_gpu_limit` refuses RAM - 2048 itself. When the need
    without the margin is already above the cap: `None` for `need`, no MTP value for `need_mtp`.
  - `_no_gpu_limit_reason` looks at the same files, so a coder file alone is never "no model".
  - `None` when `native_full_residency_fits(ram, res)` holds at the default limit for every file looked at.
- What this gives (computed from the planner, MiB):

  | File (expert slots, dense) | 4K, 2048 | 64K half, 512 | 4K, 2048, MTP | `need` | `need_mtp` |
  |---|---:|---:|---:|---:|---:|
  | IQ2_XXS (17316, 1089) | 19749 | 20521 | 21536 | 20721 | 21741 |
  | F2 (16992, 1433) | 19769 | 20541 | 21556 | 20741 | 21756 |
  | CF2 (16992, 1433) | 19769 | 20541 | none | 20741 | none |

  The IQ2_XXS row is read from the file's header. F2's dense size is derived from its published need, not read from a
  header. CF2 has F2's recipe and the same size in the catalog (19.32 GB), so it gets the same numbers; the 1083 that
  older tests give it is too small. The tests use these numbers as inputs.
- 32 and 36 GiB: `_no_gpu_limit_reason` answers `No GPU limit to set: by its size every expert of NAME may fit at the
  default limit on this Mac (not measured on one): try redlite chat --cache-mib N`, with N the file's slots.
  `gpu-limit` exits 2 as for every other "nothing to set"; `--mib N` still sets one. `chat`, `serve --native` and
  `doctor` print the same advice as a tip when the cache is the bounded default: `[redlite] tip: by its size every
  expert of NAME may fit at the default limit on this Mac (not measured on one): try --cache-mib N` (`doctor` without
  the `[redlite] tip: `, and with `redlite chat --cache-mib N`). The default cache does not change.
- `_gpu_limit_tip(hw, model, cache_mib, context=4096, kv=None)`; `serve` passes its `plan_context`, both pass
  `args.kv`. A limit below what `gpu-limit` would set: today's tip, whatever the context. A limit at or above it that
  is still too low for this context: the tip names the need at this context with chunks of 512, `[redlite] tip: every
  expert at context N needs a GPU limit of M MiB: redlite gpu-limit --mib M`. M is the need with float K/V; when that
  is over the cap and `kv` is `None`, the need with half K/V, which the launcher then picks by itself. With `--kv f16`
  M is always the half one, with `--kv f32` always the float one. Over the cap: no tip.
- `--boot`: the value in force is read from the daemon's file with `plistlib` (the argument
  `iogpu.wired_limit_mb=N`). "Nothing to do" needs the live limit and that value to be at least the target. A lower
  value, or a file that cannot be read, is rewritten. When the live limit is higher than the target, the daemon gets
  the live value, and the live one is not changed. With `--mib N` nothing of this applies: both get N, as today.
- The help of `gpu-limit` says that the value covers one request at a time, not `serve --parallel 2`.
- README: the "by hand" line and the numbers beside it follow the table.

### Steps

- [ ] New class `GpuLimitNeedTests`. It patches `redlite.planner.native_residency` by file name with the table's
  inputs, `NATIVE_MODELS_DIR` with a temporary folder of empty files, and never `_gpu_limit_need`. Assert
  `_gpu_limit_need(_hw(24))`: CF2 alone `(20741, None)`; F2 `(20741, None)`; F2 with the head `(20741, 21756)`;
  IQ2_XXS with the head `(20721, 21741)`; F2 and CF2 `(20741, None)`.
- [ ] `test_the_value_printed_is_enough`: feed the target back as `gpu_wired_limit_mib` and run `serve --native
  --dry-run`: F2 and CF2 with `--context 65536` take every expert (`full expert residency`); F2 with the head keeps
  `--mtp` at `--context 16384`, and at `--context 32768 --kv f16`.
- [ ] `test_the_tip_names_the_limit_of_a_longer_context`: CF2, live limit 20741, `serve --native --coder --dry-run`:
  `--context 98304` prints `redlite gpu-limit --mib 21309` (half K/V; the float need, 23613, is over the cap of
  22527); with `--kv f32` no tip; with a live limit of 19743 and `--context 65536`, today's tip.
- [ ] `test_32_and_36_gib_get_no_limit`: `gpu-limit` exits 2, its message has `--cache-mib`, no `sysctl` line; `chat`
  still says `bounded 4 GiB`.
- [ ] `test_boot_rewrites_a_lower_value`: a daemon file made with `GPU_LIMIT_PLIST.format(mib=19743)`, live limit
  22000, target 21741: the commands have `bootout`, `install` and `bootstrap`, no `sysctl` line, and the new file
  holds 22000 (with `--dry-run` it is the temporary file the `install` line names). With 22000 in the file: `nothing
  to do`. With the text `x`: rewritten.
- [ ] Run `-p 'test_native_defaults.py' -k GpuLimit`. The new ones fail: `None` for CF2, 19769 for F2.
- [ ] Change the planner, then the CLI. Run again, then the whole file, `-p 'test_cli.py'`,
  `-p 'test_public_text*.py'`.
- [ ] Commit `dev89: gpu-limit covers the coder file, 64K windows and MTP at 16K`. Final checks.

### Must not change

40 GiB and more; the 16 GiB message; the refusal above RAM - 2 GiB; the default cache at 32 and 36 GiB; `--off`;
`native_full_residency_mib` without the new argument.

### Done when

The new tests pass. That the values hold on a real 24 GiB Mac is step 7 of the runbook in track N: say in the report
that this is computed, not measured.

### Not known

- macOS's default limit on 32 and 36 GiB. The advice says "may".
- Whether 22 GiB for the GPU leaves enough to macOS in daily use on 24 GiB. dev55 ran at 21741 on the M4 Pro.

## L2: the Qwen4 memory warning also below 40 GiB

**Source**: 24G-7. **Size**: S. **GPU**: no. **Depends on**: L1 (same file). **Owner**: none.

### What is wrong today

`_qwen4_cmd` in `redlite/cli.py` warns when a full context takes more than 70 % of the memory, but only from 40 GiB
(search `if big and need > NATIVE_WORKING_SET_FRACTION`). On a simulated 24 GiB Mac `serve --qwen4 NAME --native
--context 262144` says nothing although `qwen4_native_gib(262144, 4096)` is 21.86 GiB.

### Files

`redlite/cli.py` (the string above), `tests/test_qwen4.py` (`test_native_flag_reaches_the_dry_run_command_line`, whose
`dry_run(ram_gib, *extra)` is reused).

### Decisions

- `big and` goes. Below 40 GiB the end of the sentence is `macOS may swap or the GPU may run out`; from 40 GiB the
  text stays word for word. Below 40 GiB, when `--cache-mib` was given, the list of remedies also has
  `, or a smaller --cache-mib`.
- What follows: 24 GiB at the defaults (65536, 4096 MiB) is 11.84 GiB of 16.8 allowed, no warning; at 262144 it warns
  with `about 22 GiB`. 16 GiB at the defaults is 11.84 of 11.2: it warns, and that is right.
- A raised GPU limit is not taken into account, as today: the warning is about memory.

### Steps

- [ ] `test_the_memory_warning_below_40_gib`: `dry_run(24)` has no `warning`; `dry_run(24, "--context", "262144")` has
  `warning` and `about 22 GiB`; `dry_run(16)` has `warning`; `dry_run(24, "--context", "262144", "--cache-mib",
  "8192")` has `smaller --cache-mib`.
- [ ] Run (the second case fails), change, run; then the whole file and `-p 'test_service.py'`.
- [ ] Commit `dev89: the Qwen4 memory warning below 40 GiB`. Final checks.

### Must not change

The 48 GiB outputs; the exit code (a warning never stops the server); the formula.

### Done when

The new test passes and the 48 GiB assertions of the same file are untouched.

### Not known

The formula was fitted on the M4 Max only. With a bounded cache on 24 GiB it is an estimate: "about" stays.

## L3: the Qwen4 context below 40 GiB

**Source**: 24G-6. **Size**: S. **GPU**: no. **Depends on**: L2.
**Owner**: below 40 GiB, should Qwen4 (a) keep starting with 32768 and a note, (b) use the native server by default,
or (c) be called unsupported in the texts? Without an answer: (a), the package as written.

### What is wrong today

- `planner.qwen4_context(model)` ignores the memory: a UD-Q4_K_XL file on a 24 GiB Mac gets 262144, an ISTA build
  131072, right beside the note `start with a short context`.
- `redlite delegate` without `--native` asks for 131072 on every Mac (`cmd_delegate`, search `else 131072`).

Read, not run on such a Mac: Qwen4 was never run below 48 GiB.

### Files

`redlite/planner.py` (`qwen4_context`), `redlite/cli.py` (its call in `_qwen4_cmd`, the line in `cmd_delegate`, the
help of `serve --context` and `delegate --context`), `docs/REDLITE_DEV86_SUBAGENT.md` (search `131072`),
`tests/test_qwen4.py`, `tests/test_worker.py` (`DelegateNativeAndKeyTests.run_cli(argv, env, ram_gib=48)`).

### Decisions

- `qwen4_context(model, ram_bytes=None)`: below 40 GiB never more than `QWEN4_SMALL_CONTEXT = 32768`. With `None`, as
  today. `NATIVE_FULL_RESIDENCY_MIN_RAM_GIB` is the border, as elsewhere.
- `cmd_delegate` without `--native`: 131072 from 40 GiB, `QWEN4_SMALL_CONTEXT` below. `--context` and the login
  service's own context win, as today.
- `setup-pi --qwen4` without `--context`: the same number below 40 GiB, because it must agree with the server's
  window. Not with `--base-url` or a `--host` that is not a loopback one: there the server is another Mac, whose
  memory this one does not know, and 262144 stays. When I4 of track I is merged and picks the native server, its
  context wins. The help of `setup-pi --context` says so.
- The note about the 48 GiB Mac stays: 32768 is untested too.
- State in the report: on such a Mac, pi is now told 32768 also when a server with a larger context already runs.

### Steps

- [ ] `test_the_context_below_40_gib`: `serve --qwen4 --dry-run` with a UD-Q4_K_XL file at 24 GiB has `-c 32768`; at
  48 GiB `-c 262144`; with `--context 65536` at 24 GiB, 65536.
- [ ] `test_delegate_context_below_40_gib` with `run_cli([], {}, ram_gib=24)`: the worker gets 32768; at 48, 131072;
  with `--native` at 24, 65536.
- [ ] `test_setup_pi_context_below_40_gib`: `cli.main(["setup-pi", "--qwen4"])` with `detect` patched and
  `PI_CODING_AGENT_DIR` temporary: at 24 GiB `contextWindow` 32768 and `--context 32768` in the printed command; at
  48, 262144; at 24 with `--host mac.local`, 262144.
- [ ] Run (fail), change, run; then `-p 'test_qwen4.py'`, `-p 'test_worker.py'`, `-p 'test_service.py'`,
  `-p 'test_cli.py'`. Update the help and the page.
- [ ] Commit `dev89: a 32768 context for Qwen4 through llama.cpp below 40 GiB`. Final checks.

### Must not change

Every number at 40 GiB and more; `qwen4_native_context` (65536 below 40 GiB); an explicit `--context`.

### Done when

The three tests pass.

### Not known

Whether 32768 fits a 24 GiB Mac with any Qwen4 build. Track N's runbook asks for it; do not write that it does.

## L4: MTP is checked against the GPU limit with `--batch` too

**Source**: CP3. **Size**: S. **GPU**: no. **Depends on**: L1. **Owner**: none.

### What is wrong today

`_gpu_tuning` in `redlite/cli.py` asks the planner only `if wired > 0 and full and batch is None`. With `--batch N`,
or when no plan fits (`plan is None`), MTP stays on. On a 24 GiB Mac with the limit at 21741, `-c 32768 --batch 512`
starts with MTP: it needs 22302 MiB, the case that ran out of GPU memory on the M4 Pro in dev55 (see the comment above
`NATIVE_GPU_BASE_MIB` in `redlite/planner.py`). The missing check was read and shown with dry runs by the study.

### Files

`redlite/planner.py` (`native_gpu_plan`), `redlite/cli.py` (`_gpu_tuning`), `tests/test_native_defaults.py`
(`GpuPlanTests`, `ContextAwareFitTests` for a call of `_gpu_tuning`).

### Decisions

- `native_gpu_plan(residency, wired_mib, context, mtp_available, batch=None)`: with a batch, only that chunk is tried,
  with MTP and then without. The return value stays `(batch, mtp)` or `None`.
- `_gpu_tuning` calls it whenever `wired > 0 and full`. The user's `--batch` is never changed.
- `None` (nothing fits): MTP is dropped with the existing message `MTP off: it does not fit the GPU limit (W MiB) at
  context N`; the chunk is the user's, else 512. The run is not refused: the need is an estimate.
- The message `prefill chunks of N tokens to fit the GPU limit` appears only when the launcher chose the chunk.

### Steps

- [ ] `test_mtp_is_checked_with_a_given_batch`, `chat --dry-run` on a file named as the Instruct IQ2_XXS with the head
  beside it, residency (17316, 1083 MiB), 24 GiB, limit 21741:
  `-c 32768 --batch 512` and `--batch 2048`: `MTP off`, no `--mtp`, the given `--batch` kept;
  `-c 4096 --batch 512`: `--mtp` there (it needs 20958).
- [ ] `test_mtp_goes_when_nothing_fits`: limit 21000, `-c 65536 --kv f32 --cache-mib 17316`: no `--mtp`,
  `--batch 512`.
- [ ] `test_the_mtp_check_counts_both_slots`: the same file and limit 21741, `serve --native --batch 512 -c 16384`:
  `--mtp` there (21534); with `--parallel 2`: `MTP off` (22374: the check uses `native_plan_context(context, 2)`).
- [ ] Run (fail), change, run; then the whole file and `-p 'test_native_mtp.py'`.
- [ ] Commit `dev89: MTP is checked against the GPU limit with --batch too`. Final checks.

### Must not change

The default GPU limit (`wired == 0`) and its 70 % rule; the choices of `native_gpu_plan` without a batch; `--no-mtp`.

### Done when

The tests pass, and `GpuPlanTests` passes unchanged.

### Not known

Nothing; the run that failed cannot be repeated without a 24 GiB Mac.

## L5: an Intel Python on Apple Silicon

**Source**: CP9. **Size**: S. **GPU**: no. **Depends on**: nothing. **Owner**: none.

### What is wrong today

Under an Intel Python (Rosetta) `platform.machine()` is `x86_64`. `redlite doctor` then prints `Apple Silicon : NO` on
an Apple M4 Max, and every engine command refuses to start (ran by the study). The engines are separate arm64 programs
and would run.

### Files

`redlite/hardware.py` (`HardwareInfo`, `detect`), `redlite/cli.py` (`cmd_doctor`, `cmd_bootstrap`), new
`tests/test_hardware.py`.

### Decisions

- In `detect`: Darwin, machine `x86_64` and `_sysctl("hw.optional.arm64") == "1"` give `machine="arm64"` and
  `translated=True`. `translated: bool = False` is the last field of `HardwareInfo`, so existing calls still work.
- `doctor` prints below its Apple Silicon line `note          : this Python is an Intel build running under Rosetta`.
  Its `--json` gets the key `translated` (bool) beside `performance_cpus`.
- `cmd_bootstrap` runs its script as `["/usr/bin/arch", "-arm64", script]` when translated, because
  `scripts/bootstrap_macos.sh` refuses when `uname -m` is not `arm64`.

### Steps

- [ ] `tests/test_hardware.py`: patch `platform.system`, `platform.machine` and `hardware._sysctl`. Rosetta:
  `is_apple_silicon` and `translated` true. Intel Mac (the key is missing, `_sysctl` gives `None`): both false. arm64:
  true and false. Linux `x86_64`: both false.
- [ ] `tests/test_cli.py`: `doctor` with a translated hardware prints `Rosetta`, exit 0; `bootstrap` passes `arch`.
  The `mock.Mock(...)` hardware of `DoctorTests.run_doctor` and `LauncherErrorsTests.main` gets `translated=False`:
  a `Mock` answers any attribute with a true value that `json.dumps` refuses.
- [ ] Run (fail), change, run; then `-p 'test_cli.py'`, `-p 'test_planner.py'`.
- [ ] Commit `dev89: an Intel Python on Apple Silicon is not an Intel Mac`. Final checks.

### Must not change

A real Intel Mac and Linux are refused as today.

### Done when

The new file passes. If an Intel Python is at hand, `arch -x86_64 PYTHON -m redlite.cli doctor` says YES; do not
install one for this.

### Not known

Whether a child of a translated process starts as arm64 in every case. For an arm64-only file it must; the engines are
arm64 only. The bootstrap script is the exception, hence `arch`.

## L6: a warning for options the chosen engine ignores

**Source**: CP10. **Size**: M. **GPU**: no. **Depends on**: L1 to L4 (same functions).
**Owner**: none (a warning; making it an error would be his choice, and is not proposed).

### What is wrong today

`redlite serve` takes the options of three engines and drops those that do not apply (most of them ran by the study;
`--force` and `--quiet-warning` read, not run):

- plain `serve MODEL`: `--kv --cache-mib --batch --no-mtp --no-lookup --exact-routing --coder --steer* --parallel`;
- `serve --native`: `--mode --force --quiet-warning`;
- `serve --qwen4`: `--batch --cache-mib --coder --steer* --parallel --exact-routing --no-lookup --mode --force
  --quiet-warning`; with `--native` the same except `--batch` and `--cache-mib`;
- `run --single-turn` when the plan is `ssd-cpu`.

A user who forgets `--native` believes to have the half K/V cache or a bounded cache.

### Files

`redlite/cli.py` (`cmd_serve`, `_qwen4_cmd`, `cmd_run`, the `serve` parser, search `sub.add_parser("serve"`),
`tests/test_cli.py`.

### Decisions

- A table `SERVE_OPTIONS: dict[str, frozenset[str]]` from an option's `dest` to the modes that use it. The modes are
  `llama`, `native`, `qwen4`, `qwen4-native`. Options that every mode uses are in the table too.
- `_warn_ignored(args, mode)` prints one line on stderr for all of them:
  `[redlite] warning: --kv, --batch have no effect here (options of redlite serve --native)`. The words in brackets
  name the first mode that takes the first option: `redlite serve --native`, `redlite serve --qwen4`, `redlite serve
  --qwen4 --native`, `redlite serve MODEL`.
- "Given" means that the value differs from the parser's default (`build_parser().parse_args(["serve"])`). The
  option's name is `--` and its `dest` with `-` for `_`, but `extra` is `--engine-args`. An option given with its
  default value is not reported; the defaults do not change.
- Called in `cmd_serve` for `llama` and `native`, and at the start of `_qwen4_cmd` for the other two, so `redlite
  service install` gets it too.
- Combinations refused today (`--state-dir`, `--idle-unload`, `--kv` with `--qwen4` alone, `--engine-args` with
  `--native`) stay refused. In the table they are listed with the modes that take them.
- `run --single-turn` on `ssd-cpu`: `[redlite] warning: --single-turn has no effect with ssd-cpu`.
- The exit code never changes. Numbers are not checked here: the engines refuse a negative one themselves.

### Steps

- [ ] `test_every_serve_option_has_an_entry`: walk the `serve` sub-parser's actions; every `dest` but `help` is a key
  of `SERVE_OPTIONS`, and no key is without an option.
- [ ] `test_an_ignored_option_is_named`: a subtest per option and mode that does not take it, with `--dry-run`: the
  option is in stderr, the exit code is that of the run without it. Skip the refused combinations by a list in the
  test.
- [ ] `test_no_warning_for_what_applies`: each fenced `redlite serve` command of the README with `--dry-run` prints no
  `have no effect`; the command lines `worker.server_command` builds, too.
- [ ] Run (fail), change, run; then `-p 'test_cli.py'`, `-p 'test_service.py'`, `-p 'test_worker.py'`,
  `-p 'test_qwen4.py'`.
- [ ] Commit `dev89: serve names the options it ignores`. Final checks.

### Must not change

Standard output, command lines, exit codes, and the plist `service install` writes.

### Done when

`redlite serve MODEL --kv f16 --dry-run` prints the warning and the same engine line as without `--kv`.

### Not known

Which such combinations the owner's scripts use: that is why it is a warning.

## L7: three small ones

**Source**: CP12 without its disk check. **Size**: S. **GPU**: no. **Depends on**: L6. **Owner**: none.

### What is wrong today

- When the memory size cannot be read, `ram_bytes` is 0 and `plan_for` still answers with a plan.
- `redlite/telemetry.py` runs `sysctl` by name. With `PATH=/usr/bin:/bin` it is not found (it is in `/usr/sbin`) and
  the swap is unknown (ran by the study). `redlite/hardware.py` already falls back to the full path.
- Three help texts are old (`redlite chat --help`, `redlite serve --help`): the model help says `IQ3_XXS when RAM >=
  40 GiB ... else IQ2_XXS`, while the order is G2, IQ3_XXS, F2, E3, IQ2_XXS; `--no-lookup` says `on by default with
  every expert resident and no MTP` in both commands, while since dev72 it is on with a bounded cache too.

The other two parts of CP12 are closed by `dev89/download-models`: the folder that `download --dry-run` made, and the
free disk space.

### Files

`redlite/planner.py` (`plan_for`, next to `context must be greater than zero`), `redlite/telemetry.py` (`snapshot`),
`redlite/cli.py` (the help strings), `tests/test_planner.py` (`fake_hw`), `tests/test_cli.py`.

### Decisions

- `plan_for` raises `ValueError("the memory size of this Mac could not be read")` when `hw.ram_bytes <= 0`. It ends in
  one line like the context's error. The native commands are not changed: they fall back to the bounded cache.
- `snapshot` runs `/usr/sbin/sysctl`. `memory_pressure` is in `/usr/bin` and stays.
- The model help: `default: the best native model in the models folder that this Mac can hold with every expert
  resident, else a 24 GiB one`. `--no-lookup`: `on by default when no MTP head is used`.

### Steps

- [ ] `test_an_unknown_ram_size_is_an_error`; `test_the_swap_is_read_with_a_short_path` (patch `telemetry._run`,
  assert the first word of the command); a help test that `chat --help` has no `else IQ2_XXS`.
- [ ] Run (fail), change, run; then `-p 'test_planner.py'`, `-p 'test_telemetry.py'`, `-p 'test_public_text*.py'`.
- [ ] Commit `dev89: small launcher fixes`. Final checks.

### Must not change

Any plan with a known memory size; what `dev89/swap-locale` does to the same function (`LC_ALL=C`).

### Done when

`env PATH=/usr/bin:/bin PYTHON -m redlite.cli pressure` shows the swap in use on the M4 Max.

### Not known

Nothing.

## L8: what the llama.cpp launcher commands are

**Source**: CP11. **Size**: S for the marks; M if the owner chooses (b) in full. **GPU**: no. **Depends on**: L7.
**Owner**: two questions, below. Without answers only the marks are made; nothing is removed, no default changes.

### What is wrong today

- In an installed copy `redlite plan FILE` answers `mode : metal-resident`, `budget pass : YES`, exit 0, and `run`,
  `bench`, `sweep` and plain `serve` then exit 2: the llama.cpp engines are not part of it (ran by the study).
  `redlite --help` lists them all without saying so, and `plan` never mentions the native runtime.
- `_is_field_validated_m4pro_24gb` in `redlite/planner.py` doubles the default context to 4096 for one machine, sold
  on 2026-12-20, because of the sweep of CP1, which ran with swap in use and very likely a raised limit.
- `redlite models` gives a fixed "default mode" per file; `iq2_xs` and `iq2_s` say `ssd-cpu`, while on 32 GiB and more
  the planner answers `metal-resident`.

### Questions for the owner

1. What happens to `plan`, `run`, `bench`, `sweep` and `ssd-cpu`? (a) Keep and repair everything: L9 (repair), L10 and
   L11 are done. (b) Recommended: `plan` says what can run here, the help marks the checkout-only commands, `ssd-cpu`
   is retired (L9, retire), L10 and L11 are done. (c) Freeze: `ssd-cpu` and `sweep` are removed, `run` and `serve` on
   Metal stay as the baseline; of L10 only `run` and `bench` are done, L11 is not.
2. The 4096 default of the M4 Pro 24 GiB: drop it (2048 on every 24 GiB Mac), or keep it with a corrected reason?

### Files

`redlite/cli.py` (`cmd_plan`, the help of `plan`, `run`, `bench`, `sweep`, `bootstrap`), `redlite/planner.py`,
`README.md` (search `Ask the planner`, or `docs/LAUNCHER.md`), `tests/test_cli.py` (`InstalledLayoutTests`),
`tests/test_planner.py` (`test_m4pro_24gb_18gib_profile_uses_4k_default`).

### Decisions (the marks, no answer needed)

- `plan` prints, after the plan, when the engine of its mode is not found: `note : the engine of this plan is not
  installed here (llama.cpp comes with a source checkout). Red Lite's own runtime: redlite chat FILE --dry-run`. In a
  checkout the bracket is `(redlite bootstrap builds it)`. `--json` gets `engine_present` (bool). Exit codes stay.
- The help of `run`, `bench`, `sweep` and `bootstrap` ends in `(source checkout only)`; plain `serve` says the same
  about its default engine.
- With an answer to question 2: drop the function, its test and the README's example, or change the reason to what
  `dev89/swap-locale` wrote.

### Steps

- [ ] `test_plan_says_when_its_engine_is_missing`, in both layouts: the note, `engine_present` false, exit 0; with a
  fake `llama-completion` in place, no note.
- [ ] `test_help_marks_the_checkout_commands`.
- [ ] Run (fail), change, run; then `-p 'test_planner.py'`, `-p 'test_public_text*.py'`.
- [ ] Commit `dev89: plan says when its engine is not here`. Final checks.

### Must not change

The plan's numbers, `plan`'s exit code 3 for a plan that does not fit, the 4096 default without an answer.

### Done when

In an installed layout `redlite plan FILE` prints the note.

### Not known

Whether anyone uses these commands. There is no telemetry and none is added.

## L9: `ssd-cpu` cannot run

**Source**: CP2. **Size**: S for the honest check; S to repair, M to retire. **GPU**: no.
**Depends on**: L8, question 1. **Owner**: that question. Without an answer: only the honest check and one README
sentence.

### What is wrong today

`scripts/bootstrap_macos.sh` builds the target `oversized-moe` only. That program starts `oversized-moe-run` or
`oversized-moe-serve`, which are separate targets of the pinned source. With a 45 GiB sparse file `redlite run` and
`redlite serve` end in `required runtime component not found`, exit 1, while `redlite doctor` says READY (ran by the
study). The README sends people to `redlite download quality`, 48.4 GB, for this mode.

### Files

`scripts/bootstrap_macos.sh` (search `--target oversized-moe`), `redlite/runner.py` (`oversized_cli`, `engine_status`,
`run_completion`, `run_server`), `redlite/model_catalog.py` (`recommended_mode`), `redlite/planner.py`, `README.md`
(search `download quality`), `docs/MEMORY.md` (search `SSD-backed`), `docs/BENCHMARK.md` (search `Oversized Q4`),
`tests/test_runner.py`, `tests/test_planner.py`, `tests/test_cli.py` (`test_a_missing_llama_cpp_engine` runs both
`ssd-cpu` commands).

### Decisions

- **Honest check, in every case**: `oversized_cli(component)` with `component` `"run"` or `"serve"` needs
  `oversized-moe-COMPONENT` in `OMR_BIN` besides `oversized-moe`; `oversized-moe-run` alone is enough for `"run"`, as
  today. Missing: `EngineMissing`. `engine_status()["oversized_moe"]` is true only when both components are there. The
  README says beside the 48.4 GB download that the mode does not run at the moment.
- **Repair** (answer a): the bootstrap builds `oversized-moe oversized-moe-run oversized-moe-serve`. One real check
  needs the 48.4 GB file: ask before downloading it, and do not call the mode working before that run.
- **Retire** (answers b, c): `plan` gets a third answer, `mode : none`, `budget pass : NO`, reason `does not fit this
  Mac's memory: redlite chat FILE streams the experts of a supported file from the SSD`, exit 3; `--mode ssd-cpu` is
  refused with one line; the engine leaves the bootstrap, `runner.py` and `doctor`; the catalog entries `iq2_xs`,
  `iq2_s` and `q4_k_m` and the aliases `balanced`, `quality`, `q4` go; the pages say when and why.

### Steps

- [ ] `test_the_ssd_engine_needs_its_component` in `tests/test_runner.py`: a temporary `OMR_BIN` with only
  `oversized-moe`: `oversized_cli("run")` and `("serve")` raise `EngineMissing`, the status is false; with the
  components, the path of `oversized-moe`.
- [ ] Run (fails: a path is returned), change, run. Commit `dev89: doctor does not call half an engine ready`.
- [ ] After the answer: repair or retire, with its own tests first (retire: `plan_for` on a 45 GiB sparse file at
  24 GiB gives mode `none`; the catalog test's set of keys) and its own commit. Final checks.

### Must not change

Before an answer: the catalog, the planner, the bootstrap.

### Done when

`redlite doctor` on the main checkout says NOT BUILT for the oversized engine until its components are there.

### Not known

Whether the pinned source still builds the two targets on macOS 27: with answer (a) build them first, in a scratch
folder.

## L10: `kill` and Ctrl-C for `run`, `bench` and `sweep`

**Source**: CP4. **Size**: M. **GPU**: no. **Depends on**: L8, question 1 (which commands stay).
**Owner**: that question. Without an answer: not done.

### What is wrong today

`run_completion` and `run_bench` in `redlite/runner.py` end in `subprocess.call(cmd)`. A SIGTERM ends the launcher and
leaves the engine running (ran by the study with a fake engine). Ctrl-C in `run` ends the chat instead of the answer.
`run_server` already goes through `call_native_foreground`.

### Files

`redlite/runner.py` (`call_native_foreground`, `run_completion`, `run_bench`), `redlite/benchmark.py` (`run_sweep`,
search `subprocess.run(cmd`), `tests/test_runner.py` (`ForegroundCallTests`).

### Decisions

- llama-cli takes the first SIGTERM as an interruption of the answer and leaves only at the second signal
  (`tools/cli/cli.cpp` of the pinned llama.cpp, `signal_handler`; read, not run). So `call_native_foreground(cmd,
  kill_after=None)`: with a number, a child still alive that many seconds after a forwarded SIGTERM gets SIGKILL.
  `run` passes 5. The servers pass nothing: they may take longer to end an answer.
- The handler only sends the signal and notes the time; the waiting loop does the rest (`proc.wait(timeout=...)`), for
  the reason the function's comment gives about `Popen`'s lock.
- `run`: Ctrl-C goes to the engine alone and stops the answer; a second one ends it.
- `bench`: `call_native_foreground(cmd, kill_after=5)`. llama-bench has no handler: Ctrl-C ends it. The launcher
  returns 130.
- In these three commands a negative return code -N of the engine becomes 128 + N (130 after SIGINT, 143 after
  SIGTERM, 137 after SIGKILL). `call_native_foreground` still returns what `wait()` gives.
- `sweep`: `Popen` and `communicate()`, SIGTERM forwarded, then the sweep ends with 143; Ctrl-C ends engine and sweep,
  130. The rows measured before are still written to the output file.

### Steps

- [ ] In `ForegroundCallTests`, a fake engine that ignores the first SIGTERM: `kill_after=0.3` ends within 3 seconds
  and the child is gone; without it the call still waits (end it with a second signal).
- [ ] A SIGTERM to a real `redlite run`, `bench` and `sweep` with fake engines: no child is left (`os.kill(pid, 0)`
  raises `ProcessLookupError`).
- [ ] SIGINT to `sweep` during its second depth: exit 130, the file has the first row.
- [ ] Run (fail), change, run; then `-p 'test_runner.py'` and `-p 'test_cli.py'`.
- [ ] Commit `dev89: run, bench and sweep stop with their engine`. Final checks.

### Must not change

The servers and `chat`: same signals, same exit codes, no SIGKILL.

### Done when

The tests pass and leave no process behind.

### Not known

How llama-cli behaves at the first Ctrl-C with `--single-turn`: read `cli.cpp` at the pinned commit.

## L11: `sweep` keeps its results and says when it measured nothing

**Source**: CP5, parts 1 and 2. **Size**: S. **GPU**: no.
**Depends on**: L8, question 1; `dev89/first-fixes`. **Owner**: that question. Without an answer: not done.

### What is wrong today

In `run_sweep` (`redlite/benchmark.py`): `--dry-run` writes the output file, with return codes 0 and no numbers, over
a real result, because the default is always `benchmarks/redlite-sweep.json`; a sweep in which every depth was skipped
ends in 0; one stopped by swap growth or low memory ends in 0 too (ran by the study with fake engines).

### Files

`redlite/benchmark.py` (`run_sweep`), `redlite/cli.py` (the `sweep` parser, search `redlite-sweep.json`), new
`tests/test_benchmark.py`. `docs/BENCHMARK.md` (search `Fast field sweep`) passes its own `--output` and gets one
sentence on the default name and the exit codes; no other page names the default file.

### Decisions

- `--dry-run` writes no file and says nothing about one.
- The default name is `benchmarks/redlite-sweep-YYYY-MM-DD-HHMMSS.json` (UTC, the time of `created_at`). A name given
  with `--output` that exists is overwritten, because the user chose it. `--output ""` writes none, as today.
- Exit codes: an engine's own code as today; 3 when every depth was skipped (the code of `plan` for a plan that does
  not fit); 4 when the sweep stopped because of swap growth or low memory. The file is written in both cases.
- `schema` stays 1. A new key `stopped` holds `null`, `"swap"` or `"memory"`.

### Steps

- [ ] `tests/test_benchmark.py`, with `subprocess.run` and `snapshot` patched: a dry run leaves an existing file
  untouched; all depths skipped, exit 3; swap grows by 1 GiB, exit 4 and `stopped` is `swap`; a good run, exit 0 and
  `stopped` is `null`; two runs with different times give two files.
- [ ] Run (fail), change, run; then `-p 'test_cli.py'`, `-p 'test_public_text*.py'`.
- [ ] Commit `dev89: sweep does not write over results and does not call a stopped sweep a success`. Final checks.

### Must not change

The table on the screen, the keys of the file, `benchmarks/m4pro-24gb-sweep-2026-09-02.json`.

### Done when

`redlite sweep FILE --dry-run` leaves `git status` clean.

### Not known

If L10 is done first, `subprocess.run` is `Popen` there: patch that instead.

## Not planned

- CP5, part 3 (a thread that samples memory while the engine runs): more code for a command that may go.
- CP7 (above 24 GiB the resident budget is higher than what the GPU may use, and `plan` ignores the GPU limit): no
  file of the catalog is affected, and a correction would send files to `ssd-cpu`, which does not run. Again after L9.
- CP8, step 2 (every expert resident by default on 32 and 36 GiB): nothing is measured on such a Mac. It waits for a
  tester; L1 prints the command to try.
- CP10, the checks on numbers: the engines refuse a negative number themselves.
- CP12, free disk space and the folder of `download --dry-run`: in work on `dev89/download-models`.

## Every item and where it goes

| Item | Work package |
|---|---|
| CP1 | in work on `dev89/swap-locale` |
| CP2 | L9 (waits for the owner) |
| CP3 | L4 |
| CP4 | L10 (waits for the owner) |
| CP5 | L11 for parts 1 and 2 (waits for the owner); part 3 not planned |
| CP6 | in work on `dev89/download-models` |
| CP7 | not planned |
| CP8 | L1 for step 1; step 2 not planned |
| CP9 | L5 |
| CP10 | L6; the number checks not planned |
| CP11 | L8 |
| CP12 | L7; its disk parts in work on `dev89/download-models` |
| NEW1 | in work on `dev89/swap-locale` |
| 24G-1 | L1 |
| 24G-5 | L1 |
| 24G-6 | L3 |
| 24G-7 | L2 |
