# dev89: the worker behind `redlite delegate`, and what its evaluation shows

Track W of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) (plan page:
[REDLITE_DEV89_PLAN_W_WORKER.md](REDLITE_DEV89_PLAN_W_WORKER.md)).

## Scope boundary

- Implemented: W1 (the agent evaluation records the failed hidden cases and keeps the work; `xhard_report.py` shows
  them), W2 (the tool limit of `redlite delegate` follows the time that is left), W3 (the report of a run stopped by
  the time limit says when a file last changed), W4 (the agent evaluation can give the worker a trial text), W5 (the
  worker is told that exit code 137 is the tool limit).
- Tested without a model: W1, with made-up suites and a fake driver (`tests/test_agent_eval.py`) and made-up result
  files (`tests/test_xhard_report.py`); W2 and W3, with fake `pi` scripts (`tests/test_worker.py`); W4, with a
  patched `run_pi` (`tests/test_worker.py`), a patched `delegate` (`tests/test_agent_eval.py`) and a fake launcher
  and evaluator (`tests/test_xhard_run.py`); W5, with a patched `run_pi` (`tests/test_worker.py`).
- Not run: no model, server, `pi` or `claude`. No agent run has written W1's new fields yet, none has run with
  W2's limit, no real run has printed W3's line, and no trial text or W5 sentence has reached a model.

## W1. Failed cases and the kept work

`scripts/dev/agent_eval.py`:

- A record whose score is short of full has `failed_cases`, a list of `[name, reason]` (the name cut at 80
  characters, the reason at 200, its first line only), and `failed_count`, total less passed. A check prints at most
  15 names, so the list can be shorter than the count.
- The check runs code that the model under test wrote. It is started without `CLAUDE_CODE_OAUTH_TOKEN` in its
  environment, the rest of the environment as before. In what it prints, the token's value is replaced by `[redacted]`
  before anything is read from it and before any cut: in the names, the reasons and the line of its stderr that
  `problems` holds.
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

The token rules apply with every driver, not only `claude` and `alone`: they cost nothing when the variable is not
set. They do not cover a token written in another form (split, encoded), a file name or a link's target.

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
command that starts to hang in the last quarter of an attempt can still take it to the time limit, and one that asks
for a long timeout of its own, in the last half.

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
are then that fix's own call. A fix without a `write` or `edit` does not erase an earlier one: the record keeps that
`last_write`, with its own times and `"before_review": true`, and a run stopped by the time limit prints
`The last write or edit before the last review was PATH, 181 s into a run of 1200 s; the fix after that review made
none (changes made by shell commands are not seen).`

Checked on the Apple M4 Max 48 GiB on 2026-12-27 with fake `pi` scripts: `tests/test_worker.py`, 81 tests, passed.
Once, with a stand-in for `run_pi` and not in the suite: a write of a first attempt stopped as a loop stayed in the
report of a second one stopped by the limit, and `delegate_reviewed` took the fix's `last_write`. The names `write`
and `edit` and their argument `path` were read in the source of the installed pi 1.3.0; pi was not run.

## W4. A trial text for the worker

`redlite/worker.py`:

- `delegate` has one more parameter, `note`: a text put after an empty line at the end of the user prompt of every
  attempt, a retry's too. `{minutes}` in it becomes the whole minutes the attempt has left, at least 1; other braces
  stay as they are.
- `delegate_reviewed` gives `note` and `append_system` to the task's run and to the fixes, not to the review.
- `redlite delegate` has no option for either: this is a tool of the evaluation. Without a text W4 adds
  nothing to the command line of pi (W5 adds its sentence).

`scripts/dev/agent_eval.py`:

- `--append-system TEXT|FILE` now also reaches the worker of the drivers `delegate` and `review` (before, only `pi`);
  a value that names a file is read. `pi` still gets the value as it is given.
- New `--append-prompt FILE`, for `delegate` and `review`: the file's text is the `note`.
- Exit 2, before any task: either option with `claude` or `alone`; `--append-prompt` with `pi`; an `--append-prompt`
  file that is not there; a file of either option that is empty.
- A record of a run with a text has `worker_text`: the first 12 hexadecimal digits of the SHA-256 of the system text
  and the prompt text joined by a NUL. Without a text the key is missing.

`scripts/dev/xhard_run.sh` reads `REDLITE_EVAL_APPEND_SYSTEM` and `REDLITE_EVAL_APPEND_PROMPT`, each a file. A file
that is not there or is empty, or one of them without `REDLITE_EVAL_NAME`: exit 2 before anything starts.

What this does not do: `xhard_report.py` does not read `worker_text`, and `--resume` does not compare it. Runs stay
apart in a table by their `REDLITE_EVAL_NAME` only, so each text needs a name that was not used for another one; the
runner asks for a name and cannot know whether it is new.

Checked on the Apple M4 Max 48 GiB on 2026-12-27, CPU only and with fakes: `test_worker.py` 82 tests,
`test_agent_eval.py` 28, `test_xhard_run.py` 13, `test_xhard_report.py` 5 and `test_cli.py` 30 passed, and
`ruff check redlite tests --select E9,F63,F7,F82` passed. Before the change the new tests failed, the worker's with
`TypeError: delegate() got an unexpected keyword argument 'note'`. `make test` and `scripts/dev/local_ci.sh` were not
run for this package.

## W5. The worker is told what exit code 137 means

A command killed by the tool limit usually comes back as `(no output)` and `Command exited with code 137`. By the
study of the logs of 2026-12-27 (not counted again here), in all 7 such events the model's next thought named memory,
but in at least five it also named a timeout or a hang: only the two `interp` runs plainly looked for the wrong cause.

The user prompt of every attempt of `worker.delegate`, a retry's, the review's and the fix's too, now ends, after an
empty line, with `worker.KILL_NOTE`:

```
A command that runs longer than 300 s without a timeout of its own is killed and shows exit code 137: that is the time limit, not memory.
```

- The number is the limit W2 gives this attempt, rounded down. With `--tool-timeout S` it is S and the words
  `without a timeout of its own` are left out, because every call then gets S.
- With `--tool-timeout 0` nothing is added. `inf`, which never kills either, adds nothing too.
- A text of W4 comes after the sentence, after an empty line of its own.
- The system prompt and the first line of the prompt, which is the task (or the retry note), are unchanged.

The evaluation's `delegate` and `review` drivers call `worker.delegate`, and the planner of the `claude` driver calls
`redlite delegate`, so their workers get the sentence; the `pi` driver starts `pi` itself and does not.

No effect on results is claimed: none was measured, and it is not known whether the model uses the sentence. The logs
of the next suite runs will hold such events: count what the model thinks after each. The sentence names one cause; a
command that something else ends with exit code 137 is not covered by it.

Checked on the Apple M4 Max 48 GiB on 2026-12-27, CPU only and with fakes: `test_worker.py` 83 tests,
`test_agent_eval.py` 28, `test_xhard_report.py` 5, `test_xhard_run.py` 13 and `test_cli.py` 30 passed, and
`ruff check redlite tests --select E9,F63,F7,F82` passed. Before the change the new test failed because the prompt was
the task alone. Two tests of earlier packages changed: W4's now allows the sentence between the task and the trial
text, and the reviewer's log test reads the first line of each prompt. `make test` and `scripts/dev/local_ci.sh` were
not run for this package.

## After the reviews

Each package passed an independent review, which left minor findings, and a security review of W1's commit left one
more. The sections above describe the branch with their follow-ups: the planner's token and the check (W1), an empty
trial file (W4), the line with `--review` (W3), the test of the trial-text errors, which now fails before a driver
starts anything, and tests for what the reviews' mutations showed unpinned.

Checked on the Apple M4 Max 48 GiB on 2026-12-27 at commit a1ac403, through the GPU job lock: `ruff check redlite
tests --select E9,F63,F7,F82` and `python3 -m compileall -q redlite scripts tests` passed, and `make test` ran 631
tests, OK, 38 skipped. `scripts/dev/local_ci.sh` was not run. No model, server, `pi` or `claude` was run.

## Entries for shared files

Applied with this branch (`CHANGELOG.md`, `CLAUDE.md`, `docs/README.md`, `docs/REDLITE_DEV86_SUBAGENT.md`).

`CHANGELOG.md`:

- The agent evaluation (`scripts/dev/agent_eval.py`) records which hidden cases failed (`failed_cases`,
  `failed_count`) and, with `--keep`, keeps each checked task's final tree under `KEEP/trees/`. `xhard_report.py`
  counts the tasks that hit the time limit with a full score and, from two runs on, tables the failed cases.
- `redlite delegate` without `--tool-timeout` now kills a hung command after a quarter of the time the run has left,
  at most 600 s (135 s with `--timeout 540`, where it was never reached); a command that asks for more time itself
  gets up to half of it. `--tool-timeout S` works as before.
- The report of a `redlite delegate` run stopped by the time limit says which file the worker's `write` or `edit` tool
  changed last and when (or that they changed none); `--json` has `last_write`.

- The agent evaluation can give the worker of the drivers `delegate` and `review` a trial text:
  `agent_eval.py --append-system TEXT|FILE` (now for them too) and `--append-prompt FILE` (at the end of the worker's
  prompt; `{minutes}` is the time left), or `REDLITE_EVAL_APPEND_SYSTEM` / `REDLITE_EVAL_APPEND_PROMPT` with
  `xhard_run.sh`. The reviewer does not get it; each record has `worker_text`, a hash of the two texts.

- `redlite delegate` tells the model, at the end of its prompt, the tool limit in seconds and that a command it kills
  shows exit code 137 (the time limit, not memory); with `--tool-timeout 0` nothing is added.

`CLAUDE.md`, after the line of `scripts/dev/xhard_run.sh` in "Commands":

```
REDLITE_EVAL_APPEND_SYSTEM=FILE / REDLITE_EVAL_APPEND_PROMPT=FILE scripts/dev/xhard_run.sh ...   # dev89: a trial text for the worker, not the reviewer (needs REDLITE_EVAL_NAME; records have worker_text)
```

`docs/ROADMAP.md`, `docs/WHAT_DID_NOT_WORK.md`: nothing.
