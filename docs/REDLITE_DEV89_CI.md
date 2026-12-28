# dev89: the time the CI takes

Track J of [REDLITE_DEV89_PLAN_J_CI.md](REDLITE_DEV89_PLAN_J_CI.md). J1 and J2 are implemented. **No hosted run
has been made with them yet**: every hosted figure below is open and says so.

## J1: the hosted log says where the time goes

- The step that lists silences reads the logs of `make native` and `make sanitize` (5 s or more) and of `make test`
  (2 s or more). `make test` runs with `-v`: the line after a silence names the test, or ends with its name in
  brackets when it has a docstring. The sanitized server tests run with `-v` too.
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

**Not yet run (hosted):**

- The median open by part on the hosted macOS runner: not yet run.
- The verdict on J4: not yet decided. The rule: the sum of all parts but "rest" per open, median over the second and
  later opens of the plain suite (the `make native` log of the native job). At least 1.5 s: do J4. Under 1.5 s: J4 is
  stopped and J5 is done. The step prints that figure for the native log.
- The ten slowest Python tests: not yet run. They are the largest figures under `== test:` in the silences step of
  the test job.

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

**Not yet run (hosted):** that the three jobs are green, their times (the plan expects the longest near 18 minutes
on a pull request), the option tests with 0 skipped in the native job, and whether the three jobs start together or
wait for each other (compare the start times of the first two runs).

**Branch protection** (looked up on 2026-12-28): `main` has no protection and no ruleset, so GitHub requires no job
by name.

## Scope boundary

- Implemented: J1 and J2. J3 to J8 are not.
- Tested without a model on the Apple M4 Max 48 GiB, macOS 27.3.1: `local_ci.sh` against fake `ruff`, `make` and
  `python3` (`tests/test_local_ci.py`), `release.sh` against a fake `gh` (`tests/test_release_script.py`), the text
  of `ci.yml` (`tests/test_workflows.py`), the open times with the synthetic model.
- Not run: the workflow itself on GitHub, so the matrix, the two new steps and the `if:` of the packaging have only
  been read and, for the shell and Python of the steps that read logs, tried by hand on local logs.
  `scripts/package_release.sh` was not run with the changed line.
- Measured: nothing on a hosted runner. The local open times above are a field observation.
