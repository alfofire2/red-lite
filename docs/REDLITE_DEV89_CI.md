# dev89: the time the CI takes

Track J of [REDLITE_DEV89_PLAN_J_CI.md](REDLITE_DEV89_PLAN_J_CI.md). J1 to J4 are implemented. The hosted
figures below are of their first complete run, 52326569600 of 2026-12-28 on pull request 136 (`macos-latest`).

## J1: the hosted log says where the time goes

- The step that lists silences reads the logs of `make native` and `make sanitize` (5 s or more) and of `make test`
  (2 s or more). `make test` runs with `-v`: the line after a silence names the test, or ends with its name in
  brackets when it has a docstring. The sanitized server tests run with `-v` too. **Since J3** the step prints the
  time of each test file instead, for `make test` and for the sanitized server tests.
- With `RL_METAL_OPEN_TIMES=1` each successful `rl_qwen4_metal_open`, and each pool of the expert cases of the
  engine's kernel self-test, writes one line on stderr:
  `[redlite open] total T ms: engine A, prefill B, qwen4 C, verify D, pool E, pipelines F, pool pipelines G,
  specialized H, verify pipelines I, rest J` (one line in the output). The first five are the five libraries. Without
  the variable nothing is printed. The times are collected in `native/redmetal_topk.m`
  (`redmetal_open_times_add`, `_print`, `_clear`).
- The macOS jobs set the variable. A second step prints the opens of the first Qwen4 Metal suite of the native and of
  the sanitize log, the median of every field, and the median of all parts but "rest" from the second open on. The
  26 pools of the kernel self-test come before that suite in the native log and are left out; in the sanitize log
  they follow it and are counted.

**Local field observation, not the figure of the rule.** Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, synthetic
model, `RL_METAL_OPEN_TIMES=1 REDLITE_QWEN4_METAL_RUNS=default bash scripts/build_qwen4_metal.sh`, one run, 134
opens. Medians over the second and later opens, in ms: total 12; engine, prefill, qwen4, verify, pool and verify
pipelines 0; pipelines, pool pipelines and specialized 1 each; rest 8. The sum of all parts but "rest", median per
open: 4 ms. The first open took 598 ms (engine 262, prefill 88, qwen4 89, pool 94, rest 52). Without the variable:
no `[redlite open]` line. This Mac keeps what it has compiled, so these figures say nothing about the hosted runner.

**On the hosted runner** (one run, the 69 opens before the half-precision suite):

- Median per open in ms, native job: total 4523; the five libraries 0 to 1 each; pipelines 1036, pool pipelines 2372,
  specialized 637, verify pipelines 545, rest 31. The sanitize job is alike: total 4437.
- **The verdict on J4: do it.** The rule was: the sum of all parts but "rest" per open, median over the second and
  later opens of the plain suite in the native job, at least 1.5 s. It is 4.4 s. These 69 opens add up to 316 s of the
  native job's 16 minutes, and the half-precision suite after them opens the backend 65 times more. The libraries cost
  nothing after the first open; the pipelines are made again each time.
- The ten slowest Python tests (`== test:` in the silences step), in seconds:
  `test_no_ping_when_text_went_out_less_than_ping_ms_ago` 23,
  `test_a_failed_load_is_an_error_and_the_next_request_tries_again` 12, `test_a_call_with_its_own_timeout_gets_more`
  10, `test_a_stream_that_arrives_while_unloaded_is_pinged_and_answered` 10, `test_refusal_lines_are_cut_and_limited`
  10, `test_storm` 10, `test_each_request_in_flight_has_its_own_id` 8, `test_one_job_at_a_time` 8,
  `test_pings_while_a_tool_call_is_written` 7, `test_health_answers_while_a_count_runs` 7 (two more took 7).

## J2: three macOS jobs instead of one

- `scripts/dev/local_ci.sh [STEP...]` runs the named steps of `ruff compileall native sanitize test`, in that order;
  without arguments all five, as before. The last line is `LOCAL CI: PASS`, with arguments `LOCAL CI: PASS (steps)`.
  An unknown step is exit 2 before anything runs.
- The hosted macOS job is three: `macOS / native`, `macOS / sanitize`, `macOS / test` (the last also runs ruff and
  compileall, and packages the release on `main` and on a manual run). `fail-fast` is off, each keeps the limit of
  90 minutes.
- The native job then runs `tests/test_native_cli_options.py` against the tools it built; a test skipped with `is not
  built` fails the job. In the test job those tests skip, as nothing is built there.
- `scripts/release.sh` wants a success of each of the three, by exact name. A failure without a success of the same
  name is refused with or without `--allow-no-macos-ci`; a name that gave no result is refused, or let through with
  the flag and a note that names it.
- `scripts/package_release.sh` runs the staged `redlite-qwen4 selftest` only with `--no-build`.

**On the hosted runner** (the same run): native 16 min 20 s, sanitize 20 min 9 s, test 7 min 47 s; the one job
before took 41 to 47 minutes on a pull request. The option tests ran in the native job, 10 tests, none skipped. The
three jobs did not start together: GitHub found no machine for native and test at first ("not acquired"), and it took
two reruns, so the run ended an hour after its first macOS job was offered. No run on `main` is recorded here yet.

**Branch protection** (looked up on 2026-12-28): `main` has no protection and no ruleset, so GitHub requires no job
by name.

## J3: the Python test files side by side

- `scripts/dev/run_tests.py [-j N] [--dir DIR] [PATTERN]` runs each test file in a process of its own, four at a
  time by default, longest first. A file's output is printed whole when it ends, after `== FILE (S s)`. The last line
  is `run_tests: F files, N tests, K skipped, OK` or `... FAILED: a.py b.py`; a file without a test counts as failed.
  Exit 0, 1 or 2 (no file matches). On Ctrl-C, TERM or HUP it ends every child, prints what the running files had
  written and exits 130, 143 or 129.
- `make test` and the server tests of `make sanitize` use it. The CI step on silences prints the `== FILE` lines of
  `sanitize` and `test`: with the output printed at once, the time stamps say nothing about a single test there.
- Two files run alone, after the others: `test_gpu_job.py` (windows of milliseconds) and
  `test_native_cli_options.py`. The second failed once in ten runs side by side
  (`test_serve_native_looks_at_the_port_as_serve_qwen4_does`, `2 != 0`): the test takes a free port, closes it and
  asks the launcher to use it. That another process took the port is the reading of exit 2; the message was not kept.
- `test_native_server_clients.py` is two files; the second half is `test_native_server_clients2.py`.

**Measured** on the Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, in the worktree without built tools, each
`make test` through the GPU job lock.

| `make test` | Wall clock | Tests, skipped |
| --- | --- | --- |
| before (one process), one run | 414 s | 708, 40 |
| after the switch, before the split, one run | 168 s | 710, 40 (two tests of the CI step are new) |
| after the split, ten runs in a row | 161 to 185 s | 710, 40 in each |

**On the hosted runners**, one run each: the job `macOS / test` took 4 min 18 s on the pull request (run 52367422917)
against 10 min 3 s on `main` before it (run 52364296088), the Linux job 5 min 38 s against 11 min 46 s.
| one more, against the sanitized server (`REDLITE_SERVER_FAKE_BIN`) | 159 s | 710, 40 |

The longest files in one run of the split suite: `test_worker.py` 74 s, `test_gpu_job.py` 72 s (alone),
`test_native_server_idle.py` 54 s, the two client files 51 s and 47 s.

A first sequence of the same eleven runs had the one failure above (run 8). The sequence in the table is the one
after `test_native_cli_options.py` was made to run alone. After it, `run_tests.py` got SIGINT and then SIGTERM 25 s
into the suite: exit 130 and 143, and none of the 9 processes below it was still alive one second later.

Not checked: Python 3.10 (not on this Mac; the script's tests ran on 3.12.3 and 3.14), and Linux.

## J4: what a process compiled is kept between opens in the tests

- `native/redmetal_memo.h` has two functions, defined in `native/redmetal_topk.m`: `redmetal_memo_library` (keyed by
  the device and the whole source text, so the two K/V precisions are two libraries) and `redmetal_memo_pipeline`
  (keyed by the library object, the kernel's name and a text of its function constants).
  `redmetal_memo_compiles` counts the real compilations of both kinds. The compile sites of the engine, the prefill,
  Qwen4 (the MTP verify pass too) and the expert pool go through them.
- Kept only with `RL_METAL_MEMO=1`, read at each call. `redlite-qwen4-metal-test` and the engine's kernel self-test
  set it unless it is already set; the products do not. The footprint check and one of the three reopen cycles run
  with it off.
- The Metal test has a memo check: on the Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, the first open of its
  fixture compiled 127 libraries and pipelines, the second 0, each open without the variable 127, and the first one
  with K and V in half 80.
- One change on the products' path: the expert pool no longer says `one or more top-k Metal functions were not
  found`; a missing kernel is reported by the pipeline that wanted it.
- **The gain on the hosted runner**, one run before (52326569600) and one after (52348244544), both on pull requests of
  2026-12-28: an open's compile parts, median from the second open on, 4436 ms before and 1 ms after in the native job;
  that job 16 min 20 s before and 5 min 59 s after, sanitize 20 min 9 s and 8 min 22 s. The rule asked for a suite at
  least 20 % shorter, so it stays. This Mac keeps what it has compiled, so its own times do not show it.
- Also run there on the same day: `scripts/dev/local_ci.sh` (PASS) and `scripts/regress_m4.sh --quick` on the
  Qwen3-Next IQ2_XXS file (pass=57 fail=0 skip=1).

## Scope boundary

- Implemented: J1 to J4. J5 to J8 are not.
- Tested without a model on the Apple M4 Max 48 GiB, macOS 27.3.1: `local_ci.sh` against fake `ruff`, `make` and
  `python3` (`tests/test_local_ci.py`), `release.sh` against a fake `gh` (`tests/test_release_script.py`), the text
  of `ci.yml` (`tests/test_workflows.py`), the open times with the synthetic model,
  `run_tests.py` on small test files of its own (`tests/test_run_tests.py`).
- Hosted: one run on a pull request, all four jobs green. Not run there yet: the packaging step, which only `main` and
  a manual run have. `scripts/package_release.sh` with the changed line was run on the M4 Max (2026-12-28).
- Measured: the times above, each in one run on shared machines. The local open times are a field observation.
