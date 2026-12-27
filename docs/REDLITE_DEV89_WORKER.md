# dev89: the worker behind `redlite delegate`, and what its evaluation shows

Track W of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) (plan page:
[REDLITE_DEV89_PLAN_W_WORKER.md](REDLITE_DEV89_PLAN_W_WORKER.md)).

## Scope boundary

- Implemented: W1 (the agent evaluation records the failed hidden cases and keeps the work; `xhard_report.py` shows
  them), W2 (the tool limit of `redlite delegate` follows the time that is left), W3 (the report of a run stopped by
  the time limit says when a file last changed).
- Tested without a model: W1, with made-up suites and a fake driver (`tests/test_agent_eval.py`) and made-up result
  files (`tests/test_xhard_report.py`); W2 and W3, with fake `pi` scripts (`tests/test_worker.py`).
- Not run: no model, server, `pi` or `claude`. No agent run has written W1's new fields yet, none has run with
  W2's limit, and no real run has printed W3's line.

## W1. Failed cases and the kept work

`scripts/dev/agent_eval.py`:

- A record whose score is short of full has `failed_cases`, a list of `[name, reason]` (the reason cut at 200
  characters, its first line only), and `failed_count`, total less passed. A check prints at most 15 names, so the
  list can be shorter than the count.
- With `--keep`, the work directory of a task that has a check is copied to `KEEP/trees/ID.rRUN.UNIXTIME/` before
  the check is written into it, and the record has `tree`, that folder's name. Left out: `.git`, `__pycache__`,
  `.pytest_cache`, `.mypy_cache`, `.ruff_cache` and `.pi-sessions` directories, `*.pyc`, files over 1,000,000 bytes,
  anything that is not a file, a directory or a link, and every file that holds the value of
  `CLAUDE_CODE_OAUTH_TOKEN`. Links are copied as links. A copy that fails prints `tree of ID not kept: REASON` on
  stderr and the task is recorded without `tree`.

`scripts/dev/xhard_report.py`:

- The summary has one more column, `full score, over time`: per run, the tasks whose only problem is the time limit
  and whose hidden tests all passed.
- When at least two of the result files given have `failed_cases`, a third table has one row per task and case: `k/n`
  is the case failing in k of the n records of that task in that column, `-` a column without the task. At most 40
  rows, the most frequent first, then `... and N more`. The planner table of dev88 comes after it.

The token rule applies with every driver, not only `claude` and `alone`: it costs nothing when the variable is not
set. It does not cover a token written in another form (split, encoded), a file name or a link's target.

Two limits of the third table. `k` is a lower bound for a run with more than 15 failed cases, because the names past
the fifteenth are not printed. A result file from before this change has no names, so its records count in `n` and
never in `k`: give the script only newer files when the ratios matter.

Checked on the Apple M4 Max 48 GiB on 2026-12-27, CPU only:

- On the unsolved fixtures of the ten xhard tasks, the checks printed 8 to 15 `FAIL` lines, and the pattern read
  every one. No case name has a space.
- On the 38 `xhard_*.json` files under `.deps/` of the main checkout, one at a time and all together, the report
  printed the same text as before apart from the new column.

## W2. The tool limit follows the time that is left

`redlite delegate` killed a command after 600 s whatever `--timeout` was, so with the skill's `--timeout 540` a
command that hung took the whole run. Now, without `--tool-timeout`:

- each attempt takes the limit from the time it has left: a quarter of it, at most `worker.TOOL_TIMEOUT` (600 s): 135 s
  with `--timeout 540`, 300 s with 1200, 600 s from 2400 on;
- a call that carries a `timeout` of its own gets the longer of the two, at most half of the time left. A value that
  is not a number (pi sends the arguments before it checks them) is not looked at.

With `--tool-timeout S` every call gets S, as before, and 0 is never. The ceiling stays at 600 s: the question
whether it should go to 240 is the owner's and has no answer yet.

`worker.delegate(tool_timeout=None)` is the new default, so the evaluation's `delegate` and `review` drivers, which
pass none, get the new limit too.

What it does not cover: the limit is taken once, when the attempt starts, and counted from the start of each call. A
command that starts to hang in the last quarter of an attempt can still take it to the time limit.

Known cost, from the study of the logs of 2026-12-27 (not counted again here): of 979 commands, 955 took under 60 s.
Two stress tests of `fast_timeline` that set no `timeout` of their own and ended normally took 218 and 388 s; at
`--timeout 1200` the limit is 300 s, so the second would be killed.

An xhard run after this change does not compare directly with the runs before it: at a task limit of 1200 s the tool
limit is 300 s where it was 600 s. The evaluation page has to say so beside the first run after the change.

Checked on the Apple M4 Max 48 GiB on 2026-12-27 with fake `pi` scripts: `tests/test_worker.py`, 80 tests, passed.
Before the change the run with a hung command and `timeout=8` ended with exit 124 and no kill.

## W3. A stopped run's report says when a file last changed

A run stopped at the time limit has no closing report, so its reader could not tell a finished job still being tested
from half a job. Now its report has one more line at the end of "Files changed":

- `The last write or edit was PATH, 181 s into a run of 1200 s: none in the last 1019 s (changes made by shell
  commands are not seen).`
- or `The worker's write and edit tools changed no file (changes made by shell commands are not seen).`

The record (`--json`) has `last_write`: `{"path", "at_s", "run_s"}`, both counted from the start of the `delegate`
call over all its attempts, or null. It is there for every run; only the line is limited to the time limit. A `write`
or `edit` counts when its call ends without an error, whatever the file is (a scratch file too). `worker.run_pi` has
one more parameter, `writes`.

With `--review N`, `delegate_reviewed` takes `last_write` from the last fix, like `stopped`: the path and both times
are then that fix's own call. A fix that reaches the time limit without a `write` or `edit` prints "changed no file"
although the task's first run may have changed some, which the list above the line shows.

Checked on the Apple M4 Max 48 GiB on 2026-12-27 with fake `pi` scripts: `tests/test_worker.py`, 81 tests, passed.
Once, with a stand-in for `run_pi` and not in the suite: a write of a first attempt stopped as a loop stayed in the
report of a second one stopped by the limit, and `delegate_reviewed` took the fix's `last_write`. The names `write`
and `edit` and their argument `path` were read in the source of the installed pi 1.3.0; pi was not run.

## Entries for shared files

`CHANGELOG.md`:

- The agent evaluation (`scripts/dev/agent_eval.py`) records which hidden cases failed (`failed_cases`,
  `failed_count`) and, with `--keep`, keeps each checked task's final tree under `KEEP/trees/`. `xhard_report.py`
  counts the tasks that hit the time limit with a full score and, from two runs on, tables the failed cases.
- `redlite delegate` without `--tool-timeout` now kills a hung command after a quarter of the time the run has left,
  at most 600 s (135 s with `--timeout 540`, where it was never reached); a command that asks for more time itself
  gets up to half of it. `--tool-timeout S` works as before.
- The report of a `redlite delegate` run stopped by the time limit says which file the worker's `write` or `edit` tool
  changed last and when (or that they changed none); `--json` has `last_write`.

`CLAUDE.md`, `docs/ROADMAP.md`, `docs/WHAT_DID_NOT_WORK.md`: nothing.
