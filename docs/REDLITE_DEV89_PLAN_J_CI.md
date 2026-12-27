# dev89 plan, track J: the time the CI takes

> **For the implementer:** read sections 4 and 5 of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) first, then this
> page up to "WP list", then only your work package. One work package at a time, in this order, on one branch,
> `dev89/ci`, one pull request per package: most of them are proven only by a hosted run.

## Where this comes from

Lens `ci` of the read-only study of 2026-12-27, 10 items (CI-1 to CI-10), each checked by a second reader. "Hosted"
means GitHub's `macos-latest` and Linux runners, read from the logs of runs 52039092936 (a pull request), and
52043605305 (`main`, ff42b49). "Local" means the Apple M4 Max 48 GiB, macOS 27.3.1. Line numbers are those of
2026-12-27; a string to search for stands beside each.

| Seconds | hosted macOS, pull request | hosted macOS, `main` | hosted Linux, `main` | local |
| --- | --- | --- | --- | --- |
| `make native` | 875 | 2330 | 31 | 170 |
| `make sanitize` | 1075 | 1140 | 196 | 255 |
| `make test` | 531 | 534 | 286 | 361 |
| package | - | 168 | - | - |
| whole job | 2496 | 4187 | 523 | - |

The savings below overlap: do not add them up. Compiling C is not the problem (274 s before the first Metal test on
`main`, self-tests included).

## Track constraints

- The M4 Max cannot stand in for the hosted runner: a Metal suite takes about five minutes there and 16 s here. The
  implementer does not push; the integrator opens the pull request and hands back the run's log.
- No check may stop running without a line in the log that says so.
- `scripts/release.sh` reads job names and results: a change of a job's name or number changes it in the same commit.
- `local_ci.sh`, `make native`, `make sanitize` and `make test` go through `$GPU`, as one sequence.
- The scripts run on macOS's bash 3.2: no associative arrays, no `mapfile`.
- The track's result page is `docs/REDLITE_DEV89_CI.md`, a section per package, with "Entries for shared files" at its
  end. When job names or times change, it must hold new text for: `CLAUDE.md` ("The macOS job takes 50 to 58
  minutes"), `README.md` ("`scripts/dev/local_ci.sh` runs the model-free checks"), and `docs/REDLITE_DEV88_RELEASE.md`
  (search "macOS").

## WP list

1. **J1** The hosted log says where the time goes (CI-8, first step of CI-1).
2. **J2** Three macOS jobs instead of one (CI-2, CI-9).
3. **J3** The Python test files side by side (CI-5).
4. **J4** A Metal library compiled once per process in the tests (rest of CI-1), if J1's figure allows it.
5. **J5** Each K/V precision in one of the two builds on a pull request (CI-7), if J4 is stopped.
6. **J6** The two extra Metal runs move to a manual or nightly run (CI-4): waits for the owner.
7. **J7** Pull requests without native changes skip the native steps (CI-3): waits for the owner.
8. **J8** Merged branches on GitHub (CI-10): waits for the owner.

In work since before this plan: none.

## J1: The hosted log says where the time goes

**Source**: CI-8 and the first step of CI-1. **Size**: S to M. **GPU**: `local_ci.sh` once; one hosted pull request
run. **Depends on**: nothing. **Owner**: none.

**What is wrong today** (read, not run)
- `make test` takes 531 s on the hosted macOS and the sanitized server tests 342 s, against 286 and 159 s on Linux.
  Nothing says why: the step `Silences of 5 s or more in the logs of make native and make sanitize` of
  `.github/workflows/ci.yml` reads only those two logs, and the sanitized server tests print dots (one silence of 342
  s).
- A Metal suite opens the backend 61 times and compiles the same shaders each time. By a fit over the silences one
  open costs 3.3 to 4.1 s on that runner. How it splits is not known.

**Files**
- `.github/workflows/ci.yml`: `for step in native sanitize; do` and the step's name and comment.
- `scripts/sanitize_offline.sh`: the last command, `-p 'test_native_server*.py')`.
- `tests/test_workflows.py`: `class CiWorkflowTests`.
- `native/redmetal_topk.h` and `.m`: three new functions. `native/redmetal_engine.m`: `rl_metal_engine_library_extra`,
  `make_pipe`. `native/redmetal_engine_prefill.m`: `rl_metal_prefill_library`. `native/redmetal_qwen4.m`:
  `q4m_library`, `rl_qwen4_metal_open`, `kQ4VerifySource`. `native/redmetal_engine_selftest.m`: the pools of the
  kernel self-test.

**Decisions**
- The loop becomes `for step in native sanitize test; do` with a limit per log: 5 s, and 2 s for `test`. The step is
  named `Silences in the logs of make native, make sanitize (5 s or more) and make test (2 s or more)`.
- The sanitized server tests get `-v`. No test there has the word `warning:` in its name or docstring, which
  `local_ci.sh` searches for.
- The timer: with `RL_METAL_OPEN_TIMES=1` each successful `rl_qwen4_metal_open` prints one line on stderr when it
  ends, and each pool of the kernel self-test one line: `[redlite open] total T ms: engine A, prefill B, qwen4 C,
  verify D, pool E, pipelines F, pool pipelines G, specialized H, verify pipelines I, rest J`. Milliseconds without
  decimals. "rest" is the total less all others: buffers, weights and the expert cache. The first five are the five
  libraries. Engine and verify are both compiled by `rl_metal_engine_library_extra`: without extra source it is
  engine, with it verify.
- It is held in one place that every tool links, `native/redmetal_topk.m`, so no build script changes: `void
  redmetal_open_times_add(int part, double ms)` and `void redmetal_open_times_print(double total_ms)`, which prints
  and clears, and `void redmetal_open_times_clear(void)`, called first in `rl_qwen4_metal_open` and, in the kernel
  self-test, before each pool: the suite's kernel self-tests (`rl_qwen4_metal_select_selftest` and the like) compile
  the same libraries outside an open, and would be counted in the next one. The parts are an enum in the header, in
  the order above. Without the variable all return at once. No existing signature changes: the Python bridge links
  this file.
- `ci.yml` sets `RL_METAL_OPEN_TIMES: "1"` in the `env:` of the `local_ci.sh` step. A second new step, `if: always()`,
  prints for each of the two logs the number of `[redlite open]` lines and the median of every field (awk or Python 3,
  ten lines). Print every line of the first suite too. A log that is not there is passed over (J2 splits the job).
- **Rule for J4:** the sum of libraries and pipelines (all parts but "rest") per open, median over the second and
  later opens of the plain suite. At least 1.5 s: do J4. Under 1.5 s: J4 is stopped and J5 is done.

**Steps**
- [ ] Add `test_the_silences_step_reads_every_long_log`: the words after `for step in` in `ci.yml` are the steps of
      `scripts/dev/local_ci.sh` (lines that start with `step `, second word) without `ruff` and `compileall`. It fails
      with `['native', 'sanitize'] != ['native', 'sanitize', 'test']`.
- [ ] Change the loop, the name, the comment, and `-v`. The test passes. Run the awk by hand on a file of four stamped
      lines with gaps of 1, 3 and 6 s: for `test` two lines come out, for `native` one.
- [ ] Commit `dev89: the CI's log names slow Python tests`.
- [ ] The timer. `$GPU env RL_METAL_OPEN_TIMES=1 REDLITE_QWEN4_METAL_RUNS=default bash scripts/build_qwen4_metal.sh`
      prints more than 100 lines `[redlite open]`; without the variable none.
- [ ] Commit `dev89: RL_METAL_OPEN_TIMES says what an open of the Metal backend costs`.
- [ ] `$GPU scripts/dev/local_ci.sh`: `LOCAL CI: PASS`. Hand over for the hosted run.
- [ ] From that log: the figure of the rule and the ten slowest Python tests, into the result page.

**Must not change**: which tests run; stdout of any tool; the five library sources.

**Done when**: the page has the median open by part on the hosted runner, the verdict on J4, and the ten slowest
tests.

**Not known**: why Python tests take twice as long on that runner. On 2026-12-25 the same step took 188 s for 351
tests (`docs/WHAT_DID_NOT_WORK.md`), so most of the time came with newer tests. If single tests stand out, list them
for J3; do not shorten a deadline.

## J2: Three macOS jobs instead of one

**Source**: CI-2 and CI-9. **Size**: M. **GPU**: `local_ci.sh` once; one hosted pull request run. **Depends on**: J1
(same step of `ci.yml`). **Owner**: none.

**What is wrong today**
- The macOS job runs `make native`, `make sanitize` and `make test` one after the other, 42 minutes on a pull request.
  None needs what another made: `sanitize_offline.sh` builds only into `.deps/redmetal/sanitize`, and the Python tests
  compile their own echo server. Side by side the answer comes after the longest, about 18 minutes; on `main` about 39
  (its native step). Runner minutes do not fall.
- `scripts/release.sh` (`grep -qx success <<<"$macos"`) is content when one job named `macOS / ...` succeeded. With
  three jobs a green one would hide a red one. The second reader ran these lines on a made-up list (native success,
  sanitize failure): accepted.
- `tests/test_native_cli_options.py` runs `.deps/redmetal/redlite-server` and `redlite-generate` and skips with `...
  is not built` when they are missing (`def built`). The study names one class, `RefusedValueTests`;
  `BeforeTheModelTests` in the same file does it too. In a job without `make native` both would skip and nobody would
  see it.
- The packaging runs `redlite-qwen4 selftest` twice on the same bytes, 26 s: in `scripts/build_qwen4.sh` and again on
  the copy.

**Files**
- `scripts/dev/local_ci.sh`: the five `step` lines at the end.
- `.github/workflows/ci.yml`: job `macos`.
- `scripts/release.sh`: `macos="$(sed -n`. `scripts/package_release.sh`: `"$STAGE/bin/redlite-qwen4" selftest`.
- `tests/test_release_script.py` (`names = {`, the three tests with `macos` in their name), `tests/test_workflows.py`
  (`test_the_release_script_finds_the_jobs`, `test_runner_input_and_packaging`), new `tests/test_local_ci.py`.

**Decisions**
- `local_ci.sh [STEP...]`: steps `ruff compileall native sanitize test`. Without arguments all, in that order, as
  today. With arguments those named, in the order above. An unknown one: `local_ci.sh: unknown step 'X' (ruff,
  compileall, native, sanitize, test)` on stderr, exit 2, before anything runs. The last line stays `LOCAL CI: PASS`;
  with arguments it is `LOCAL CI: PASS (native)`, the steps separated by blanks. The five calls of the function
  `step` at the end stay as they are (J1's test reads them); it returns at once for a name that was not asked for.
- `ci.yml`: `strategy: fail-fast: false`, `matrix: step: [native, sanitize, test]`, `name: macOS / ${{ matrix.step
  }}`. The command is `bash scripts/dev/local_ci.sh ${{ matrix.step == 'test' && 'ruff compileall test' || matrix.step
  }}`. `runs-on` and the 90 minutes stay. `Install Ruff and the test-only packages` stays in all three: five seconds.
- After it, in the native job only (`if: matrix.step == 'native'`), a step `The option tests against the built tools`:
  `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_cli_options.py' -v`, output through `tee`; `is
  not built` in it is an error (`::error::a tool was not built: a test was skipped`), as the Linux job does for
  `jinja2`.
- Packaging: `if: matrix.step == 'test' && (github.ref == 'refs/heads/main' || github.event_name ==
  'workflow_dispatch')`. The test job is the shortest and `package_release.sh` builds its own binaries.
- `package_release.sh` runs the staged `selftest` only with `--no-build` (`[[ "$BUILD" == 1 ]] || ...`), with a
  comment that `build_qwen4.sh` has just run it on the same file.
- `release.sh`: `MACOS_JOBS="native sanitize test"`. For each name take the conclusions of the jobs called exactly
  `macOS / NAME`. First pass over all names: one with a `failure` and no `success` refuses with `the macOS CI job for
  $short failed (macOS / NAME); --allow-no-macos-ci does not waive that`. Second pass: a name without `success`
  refuses with today's sentence, `no successful macOS CI job for $short (found: FOUND)`, with `, macOS / NAME` after
  `$short`; with `--allow-no-macos-ci` it prints today's NOTE with the same addition and goes on. A successful rerun
  wins over an earlier failure, per name. A missing job is "found: none".
- Old commits with the single job are never released: `release.sh` only takes `origin/main`'s tip.
- In the test's fake `gh`, `macos=C` stands for all three jobs with conclusion C, so today's tests stay as they are;
  new keys `native`, `sanitize`, `test`.

**Steps**
- [ ] `tests/test_local_ci.py`, with fake `ruff`, `make` and `python3` first in PATH that write their arguments to a
      file, and a TMPDIR of its own: no argument runs ruff, compileall, native, sanitize, test in this order; `test
      ruff` runs ruff then test and ends with `LOCAL CI: PASS (ruff test)`; `nativ` exits 2 and runs nothing; a
      failing `make native` exits 1 with `FAIL  native`. The second and third fail today, because arguments are
      ignored.
- [ ] Change `local_ci.sh`; green; commit `dev89: local_ci.sh runs the steps it is asked for`.
- [ ] In `test_release_script.py`: `test_one_failed_macos_job_is_refused`
      (`linux=success,native=success,sanitize=failure,test=success`, with and without the flag: refused, `macOS /
      sanitize` in the message); `test_a_missing_macos_job_is_refused` (`linux=success,native=success,test=success`:
      `(found: none)`, waived by the flag with a NOTE that names `macOS / sanitize`);
      `test_a_failure_is_not_waived_behind_a_missing_job` (`native=cancelled,sanitize=failure,test=success` with the
      flag: refused as failed); `test_a_rerun_of_one_job_wins`
      (`native=success,sanitize=failure,sanitize=success,test=success`: exit 0). The first is accepted today:
      `AssertionError` on the exit code 0.
- [ ] In `test_workflows.py`: the matrix line of `ci.yml` holds the same names, in the same order, as `MACOS_JOBS` in
      `release.sh`; `fail-fast: false` is there; the new packaging `if:` word for word; `is not built` is searched
      for.
- [ ] Change `ci.yml`, `release.sh`, `package_release.sh` in one commit: `dev89: three macOS jobs, and a release wants
      all of them`.
- [ ] `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*release*.py' -v`, the same for
      `test_workflows.py`; then `$GPU scripts/dev/local_ci.sh`.
- [ ] Hosted run: three jobs, the option tests with 0 skipped in the native job. Record the times.

**Must not change**: `local_ci.sh` without arguments; the Linux job; `REDLITE_QWEN4_METAL_RUNS` on pull requests and
`main`; the names' start `macOS / `; that `release.sh build` runs its Metal self-test.

**Done when**: the hosted pull request run shows three green jobs, the longest near 18 minutes, and `release.sh check`
tests are green.

**Not known**
- Whether branch protection asks for a job by its present name, `macOS / local_ci.sh (Metal builds + self-tests)`. The
  integrator looks before the merge; if so the setting is the owner's to change, and the pull request waits.
- How many macOS jobs run at once for this account. If the three wait for each other, the answer is not earlier:
  compare start times in the first two runs, and write it down. Three jobs are also three chances that no runner takes
  one (8 of the last 24 merges had such a loss or a failure): rerun only that one.

## J3: The Python test files side by side

**Source**: CI-5. **Size**: M. **GPU**: no Metal, but ten runs on the idle machine through the lock, about 20 minutes,
and `local_ci.sh`. **Depends on**: nothing (J1's list helps). **Owner**: none.

**What is wrong today**: the tests wait, they do not compute. Nine files take 345 s locally for about 55 s of
processor time: `test_native_server_clients` 86 s, `test_gpu_job` 70, `test_native_server_idle` 56, `test_worker` 51,
`test_native_server_anthropic` 23 (measured one at a time while another job ran). They run one after the other in
`make test`, and the server files again in `make sanitize`. Locally they hold the GPU job lock all that time.

**Files**: new `scripts/dev/run_tests.py`, new `tests/test_run_tests.py`; `Makefile` (`test:`),
`scripts/sanitize_offline.sh` (last command). Afterwards `tests/test_native_server_clients.py` is split.

**Decisions**
- `python3 scripts/dev/run_tests.py [-j N] [--dir DIR] [PATTERN]`: PATTERN defaults to `test*.py`, DIR to `tests`, N
  to `min(4, os.cpu_count() or 1)`. Standard library only, Python 3.10.
- Each file is one process: `sys.executable -m unittest discover -s DIR -p FILE -v`, environment inherited, stdout and
  stderr together. Its output is printed whole when it ends, after a line `== FILE (S s)`.
- Order: longest first, from a small table in the script (the five files above, then `test_xhard_run`,
  `test_release_script`, `test_service`, `test_agent_eval`: the nine); others after them by name. A wrong table costs
  only time.
- `SERIAL = ("test_gpu_job.py",)`: these run alone, after the others have ended. It times windows of milliseconds. A
  file that turns out unstable is added there, with the reason in a comment; its deadlines are not made longer.
- Counting: `Ran N tests` (`Ran 1 test` for one) and `skipped=K` from each file's last lines. The last line:
  `run_tests: F files, N tests, K skipped, OK` or `run_tests: F files, N tests, K skipped, FAILED: a.py b.py`. A file
  counts as failed when its exit code is not 0 or when it ran no test (Python 3.12 exits 5 then, 3.10 exits 0: read
  the count). No file matching PATTERN is exit 2.
- Ctrl-C ends the children and exits 130.
- A file's output comes out at once, so in the stamped logs J1's silences no longer say which test is slow: the
  `== FILE (S s)` lines do. Let J1's step print them for `test` and `sanitize`.
- `make test` becomes `PYTHONPATH=. python3 scripts/dev/run_tests.py`; the sanitized server tests call it with
  `'test_native_server*.py'` and keep `REDLITE_SERVER_FAKE_BIN`. The search in `ci.yml` for skipped `jinja2` and
  `markdown-it-py` tests reads the same text as before, because `-v` output is printed whole.
- The split comes last, in its own commit: `test_native_server_clients.py` is one class of 68 tests and sets the floor
  (86 s). Its second half moves to `tests/test_native_server_clients2.py`. The name must match
  `test_native_server*.py`, or `make sanitize` loses it without a word. `test_native_server_idle.py` imports the
  module, `CHAT`, `MESSAGES` and `PINGS` from it and borrows methods of `ClientTests`: these stay where they are. The
  new file imports the module, not the class, or its tests run twice.

**Steps**
- [ ] `tests/test_run_tests.py`, with a temporary folder holding `test_ok.py` (two tests, one skipped), `test_bad.py`
      (one failing), `test_none.py` (no test): only `test_ok.py`: exit 0, last line `run_tests: 1 files, 2 tests, 1
      skipped, OK`; all: exit 1, last line ends `FAILED: test_bad.py test_none.py`, and the whole traceback of
      `test_bad.py` is in the output; pattern `test_zzz*.py`: exit 2; with `-j 4` the outputs of two files are not
      mixed. It fails first with `can't open file ... run_tests.py`.
- [ ] Write the script; green; commit `dev89: run_tests.py runs the test files side by side`.
- [ ] Before the switch: `make test` once through `$GPU`; note `Ran N tests` and `skipped=K`. Change `Makefile` and
      `sanitize_offline.sh`. The new last line must give the same N and K. Commit `dev89: make test and the sanitized
      server tests run four files at a time`.
- [ ] Ten runs in a row, one sequence through `$GPU`, plus one with `REDLITE_SERVER_FAKE_BIN` set to the sanitized
      server: all OK.
- [ ] The split; N is unchanged; commit `dev89: the client tests in two files`.
- [ ] `$GPU scripts/dev/local_ci.sh`; one hosted run on both systems.

**Must not change**: which tests run and their number; the hosted check on skipped tests; `python3 -m unittest
discover -s tests` still works.

**Done when**: eleven runs without a failure, the same N, and `make test` on the M4 Max near 100 to 170 s
(`test_gpu_job` runs alone after the rest).

**Not known**: whether the suite is stable side by side; that is the whole risk. Five test files ask for a free port
and close it before use (`free_port` in `test_native_cli_options.py`, and their own way, `bind(("127.0.0.1", 0))`, in
`test_worker.py`, `test_service.py`, `test_xhard_run.py` and `test_native_server_idle.py`): another process can take
it. If one fails for that, put it in `SERIAL`. If more than three files end there, stop, keep `-j 1` as the default
and write it down.

## J4: A Metal library compiled once per process in the tests

**Source**: CI-1, steps 2 and 3. **Size**: M. **GPU**: `local_ci.sh`; `scripts/regress_m4.sh --quick` on the
Qwen3-Next file; one hosted run. **Depends on**: J1's figure at 1.5 s or more per open. **Owner**: none.

**What is wrong today** (read, not run): a process that opens the Qwen4 backend 61 times compiles five libraries and
some 60 pipelines, the pool's pipelines, two specialized ones per weight type, and up to 15 of the verify pass each
time. The third run of the same binary still pays over 4 s an open in the footprint check, so the runner's system
keeps nothing useful.

**Files**: `native/redmetal_topk.m`, new header `native/redmetal_memo.h` (Objective-C, included only by `.m` files);
the compile sites: `newLibraryWithSource` in `redmetal_topk.m` (one), `redmetal_engine.m`
(`rl_metal_engine_library_extra`), `redmetal_engine_prefill.m` (`rl_metal_prefill_library` and three more),
`redmetal_qwen4.m` (`q4m_library`); the pipeline sites: `make_pipe`, the pool's pipelines,
`redmetal_topk_pool_specialize`, and the verify pipelines after `kQ4VerifySource` in `rl_qwen4_metal_open`. Tests:
`native/redlite_native_qwen4_metal_test.c`, `native/redmetal_engine_selftest.m`.

**Decisions**
- Three functions, defined in `redmetal_topk.m`, which every tool with one of the other files links: `id<MTLLibrary>
  redmetal_memo_library(id<MTLDevice> dev, NSString *source, NSError **err)`; `id<MTLComputePipelineState>
  redmetal_memo_pipeline(id<MTLDevice> dev, id<MTLLibrary> lib, NSString *name, MTLFunctionConstantValues *values,
  NSString *values_key, NSError **err)`; `uint64_t redmetal_memo_compiles(void)`, the number of real compilations of
  both kinds, declared in `redmetal_topk.h` too so that the C test reads it.
- Library key: `dev.registryID` and the whole source text, not a hash of it: the K/V precision is part of the text,
  and both precisions run in one process. Every site passes `options:nil` today; the helper does too.
- Pipeline key: the library object, the name, and `values_key`, a text with every function constant as `index=value`
  in order. `nil` when there are none. With constants and no key the pipeline is not kept.
- A mutex around both dictionaries. A failed compilation is not kept.
- Kept only with `RL_METAL_MEMO=1`, read at each call, so that a test can turn it off. Without it both compile as
  today and only count. The products do not set it.
- `redlite-qwen4-metal-test` and the kernel self-test set it at their start (`setenv(..., 0)`, so that
  `RL_METAL_MEMO=0` from outside wins). `footprint_check` and one cycle of `cycle_check` run with it off: they exist
  to test a real close and open.
- The timer of J1 stays around the calls.

**Steps**
- [ ] A new check in the metal test, `memo_check`: open and close the small fixture twice; `redmetal_memo_compiles()`
      rises on the first open and by 0 on the second; with `RL_METAL_MEMO=0` it rises by the same number both times;
      after the K/V precision changes (`setenv` and `rl_kv_set_half`, as `main` does), it rises again. It fails first
      at link time (`_redmetal_memo_compiles`), then, with the counter alone, with `memo: the second open compiled N`.
- [ ] The helpers, then the sites one file at a time, the Metal test after each. Commits `dev89: Metal libraries are
      kept between opens in the tests` and `... pipelines ...`.
- [ ] `$GPU scripts/dev/local_ci.sh`, then `$GPU scripts/regress_m4.sh MODEL --quick` on the Qwen3-Next file.
- [ ] Hosted run: the suites' times against J1's.

**Must not change**: kernel texts, results, the path without the variable, existing signatures in `redmetal_topk.m`,
the footprint limits.

**Done when**: `memo_check` is green and a hosted suite is at least 20 % shorter than the 296 to 367 s of
2026-12-27.

**Not known**: how much of an open is left. **It ends** when the hosted suite is less than 20 % shorter: revert it,
write it up, do J5. A footprint check that fails with kept libraries means that a check was left with the variable on.

## J5: Each K/V precision in one of the two builds on a pull request

**Source**: CI-7. **Size**: S. **GPU**: `local_ci.sh`; one hosted run. **Depends on**: J4 stopped by its rule or by
J1's, and J2 (the job names). Do not do both J4 and J5. **Owner**: none (`main` and every local build keep all four
suites).

**What is wrong today** (read from run 52039092936): plain float32 333 s, plain half 301, sanitized float32 310,
sanitized half 296. The two builds have the same source; only the host code is instrumented.

**Files**: `native/redlite_native_qwen4_metal_test.c` (`for (int half = 0; half < 2; ++half)`),
`.github/workflows/ci.yml`, `tests/test_workflows.py`.

**Decisions**
- `RL_QWEN4_TEST_KV`: unset or empty is both, `f32` or `half` is one. Anything else: `RL_QWEN4_TEST_KV: "X" is not f32
  or half` on stderr and exit 1 before the first check: a typing error must not run nothing and pass.
- What is left out is printed: `=== K and V in half: SKIPPED (RL_QWEN4_TEST_KV=f32) ===`.
- `footprint_check` (in `main`) and `precision_check` (in `suite()`) run in both builds, whatever the variable says.
- `ci.yml`, on pull requests only: `f32` in the native job, `half` in the sanitize job, empty otherwise, in the `env:`
  of the `local_ci.sh` step: `RL_QWEN4_TEST_KV: ${{ github.event_name == 'pull_request' && (matrix.step == 'native' &&
  'f32' || matrix.step == 'sanitize' && 'half') || '' }}` (one line in the file).
- Lost before a merge: a host memory error only in the float32 path, an `-O3` fault only in the half path. `main`
  finds both.

**Steps**
- [ ] By hand on the built test: `RL_QWEN4_TEST_KV=f16` runs everything today; that is the failing case.
- [ ] Change `main`; `f16` exits 1 at once; `f32` prints one `===` suite and one SKIPPED line. The build script runs
      the refusal too, so that it stays tested.
- [ ] `test_workflows.py`: the expression of `ci.yml` word for word, with `pull_request` in it. Commit `dev89: a pull
      request tests each K/V precision in one build`.
- [ ] `$GPU scripts/dev/local_ci.sh`; hosted run.

**Must not change**: what `main` and a local build run. **Done when**: the hosted native and sanitize jobs are each
about 300 s shorter.

**Not known**: nothing further.

## J6: The two extra Metal runs move to a manual or nightly run

**Source**: CI-4, the cheap variant. **Size**: M. **GPU**: no; one hosted run. **Depends on**: J2. **Owner**: question
J-1 below. Without an answer `main` stays as it is.

**What is wrong today**: for each of the last 24 merges the tree on `main` was, byte for byte, the one its pull
request had tested. What `main` adds is two of the three runs of the Metal test, about 23 minutes, and the packaging.
In those 24 merges `main` never found a fault after a pull request whose macOS job had really passed. With J2, `main`
answers after about 39 minutes, more than half of it this.

**Files**: `scripts/build_qwen4_metal.sh` (`REDLITE_QWEN4_METAL_RUNS`), `.github/workflows/ci.yml`, new
`.github/workflows/metal-extra.yml`, `scripts/release.sh`, their two test files.

**Decisions**
- `REDLITE_QWEN4_METAL_RUNS`: `all` (the default), `default` (the first run), `others` (the two others only). Another
  value is an error, exit 2; today it silently means all.
- `ci.yml` uses `default` on `main` too. The new workflow has `workflow_dispatch` and a nightly `schedule`, one job
  named `macOS extra / Metal`, `contents: read`, and runs only the build script with `others`. A nightly run repeats
  an unchanged commit: finding out would need one more permission.
- `release.sh` also asks `gh run list --workflow metal-extra.yml --commit HEAD_HASH` (today it lists only `ci.yml`;
  the fake `gh` of the tests must tell the two apart) and wants a successful `macOS extra / Metal` for the commit; the
  refusal names the command, `gh workflow run metal-extra.yml`. `--allow-no-macos-ci` treats it as the other macOS
  jobs.
- The larger variant (`main` skips everything the pull request proved) is not planned: it needs a lookup of other
  runs, a new permission and trust in skipped jobs.

**Steps**
- [ ] Failing tests: release refused without the extra job; `ci.yml` and the new file as described; a wrong value of
      the variable exits 2.
- [ ] The change in one commit: `dev89: the extra Metal runs are a workflow of their own, and a release wants it`.
      Hosted run of both.

**Must not change**: a local build runs all three. **Done when**: `main`'s native job takes about as long as a pull
request's, and the tests are green.

**Not known**: whether a schedule is wanted at all; without one, only a release starts it.

## J7: Pull requests without native changes skip the native steps

**Source**: CI-3. **Size**: S. **GPU**: no; hosted runs. **Depends on**: J2. **Owner**: question J-1. Without an
answer everything runs.

**What is wrong today**: 16 of the last 24 merges changed no native file, and waited for the Metal tests all the same.
But by a strict list of harmless paths only 5 of 24 could skip them, with `scripts/dev/` (except `local_ci.sh`) 10 of
24.

**Files**: new `scripts/dev/ci_needs_native.py`, new `tests/test_ci_needs_native.py`, `.github/workflows/ci.yml`.

**Decisions**
- The list names what is harmless, never what is native: `docs/`, `site/`, `benchmarks/`, `integrations/`, `redlite/`,
  `*.md`, `tests/*.py`; with the owner's yes also `scripts/dev/`. Native in spite of it: `tests/test_native_*.py`,
  `scripts/dev/local_ci.sh`, and `scripts/dev/run_tests.py`, which `make sanitize` runs after J3. An unknown path, or
  an empty list, runs everything.
- The script reads paths from stdin and prints `native=yes` or `native=no` with the path that decided it on stderr.
- `ci.yml`: checkout with `fetch-depth: 2`; on a pull request `git diff --name-only HEAD^1 HEAD` feeds the script. The
  steps of the native and sanitize jobs get an `if:`; the jobs themselves still run and report, with the line
  `SKIPPED: no native change`. Not `paths:` on the workflow. `main` and manual runs never skip.

**Steps**
- [ ] A table test, path by path (at least: `docs/a.md` no, `redlite/cli.py` no, `native/x.c` yes, `Makefile` yes,
      `VERSION` yes, `.github/workflows/ci.yml` yes, `tests/fixtures/x.txt` yes, `tests/test_native_server.py` yes,
      `scripts/dev/local_ci.sh` yes, `new/thing` yes, a mix yes, nothing yes).
- [ ] The script, then `ci.yml`; commit `dev89: a pull request without native changes skips the Metal builds`. One
      hosted run of each kind.

**Must not change**: `main` runs everything; if J6 is done too, nothing skipped here may count as passed for a
release. **Done when**: a documentation pull request answers after the test job alone.

**Not known**: a native break from a path thought harmless is seen on `main` only.

## J8: Merged branches on GitHub

**Source**: CI-10. **Size**: S, no code. **GPU**: no. **Depends on**: the owner. **Owner**: question J-1. Without an
answer nothing is deleted.

**What is wrong today**: GitHub reads `ci.yml` from the pushed branch. 59 merged branches still have the old `push:`
without a filter (counted in the local copy of the remote branches): on 2026-12-27 a push to `dev88/plan` ran 28
minutes of macOS (run 52049492714). Who pushed it is not known.

**Files**: none.

**Decisions**
- With a yes: `git fetch --prune`, then `git branch -r --merged origin/main` without `main`; the list goes to the
  owner and is deleted only after he has seen it. `dev87/followups` and `release/0.11.0`, already on his list, are in
  the same question.
- The lasting answer is GitHub's setting that deletes a head branch after its merge. It is the owner's to turn on.

**Steps**
- [ ] The list, with the last commit's date of each branch, to the owner.
- [ ] After his answer: the deletion, and the list of what was deleted (name and commit) in the result page.

**Must not change**: a branch that is not merged; tags; `archive/v0.3-alpha`. **Done when**: the second list is empty.

**Not known**: whether all 59 still exist on GitHub.

## Question for the owner

**J-1**, one answer for each of three points; without an answer nothing changes.
1. Move the two extra Metal runs from every merge to a manual or nightly run that a release requires? Saves about 23
   minutes a merge. Advice: yes.
2. May pull requests skip the Metal steps when they change only harmless paths: no, the strict list (5 of 24), or with
   `scripts/dev/` (10 of 24)? Advice: with `scripts/dev/`, after J2.
3. Delete the merged branches on GitHub (with `dev87/followups` and `release/0.11.0`), turn on automatic deletion,
   both, or neither? Advice: both.

## In work

Nothing of this track was in work on 2026-12-27.

## Not planned

- **CI-6**, the server tests run twice on macOS: after J2 the second pass is in the shortest job, after J3 it is as
  long as its longest file, and leaving it out would remove the only macOS run of a server core built without
  sanitizers.

## Every item

| Item | Where |
| --- | --- |
| CI-1 | J1 (measurement), J4 |
| CI-2 | J2 |
| CI-3 | J7 |
| CI-4 | J6 |
| CI-5 | J3 |
| CI-6 | not planned |
| CI-7 | J5 |
| CI-8 | J1 |
| CI-9 | J2 |
| CI-10 | J8 |
