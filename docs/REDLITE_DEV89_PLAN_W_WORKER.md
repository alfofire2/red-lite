# dev89 plan, track W: the worker behind `redlite delegate`, and what its evaluation shows

> **For the implementer:** read sections 4 and 5 of `REDLITE_DEV89_PLAN.md` first (rules, environment, checks), then
> this page up to "W1", then only your work package. One work package at a time, in the order below. Line numbers are
> those of 2026-12-27; earlier packages move them, so search for the quoted string.

## Where this comes from

The lens "agent" of the study of 2026-12-27 (`.deps/dev89/study/agent_findings.md` in the main checkout, not in git):
9 items, A1 to A9, from the event logs of 84 of 94 task runs of the xhard suite (ten runs of ISTA IQ3_S, thinking
high, 1200 s per task, on the Apple M4 Max 48 GiB; different commits, settings and engines, so they describe failures
and compare nothing). 19 task runs failed: 7 at the time limit, 6 of them with every hidden test passing; 11 finished
and declared success with hidden tests failing; 1 was cut at the output limit. A second reader checked every item;
those corrections are part of the decisions here. The code was read again on 2026-12-27, after pull request 127.

Short names: **worker** = `redlite/worker.py`, **eval** = `scripts/dev/agent_eval.py`, **runner** =
`scripts/dev/xhard_run.sh`, **report** = `scripts/dev/xhard_report.py`, **skill** =
`integrations/claude-code/redlite-worker/SKILL.md`, **subagent page** = `docs/REDLITE_DEV86_SUBAGENT.md`.

| WP | What | Size | State |
| --- | --- | --- | --- |
| W1 | The evaluation keeps the names of the failed cases and the work | S | open |
| W2 | The tool limit follows the time that is left | S | open; its ceiling is a question for the owner |
| W3 | A stopped run's report says when a file last changed | S | open |
| W4 | A switch that passes a trial text to the worker | S | open |
| W5 | The worker is told what exit code 137 means | S | open |
| W6 | Trial: test scripts in files, not sent again inline | S | open |
| W7 | Trial: a time budget in the prompt | S | open |
| W8 | A small test of the reviewer on known defects | M | open |
| W9 | The brief and the review name every public name | S | open |

This is the second reader's ranking. W1 to W5 need no model. W6 to W8 are measurements whose rule is written before
the first run.

## Commands of this track

From the root of the worktree. Every test uses a fake pi and needs no model.

```bash
# one test (CPU); the other files are test_agent_eval.py, test_xhard_report.py, test_xhard_run.py, test_cli.py
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_worker.py' -k WORD -v
# "final checks" of a package that changes Python only
ruff check redlite tests --select E9,F63,F7,F82
$GPU make test
```

Results go to `docs/REDLITE_DEV89_WORKER.md`, created by the first package that lands, one section per package. Shared
pages (CHANGELOG, CLAUDE.md, ROADMAP, README, FINDINGS, WHAT_DID_NOT_WORK) are not edited: their entries go under
"Entries for shared files" of that page.

Rules for every text the worker reads: it is general and never quotes a task of the suite; it never enters the system
prompt when it holds a number that can change (the system prompt is the head of the conversation, and a follow-up with
the same `--session` would make the server read everything again); each text is measured by itself.

## W1: The evaluation keeps the names of the failed cases and the work

**Source:** A7, with the one column that is left of A8. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:**
none.

**What is wrong today.** Every hidden check prints `FAIL name: reason` for up to 15 cases and then `SCORE n/m`;
`run_task` reads only the SCORE line and records `check: score 30/32`. The work directory is temporary and gone. It
took a replay of the logs to see that refactor_split lost the same two cases in 3 of 3 replayed runs. And "8/10
passed" does not tell a wrong answer from a right one at the time limit: 6 of the 19 failures are full scores.

**Files:** eval 784, search `if "check" in task:`; 324, `SCORE = re.compile`; `scripts/dev/agent_tasks_xhard.py` 95,
`def finish():` (read only); report, `def summary`, `def main`. Tests: `tests/test_agent_eval.py` (class
`LostServerTests` shows how to run a made-up suite), `tests/test_xhard_report.py`.

**Decisions**

1. `FAIL = re.compile(r"^FAIL (\S+): (.*)$", re.M)` on the check's stdout. When there is a SCORE line and a case
   failed, the record gets `"failed_cases": [[name, reason[:200]], ...]` and `"failed_count": total - passed`. The
   count is there because the check prints at most 15 names. No failure: neither field. A reason over several lines
   keeps its first.
2. With `--keep` and a task that has a check, the final tree is copied to `KEEP/trees/ID.rRUN.UNIXTIME/` before
   `check_task.py` is written. `trees` is a name the drivers `claude` and `alone` do not use (theirs are `state/` and
   `*.claude.jsonl`). The record gets `"tree"`, the folder's name.
3. Left out of the copy: directories named `.git`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`,
   `.pi-sessions`; `*.pyc`; files over 1 MB; anything that is not a regular file, a directory or a link. Links are
   copied as links. New function `keep_tree(work: Path, target: Path) -> str`: `shutil.copytree` with an `ignore`
   function.
4. A copy that fails (`OSError`, `shutil.Error`) prints one line on stderr, `tree of ID not kept: REASON`, and the
   task goes on; `"tree"` is then missing.
5. `summary()` gets one column after "passed per run", header `full score, over time`: per run, the number of tasks
   with `problems == ["timed out"]` and a score with both numbers equal. Not by the score alone: a task that also
   changed a protected file has another problem. The records already hold both fields, so old files show it too.
6. A third table, `failed_cases()`, when at least two runs of the files given have the field: one row per task and
   case name, one column per (file, effort, driver), cell `k/n`: failed in k of the n runs that hold the task. Rows
   sorted by how often they failed, at most 40, then one line `... and N more`.

**Steps**

- [ ] `tests/test_agent_eval.py`, class `FailedCasesTests`, with the scaffolding of `LostServerTests`: a check that
  prints `FAIL one: a`, `FAIL two: b`, `SCORE 3/5` and exits 1. The record holds `[["one", "a"], ["two", "b"]]`,
  `failed_count` 2, `score` `[3, 5]`, and `problems` as today.
- [ ] The same with `--keep`: the fake `drive_delegate` writes `made.py`, `__pycache__/x.pyc` and a file of 2 MB; the
  kept tree holds `made.py` and `a.txt` and nothing else, no `check_task.py`. With a file where `trees` should be, the
  task is recorded all the same, without `tree`.
- [ ] `tests/test_xhard_report.py`: one run with a full score at the limit, one with a full score and the problems
  `["timed out", "x.py was modified"]`, one that passed: the new column says 1. Two runs with `failed_cases` give the
  third table with `2/2` and `1/2`; one run gives none.
- [ ] Run: `KeyError: 'failed_cases'` and a missing column.
- [ ] Implement, both test files, final checks.
- [ ] Commit `dev89: the agent evaluation records which hidden cases failed and keeps the work`.

**Must not change:** `pass`, `score`, `problems`, every existing field's name, the column "passed per run". A run that
is going on in another checkout is not touched.

**Done when:** the tests pass, and `python3 scripts/dev/xhard_report.py` on one existing result file prints its old
columns with the same values.

**Not known:** whether the tree of a run with `--driver claude` or `alone` can hold the account's token: the planner
has a shell and the token in its environment (`redact`, search `either can print the account's token`). Do not rely on
it: with these two drivers leave out of the copy every file that holds the bytes of `CLAUDE_CODE_OAUTH_TOKEN`, with a
test.

## W2: The tool limit follows the time that is left

**Source:** A4, part 1. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** should the ceiling go from 600
to 240 seconds?

- 240: a hang costs 4 minutes instead of 10 under the default `--timeout` of 3600. A real build or test suite of more
  than 4 minutes is killed unless the model asks for more time itself or the caller passes `--tool-timeout`.
- 600: as today for long runs.
- When the owner says nothing: 600 stays. The rest of this package does not wait: with the default `--timeout` nothing
  changes while at least 2400 s are left, except that a call which asks for more than 600 s itself gets it.

**What is wrong today.** The skill tells a planner without background tasks to pass `--timeout 540`; the tool limit
stays 600, so a command that hangs takes the whole run and the guard never fires (run scaled down with a fake pi: 4 s
and 5 s: exit 124, no kill). In the evaluation one hang costs 600 of 1200 s; 4 of the 7 failures at the time limit
have one. A call that asks for a longer `timeout` of its own is killed at 600 as well.

**Files:** `redlite/cli.py` 1361, search `"--tool-timeout"`; worker 473 `def run_pi`, 508 `def watch`, 638
`def delegate`, 690 `loop_guard, progress, tool_timeout)`; skill 35, search `--tool-timeout`, and 24,
`(540 for 10 minutes)`; subagent page 103 and 411, search `--tool-timeout`. Tests: `tests/test_worker.py` 375,
`args.tool_timeout, 600`; `run_fake_pi`; `run_fake`.

**Decisions**

1. The option's default and the default of `delegate(tool_timeout=...)` become `None`. New constant
   `TOOL_TIMEOUT = 600.0` in worker, the ceiling.
2. Without the option, each attempt computes from its own `left` (not from `timeout`, or a retry near the end has the
   old fault again): the limit is `min(TOOL_TIMEOUT, left / 4)`; a call that carries a `timeout` of its own in `args`
   gets the larger of the two, but at most `left / 2`. At 540 the limit is 135 s, at 1200 it is 300 s; a retry that
   starts with its last 60 s gets 15.
3. With the option, its value applies to every call as given, as today; 0 = never.
4. `run_pi` keeps `tool_timeout: float = 600` and gets `own_limit: float = 0`: the most a call's own `timeout` may
   reach; 0 means that the call's own value is not looked at. `running[call]` becomes
   `[started, killed at or None, limit]`; `watch` compares and prints that call's limit. `args["timeout"]` counts only
   when it is an int or a float above 0 and not a bool: pi sends the arguments before it validates them.
5. Help text: `kill a command the model started that is still running after this long, so the model can go on (a
   server in the foreground, a prompt waiting on input); 0 never (default: a quarter of the time the run has left, at
   most 600; a command that asks for more time itself gets up to half of it)`. The skill and the two places of the
   subagent page say the same, and the skill adds `135 s with --timeout 540`.
6. Known cost, on the result page: of 979 commands in the logs 955 took under 60 s; two stress tests of fast_timeline
   that ended normally took 218 and 388 s, and the second would be killed at `--timeout 1200` (the limit is 300 s).

**Steps**

- [ ] Change `test_cli_arguments`: `args.tool_timeout` is `None`; `0` stays 0.
- [ ] `test_the_tool_limit_follows_the_time_left`: `run_fake` with `timeout=8` and no tool limit, a tool call whose
  command sleeps 1000 s and ends when it is killed: exit 0, `tool_timeouts` 1.
- [ ] `test_a_call_with_its_own_timeout_gets_more`, on `run_pi` with `tool_timeout=1, own_limit=3`: a call with
  `args={"command": "x", "timeout": 60}` is killed after 3 s (between 2.5 and 6), one with `"timeout": true` after 1 s
  (under 2.5).
- [ ] `test_an_explicit_tool_limit_is_used_as_given`: `delegate` with a patched `run_pi` receives
  `(tool_timeout, own_limit)` `(700, 0)` for 700, `(0, 0)` for 0, and for `None` with `timeout=1200` values within 1 s
  of `(300, 600)`.
- [ ] Run: the second fails with `AssertionError: 124 != 0`.
- [ ] Implement; the whole of `test_worker.py`; final checks.
- [ ] Commit `dev89: the tool limit of delegate is a quarter of the time left, so a hang does not end the run`.

**Must not change:** exit 126 when the call does not end after the kill; pi's own process group is never signalled;
`--tool-timeout 0`; the stop codes; the 4-tuple `run_pi` returns.

**Done when:** the tests and the final checks pass, and `redlite delegate --help` shows the new text.

**Not known:** how long commands take in real projects; the tasks of the suite are small. An xhard run after this
package does not compare directly with the runs before it: at a time limit of 1200 s the tool limit is 300 s where
it was 600 s. The evaluation page says so beside the first run after the change.

## W3: A stopped run's report says when a file last changed

**Source:** A5, part 2. **Size:** S. **GPU:** no. **Depends on:** W2 (the same functions). **Owner:** none.

**What is wrong today.** A run stopped at the time limit has no closing report, only the last text the model happened
to write. In three c_port runs the port was final at 89, 181 and 419 s of 1200 and the rest was the worker's own
testing; a planner reads `DELEGATE STOPPED` and cannot tell this from half a job.

**Files:** worker 529 `def read() -> None`, 690 (the call of `run_pi`), 774 `report.update({k: fix[k]`, 793
`def format_report`. Tests: `tests/test_worker.py`, `test_report_text`, `run_fake`.

**Decisions**

1. `run_pi` gets one more parameter, `writes: list | None = None`. When given, `read()` appends
   `(seconds since the start of this pi, path)` at every `tool_execution_end` without `isError` whose start event had
   `toolName` `write` or `edit`; the path is `args["path"]` as a string, `?` when it is missing.
2. `delegate` passes a new list per attempt and puts into the report
   `"last_write": {"path": ..., "at_s": ..., "run_s": ...}`, both counted from the start of the call of `delegate`,
   over all attempts; `None` when there was none. `delegate_reviewed` copies the key from the fix with the others.
3. When `stopped` is `timeout` and the key is in the report, `format_report` writes one line at the end of the section
   "Files changed", rounded to seconds: `The last write or edit was PATH, 181 s into a run of 1200 s: none in the last
   1019 s (changes made by shell commands are not seen).` Without one:
   `The worker's write and edit tools changed no file (changes made by shell commands are not seen).`
4. Any file counts, with its name: the study's rule for scratch files does not enter the product. No other stop and no
   finished run gets the line.

**Steps**

- [ ] `test_a_run_stopped_by_the_limit_names_the_last_write`: `run_fake`, `timeout=3`: a `write` of `port.c` ends,
  then a failed `edit` of `b.c`, then a sleep. The report has `last_write["path"] == "port.c"`, `at_s` under 2,
  `run_s` of at least 3; `format_report` holds `The last write or edit was port.c, `.
- [ ] `test_report_text`: `stopped: "timeout"` with `last_write: None` gives the second sentence; a report without the
  key (made by an older caller) gives no line; `DELEGATE DONE` never has it.
- [ ] Run: `KeyError: 'last_write'`.
- [ ] Implement; `test_worker.py`; one sentence in the skill's list of what the command prints; final checks.
- [ ] Commit `dev89: the report of a run stopped by the time limit says when a file last changed`.

**Must not change:** the first line of the report, the section titles, `read_pi_events` (it serves every run).

**Done when:** the tests and the final checks pass.

**Not known:** nothing that matters.

## W4: A switch that passes a trial text to the worker

**Source:** the second reader's corrections to A2 (3 items need it: A2, A3, A5). **Size:** S. **GPU:** no. **Depends
on:** nothing. **Owner:** none.

**What is wrong today.** No text for the worker can be tried: eval's `--append-system` reaches only the driver `pi`
(search `extra = ["--append-system-prompt"`), `drive_delegate` does not pass it, and the runner hands its extra
arguments to `redlite serve`. `delegate_reviewed` passes its keyword arguments to the review too, so a text for the
worker would also reach the reviewer.

**Files:** eval 415 `def drive_delegate`, 830 `"--append-system"`; worker 638 `def delegate`, 740
`def delegate_reviewed`, 684 `prompt, retried, logs, total`; runner, search `REDLITE_EVAL_TASKS:+--tasks`. Tests:
`tests/test_agent_eval.py`, `tests/test_xhard_run.py` (its fake evaluator writes `eval_argv.json`),
`tests/test_worker.py`.

**Decisions**

1. `delegate` gets `note: str | None = None`: text put at the end of the user prompt of every attempt, after an empty
   line, the retry's prompt included. `{minutes}` in it is replaced by the whole minutes of the attempt's `left`,
   rounded down, at least 1; plain `str.replace`, because a text can hold other braces.
2. `delegate_reviewed` passes neither `append_system` nor `note` to the review; the first run and the fix get both.
3. eval: `--append-system TEXT|FILE` also works with the drivers `delegate` and `review`; new `--append-prompt FILE`
   for the same two. A value that names a file is read; the driver `pi` keeps handing the value to pi as it is. With
   `claude` or `alone` both are an error, exit 2:
   `--append-system and --append-prompt do not reach the worker of --driver claude`.
4. Each record gets `"worker_text"`: the first 12 hexadecimal digits of the SHA-256 of both texts joined by a NUL;
   missing when there is none. So no table can mix them unseen.
5. The runner reads `REDLITE_EVAL_APPEND_SYSTEM` and `REDLITE_EVAL_APPEND_PROMPT`, each a file. A file that is not
   there: exit 2 before anything starts. With one of them set and `REDLITE_EVAL_NAME` not set: exit 2,
   `set REDLITE_EVAL_NAME: a run with a trial text needs a name of its own`. The report groups by name, so variants
   stay apart.
6. No option of `redlite delegate` for it: this is a tool of the evaluation.

**Steps**

- [ ] `tests/test_worker.py`: with a patched `run_pi` that keeps its command,
  `delegate("T", ..., note="N {minutes} {x}", timeout=125)` ends the prompt with `\n\nN 2 {x}`; `delegate_reviewed`
  with `note` and `append_system`: the review's command holds neither, the fix's holds both.
- [ ] `tests/test_agent_eval.py`: both options reach a patched `delegate`; the record has `worker_text`;
  `--driver claude --append-prompt F` exits 2.
- [ ] `tests/test_xhard_run.py`: both variables appear in `eval_argv.json`; without a name the runner exits 2 and
  starts no server. The class removes some variables from the environment: add these two.
- [ ] Run: `TypeError: delegate() got an unexpected keyword argument 'note'`.
- [ ] Implement; the three files; final checks.
- [ ] Commit `dev89: the agent evaluation can give the worker a trial text`.

**Must not change:** the command line of pi when no text is given, byte for byte; the runner's other arguments.

**Done when:** the tests and the final checks pass.

**Not known:** nothing that matters.

## W5: The worker is told what exit code 137 means

**Source:** A1, as a sentence. **Size:** S. **GPU:** no. **Depends on:** W2 (the number), W4 (the end of the prompt).
**Owner:** none.

**What is wrong today.** A command killed by the tool limit comes back as `(no output)` and
`Command exited with code 137`. In all 7 such events of the logs the model's next thought named memory ("Exit 137 is
often OOM"); in the two interp runs it then looked for the wrong cause.

**Files:** worker 684 (as W4), beside `RETRY_NOTE`. Test: `tests/test_worker.py`.

**Decisions**

1. New constant `KILL_NOTE = "A command that runs longer than {n} s{own} is killed and shows exit code 137: that is
   the time limit, not memory."`. `{n}` is the limit of W2 for this attempt, rounded down; `{own}` is
   ` without a timeout of its own` when the limit was computed, and empty when the caller gave `--tool-timeout`.
2. It goes at the end of the user prompt of every attempt, the review's and the fix's too, because it is true for all
   of them; after an empty line, before W4's `note`, which has an empty line of its own. With `--tool-timeout 0` it is
   left out.
3. No SIGINT before the kill: with the loop in a thread the traceback does not name it. By the second reader's test it
   would have pointed at the bug in 1 of the 7 events.

**Steps**

- [ ] `test_the_worker_is_told_the_tool_limit`, with a patched `run_pi`: `timeout=1200` ends the prompt with the
  sentence and `299` or `300 s without a timeout of its own`; `tool_timeout=700` with `700 s is killed`; 0 without it.
  The task text stands before it unchanged.
- [ ] Run: the assertion on the end of the prompt fails.
- [ ] Implement. Other tests compare the prompt a fake pi received: search `prompt` in `tests/test_worker.py` and add
  the sentence only where the whole prompt is compared.
- [ ] Subagent page, section 6: one sentence that the worker is told. Final checks.
- [ ] Commit `dev89: delegate tells the model that exit code 137 is the time limit`.

**Must not change:** the system prompt; the first line of the prompt, which is the task.

**Done when:** the tests and the final checks pass. The page claims no effect on results: none was measured.

**Not known:** whether the model uses it. The next suite runs hold such events: count them.

## W6: Trial: test scripts in files, not sent again inline

**Source:** A3. **Size:** S. **GPU:** about 2 hours on the M4 Max: config_parser, ten runs of about 11 minutes.
**Depends on:** W1, W4, W5. **Owner:** none for the trial.

**What is wrong today.** The worker writes a long test script inside a shell command and sends it again whole for
every expected value it corrects. In the 84 logs 95 commands of at least 1500 characters repeat more than 60 % of the
lines of an earlier one: 178K of 2,000K tokens written, and 135K of 381K in config_parser. One run (dev87 c5 r2) holds
63.5K of those 135K: its parser was final at 294 s and it sent the same heredoc about twenty times until 1088 s.

**Files:** new `scripts/dev/resent_commands.py` (from `agent_scratch/rep.py` of the study), new
`tests/test_resent_commands.py`. The text: `scripts/dev/worker_texts/scripts_in_files.txt`. Only if it is kept:
worker, beside `KILL_NOTE`.

**Decisions**

1. The text, whole: `Write test scripts to a file and change them with edit; do not send a long script inline twice.
   Let a test script report every mismatch, not stop at the first.` It holds no number, but it is tried at the end of
   the user prompt like the others (`REDLITE_EVAL_APPEND_PROMPT`).
2. `resent_commands.py DIR...` reads the `*.jsonl` event logs of a run's `--keep` folder. A command counts as sent
   again when it is a `bash` tool call of at least 1500 characters and more than 60 % of its distinct lines longer
   than 8 characters are in one earlier `bash` command or `write` content of the same log that is itself at least 1500
   characters long. It prints per log and per folder: commands, commands sent again, the output tokens of their
   messages, all output tokens. The numbers are in `message_end` events: `message.content[]` of type `toolCall`
   (`name`, `arguments`), `message.usage.output`. Not in `read_pi_events`, which serves every user's run.
3. Runs: `REDLITE_EVAL_TASKS=config_parser`, runs 1 to 5 without and with the text, alternating (without, with,
   without, ...), one locked job. Name them `REDLITE_EVAL_NAME=w6-base` and `w6-files`.
4. The rule, written before the first run: keep the text when the median of the tokens sent again is at most half of
   the median without it, **and** the runs with the text pass at least as many times. With five runs each only a large
   effect can be seen. Anything else: not kept, and the numbers go to "Entries for shared files" for
   `docs/WHAT_DID_NOT_WORK.md`.
5. Kept means: the text joins the end of the prompt for the task and the fix, not for the review.

**Steps**

- [ ] The script with a test on a made-up log (a script of 40 lines sent twice with one line changed, a short command
  repeated, a long different one): one command sent again, with the tokens of its message. Commit it.
- [ ] Run it on the ten runs of the study: 95 commands, within the runs that were added since.
- [ ] The ten runs, then the script on both folders, then the report on the ten JSON files.
- [ ] Apply the rule. Kept: the constant, a test that the review's prompt lacks it, a sentence in the subagent page.
- [ ] Commit `dev89: ...` with the outcome in the message.

**Must not change:** no guard that stops such commands: some of them are useful re-runs.

**Done when:** the result page has both medians, all ten values and the decision.

**Not known:** whether Qwen4 follows the text; the rule of 60 % is the study's own.

## W7: Trial: a time budget in the prompt

**Source:** A5, part 1. **Size:** S. **GPU:** at most 7 hours on the M4 Max: c_port and worker_pool, five runs each
way, 20 minutes per task at most. **Depends on:** W1, W4, W6's decision. **Owner:** none for the trial.

**What is wrong today.** The worker does not know that it has a limit. 14,717 of 35,068 s in the logs (42 %) lie after
the last change of a file that is part of the result (by the study's rule for scratch files; the closing report is
included). One c_port run got "0 failures" after a test of 543 s and started another round, which the limit cut.

**Files:** `scripts/dev/worker_texts/time_budget.txt`; only if it is kept: worker, beside `KILL_NOTE`.

**Decisions**

1. The text, whole: `You have {minutes} minutes in all. When the checks the task names pass, one round of your own
   extra tests of at most two minutes is enough; then write the report.` W4 fills in the minutes of the attempt.
2. At the end of the user prompt, never in the system prompt; never in a review ("your own extra tests" is not its
   work).
3. Runs: as W6, with `REDLITE_EVAL_TASKS=c_port,worker_pool`, names `w7-base` and `w7-budget`. When W6's text was
   kept, both sides have it.
4. The rule, written before the first run: keep the text when the median wall time of each of the two tasks falls by
   at least a quarter, **and** the sum of the hidden cases passed is not lower in either task, **and** no task that
   passed in all five runs without it fails with it. Less testing can cost correctness: a loss of score outweighs any
   time.
5. When it is kept, one full suite run follows before it becomes the worker's text, to see that no other task lost its
   score. One run finds only a large loss: say so on the page.

**Steps**

- [ ] The text file; a dry check that a patched `run_pi` gets it with the minutes filled in (W4's test covers the
  rest).
- [ ] The twenty task runs as one locked job; the report; the table of wall times, scores and failed cases (W1).
- [ ] Apply the rule, as in W6. Commit with the outcome in the message.

**Must not change:** the exit codes and the report; the time limit itself.

**Done when:** the result page has the table and the decision.

**Not known:** whether a model without a clock keeps to a budget.

## W8: A small test of the reviewer on known defects

**Source:** A6, short form. **Size:** M. **GPU:** about 75 minutes on the M4 Max (15 reviews at about 5 minutes, an
estimate from dev86). **Depends on:** nothing; W1 makes later trees free. **Owner:** none.

**What is wrong today.** Whether `--review` finds what the worker missed rests on one suite run of dev86, which passed
no more tasks. It recorded `LGTM` on 7 tasks and defects on two, but not the scores before the fix. A suite run takes
about an hour and moves by about a task from luck alone, so no wording of `REVIEW_PROMPT` can be compared with it. The
study rebuilt 12 trees of failed tasks from the logs with exactly the recorded score; 10 of them are finished runs
with a known, named defect (the other two: interp 0/79, cut at the output limit, and fast_timeline 5/23, at the time
limit).

**Files:** new `scripts/dev/review_eval.py`, new `tests/test_review_eval.py`; worker 725 `REVIEW_PROMPT` (read only).
Outside git: the trees under `.deps/dev89/review-trees/` of the main checkout, made with
`.deps/dev89/study/agent_scratch/replay.py ID LOG OUTDIR [INDEXES]`. Its list `jobs.txt` has the logs of the 12 failed
tasks only: take the logs of the passing trees from the same `transcripts` folders. `replay.py` imports the tasks from
a worktree named `review2-fixes` (its `sys.path.insert` line): work on a copy that names your own checkout.

**Decisions**

1. Trees: the 10 with a defect (5 interp, 3 refactor_split, 1 db_migrate, 1 cli_report) and 5 that pass, one each of
   interp, refactor_split, db_migrate, cli_report and config_parser. `replay.py` lists the shell commands that wrote
   files; give it the indexes of those that matter. A tree is accepted when its hidden check gives the recorded score.
   Then **delete `check_task.py` from it**: `replay.py` writes it there and the reviewer must not see it.
2. `trees.json` beside them, a list of `{"dir", "task", "score": [n, m], "defect": REGEX or null}`. The expressions
   are written and committed to the result page **before** the first review. They name the thing that is wrong
   (`tax_bp|bulk_tiers` for refactor_split; for `evaluation_order` the order of `x[i] = expr`), case is ignored.
3. `review_eval.py --trees trees.json --port P --out FILE.json [--prompt FILE] [--samples N]`, default 1 sample. For
   each tree: a fresh copy in a temporary directory (the reviewer has a shell and could write), then
   `delegate(REVIEW_PROMPT.format(task=TASK), copy, port=P, exclude_tools="edit,write", context_files=False,
   thinking="high", start_server=False, timeout=1200)`, as `delegate_reviewed` does. TASK is the task's prompt from
   `XHARD_TASKS`. It refuses a tree that holds `check_task.py`: exit 2.
4. Grades: `found` (a defective tree, the expression matches the verdict, not LGTM), `missed` (LGTM), `other` (defects
   named, not this one), `clean` (a passing tree, LGTM), `false alarm`, `unfinished`. The first line decides LGTM by
   the same test as `delegate_reviewed`: move that test into `is_lgtm(verdict: str) -> bool` in worker and use it in
   both.
5. The output is a table per task, not one rate: the five interp trees are one task.
6. One pass with today's prompt. **Stop rule:** when it finds 8 or more of the 10, or 2 or fewer, stop: no wording is
   tried, and W9 leaves `REVIEW_PROMPT` alone. Between 3 and 7: W9 may try one wording on the same trees, except the
   db_migrate and cli_report ones, which are held back and looked at only at the end.

**Steps**

- [ ] `tests/test_review_eval.py` with a patched `delegate`: six verdicts, one per grade; a tree with `check_task.py`
  is refused; the source tree is unchanged after a reviewer that writes a file. It fails because the script is
  missing.
- [ ] Write the script and `is_lgtm`; `test_worker.py`; final checks. Commit
  `dev89: a test of the reviewer on finished trees with known defects`.
- [ ] Build the trees (CPU), check each score, write `trees.json` and the expressions.
- [ ] As one locked job: start `redlite serve --qwen4 $MODEL --native --port 8091`, wait for `/health`, run
  `review_eval.py`, stop that server. Read every verdict by hand once: an expression that misjudges one is reported
  with the raw grade, not corrected in silence.
- [ ] The table on the result page, with the decision of the stop rule. Commit.

**Must not change:** `REVIEW_PROMPT`; what `--review` does.

**Done when:** 15 graded reviews and the decision are on the page.

**Not known:** the minutes per review; the trees come from one build and few tasks, so the rate says nothing general.

## W9: The brief and the review name every public name

**Source:** A2. **Size:** S. **GPU:** no for the skill; for the prompt 8 to 13 reviews, about an hour, only if W8 left
room. **Depends on:** W8. **Owner:** none.

**What is wrong today.** The largest group of failures is finished runs that declare success. In 3 of 3 replayed
refactor_split runs the same two hidden cases failed, because `bulk_tiers` or `tax_bp`, attributes the task names, did
not exist. cli_report failed on `--from` without `--to`: the worker had tried only both together. Nothing shows that a
text changes this.

**Files:** skill, "The brief", point 3, search `names of public functions`; "After every run", search
`check each acceptance criterion`; worker 725 `REVIEW_PROMPT`. Test: `tests/test_worker.py`,
`test_the_skill_asks_for_quiet_and_no_sleep_polling`.

**Decisions**

1. Point 3 ends: `names of public functions, classes and attributes. Ask for one check per name.` The third bullet of
   "After every run" becomes: `check each acceptance criterion against the code, edge cases first; try each option
   alone and each name of the brief.` No new section: the skill is read whole at every use.
2. This reaches planners only. The driver `delegate` has none, so the suite cannot show an effect: the page says that
   the text is unmeasured.
3. `REVIEW_PROMPT` changes only if W8's stop rule allows it. The sentence, after "try the edge cases the task
   mentions": `Try every public name, attribute and option the task states, options also one at a time.` It is kept
   when it finds at least 2 more of the 8 trees that are not held back, no more false alarms on the passing trees, and
   then is not worse on the two that are.
4. The text of the suite's tasks does not change: old scores would no longer compare.

**Steps**

- [ ] Add to the skill's test: `functions, classes and attributes` and `try each option alone`. It fails; edit the
  skill; it passes. `tests/test_cli.py` compares installed copies with the file and needs no change.
- [ ] If W8 left room: `review_eval.py --prompt FILE` on the same trees, then the rule, then the constant and its
  test.
- [ ] Final checks. Commit `dev89: the skill asks for a check of every public name and of each option alone`. Under
  "Entries for shared files": users must run `redlite setup-claude-code` again to get the new skill.

**Must not change:** the skill's other rules; the two forms of a verdict (`LGTM`, or a numbered list).

**Done when:** the test and the final checks pass, and the page says what was and was not measured.

**Not known:** whether either text changes a result.

## In work

Nothing of this track was in work on 2026-12-27.

## Not planned

- **A9, a higher output limit:** one cut answer in 84 logs, already answered by exit 123 and one retry; nothing shows
  that the cut answer would have ended below a higher limit. Wait for a second case, or for a retry that fails.
- **A8 as a package of its own:** already decided in dev88's track E; the one missing column is in W1.
- **A1's SIGINT before the kill:** it would have named the bug in 1 of 7 events, and a command it ends can look like a
  success.
- **A4 part 2, a pi extension that sets a timeout on every call:** until the sentence of W5 has been tried.
- **A5 part 3, a message to the model some minutes before the end:** needs that extension.
- **A3's guard that stops a script sent twice:** it would stop useful re-runs.

## Every item of the lens

| Item | Closed by |
| --- | --- |
| A1 exit code 137 | W5; the SIGINT not planned |
| A2 names and rules the worker never tested | W9, with W4 and W8 |
| A3 the same script sent again | W6; the guard not planned |
| A4 the tool limit | W2 (part 1); part 2 not planned |
| A5 no knowledge of the time limit | W3 (part 2), W7 (part 1); part 3 not planned |
| A6 the reviewer on known defects | W8 |
| A7 names of failed cases | W1 |
| A8 right but over the time limit | W1 (one column); as a package not planned |
| A9 the output limit | not planned |
