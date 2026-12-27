# dev89 plan, track M: measuring speed before changing it, and the MTP verify pass

> **For the implementer:** read sections 4 and 5 of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) first, then this
> page up to "WP list", then only your work package. One work package at a time, in this order, on one branch,
> `dev89/measure` (M4 to M6 work on `dev88/verify-conc`, as M4 says).

These are experiments. **Each has a rule that ends it, written before its run.** A result under the rule is a result:
write it down and stop. Do not run a second series to get a better one.

## Where this comes from

Lens `speed` of the read-only study of 2026-12-27, 11 items (SPD-1 to SPD-11), each checked by a second reader. No GPU
job was run for it: gains called "expected" are estimates. Every number is from the Apple M4 Max 48 GiB (macOS 27.3.1)
with ISTA-DASLab IQ3_S. Line numbers are those of 2026-12-27; a string to search for stands beside each.

What is known, so that nobody measures it again:

- The verify pass runs the pending token and one or two drafts through the trunk together ("two rows", "three rows").
  Its rows are bit-identical to single steps, and that is a rule of the project.
- A three-row pass costs about 28 ms on easy benchmark texts and about 30 ms in agent work; llama.cpp's costs about
  24.6 ms on D0's benchmark. One millisecond less on the three-row pass is about 2.0 % of decode time in agent work
  (computed from the E5 run's log), so a gap of about 3 ms in the trunk (an inference) is about 6 %.
- Already tried and lost: see `docs/WHAT_DID_NOT_WORK.md`, `docs/REDLITE_DEV87_VERIFY.md` and
  `docs/REDLITE_DEV88_PLAN_D_SPEED.md` before you try a kernel idea.

Short names: **Q4M** = `native/redmetal_qwen4.m`, **Q4S** = `native/redlite_native_qwen4_server_cli.c`, **BENCH** =
`scripts/dev/qwen4_mtp_depth_bench.py`, **MTEST** = `native/redlite_native_qwen4_metal_test.c`.

## Track constraints

- `$GPU`, `$MODEL`, `$PLE` and the plain decode check are those of section 4. Before and after every timed run:
  `scripts/dev/gpu_clamp.sh` must exit 0. A run with a check that does not is thrown away whole.
- Logs go to `$REDLITE_MAIN/.deps/dev89/<WP>/` (outside git). Results go into one page,
  `docs/REDLITE_DEV89_MEASURE.md`, one section per package, with a "Scope boundary" section and, at its end, "Entries
  for shared files" (CHANGELOG, CLAUDE.md, `docs/WHAT_DID_NOT_WORK.md`): the integrator moves them.
- A sequence of runs is one job: `$GPU bash sequence.sh`, not one lock per run.

## WP list

1. **M1** A bench that can decide a 2 % change (SPD-6).
2. **M2** What a pass costs by what was kept, by sampling and by new text (SPD-7, SPD-2).
3. **M3** Profile 2 counts and times the products of a verify pass (SPD-1).
4. **M4** The experts side by side, decided again with M1's bench (the end of dev88's track D).
5. **M5** Attention rows and split products side by side too (SPD-4).
6. **M6** Why the all-barriers control has two levels (SPD-5).
7. **M7** One dispatch for all experts against several side by side (SPD-3).
8. **M8** The draft head on Italian text, simulated (SPD-8).

If only one speed package can be done, do M1 and M2 and decide after them. In work since before this plan: none.

## M1: A bench that can decide a 2 % change

**Source**: SPD-6. **Size**: S to M. **GPU**: one series of two equal variants, 13 servers, about 20 minutes (dev88's
series of 7 servers took 8 to 9). **Depends on**: nothing. **Owner**: none.

**What is wrong today** (read, not run)
- D2 of dev88 measured the same switch, off against on, in two series: +2.58 % and +1.58 %, on both sides of its bar
  of +2.0 %.
- BENCH gives an agent turn of 28 tokens one eighth of the weight of the geometric mean. Without it: +2.62 and +2.01
  %.
- BENCH prints medians of three rounds and no spread. No series of two equal variants exists for it.
- BENCH in this tree compares only depth 1 with depth 2. The option that compares one switch, `--ab`, and its test are
  commit `20338ec` on branch `dev88/verify-conc`, which is not merged.

**Files**
- `scripts/dev/qwen4_mtp_depth_bench.py`: `def run_server`, `def main`.
- `tests/test_qwen4_depth_bench.py`: comes with commit `20338ec`; the new tests go there.
- `docs/REDLITE_DEV89_MEASURE.md`: created, first section.

**Decisions**
- Start with `git cherry-pick 20338ec` (it touches only BENCH and its test).
- Two claims of the study's first reader are wrong: do not add a warm-up per text (a whole discarded server run,
  `warmup.log`, exists), and do not treat rounds as first and second readings (every round starts a new server).
- With `--ab`, `run_server` sets `RL_QWEN4_MTP_TRACE` to the log's path with the suffix `.trace` (for example
  `r0_v1.trace`), for both variants alike; the file is removed first if it exists. No trace for the warm-up.
- Trace format (Q4S, `if (c->trace) fprintf`): one line per pass or single step, `p1 p2 rows kept ms`. A single step
  has rows 1, kept 1. `kept` counts the pending token, so rows 3 kept 3 means both drafts were kept. There is no mark
  between requests. The number of lines of a request is `passes + single steps` of its log line `MTP depth 2: N passes
  (M of three tokens), ... K single steps (G gated)`. A request without such a line has none.
- Pure functions in BENCH, all tested without a model:
  - `trace_lines(mtp: str) -> int`: N + K from the text `rows[i]["mtp"]` (both the depth 1 and depth 2 wording; `""`
    is 0).
  - `split_trace(text: str, counts: list[int]) -> list[list[tuple[int, int, float]]]`: (rows, kept, ms) per request.
    `ValueError("trace has X lines, the log says Y")` when the totals differ.
  - `pass_table(passes) -> dict`: for each (rows, kept) the number, the median and the mean of ms.
  - `round_gains(first, second, counted: list[bool]) -> list[float]`: per round, the geometric mean over the counted
    requests of second tok/s over first tok/s, as a gain in percent.
  - `interval(values: list[float]) -> tuple[float, float, float]`: mean, low, high of the 95 % t interval. A dict
    holds t for 2 to 10 values (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262); another count is a
    `ValueError`.
- A request is counted when its first answer has at least 160 generated tokens. Today that leaves out the agent turn
  only (28); the JSON answer has 167. The others are printed with the mark `(not counted)`.
- The report adds, after today's table: one table of (rows, kept) with number, median ms of each variant and the
  median of the paired differences; then the line `gain per round: +a.aa +b.bb ... %; mean +m.mm %, 95 % interval
  [+l.ll, +h.hh] (counted requests: n of m)`. Differences are paired pass by pass. When the (rows, kept) sequences of
  a request differ between two runs, print `PASSES DIFFER round R request NAME`, leave that request out of the pairs,
  and exit 1 as for a text mismatch.
- `result.json` gets `round_gains`, `interval`, `counted` and `passes` (the table). Existing keys stay.
- Two equal values are allowed: `--ab RL_QWEN4_NOTHING=0,0` (no code reads that name). Equal labels get ` (1)` and `
  (2)`.
- `--rounds` stays 3 by default; a decision is always run with `--rounds 6`.
- **The rule for every later decision of this track** (write it into the result page before the run). A change is kept
  when all of these hold in one series of six rounds:
  1. the mean gain is above +2.0 %;
  2. the low end of its interval is above 0;
  3. no answer differs;
  4. no counted request has a median more than 2 % slower.

  There is no second series. A series is repeated only when a clamp check failed, and then the first one is not read.
- For comparison only: the six rounds of D2's two series give a mean of +2.15 % [+1.35, +2.94] over all eight requests
  and +2.32 % [+1.75, +2.89] over the seven counted ones (computed from its record). They are not reused as a verdict:
  they were seen before the rule was written.

**Steps**
- [ ] `git cherry-pick 20338ec`; `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_qwen4_depth_bench.py'
      -v` says `Ran 3 tests` and `OK`.
- [ ] Add `test_a_trace_is_split_by_the_logs_counts`: a text of four lines (`0.9 0.9 3 3 28.1`, `0.4 0 1 1 14.0`, `0.8
      0.2 2 1 21.5`, `0.9 0.9 3 2 29.0`) with counts `[2, 0, 2]` gives
      `[[(3,3,28.1),(1,1,14.0)],[],[(2,1,21.5),(3,2,29.0)]]`; with `[2, 1]` it raises ValueError.
- [ ] Add `test_trace_lines_reads_both_depths`: `"3 passes (2 of three tokens), first draft kept in 3 (100.0 %),
      second in 2, 4 single steps (1 gated)"` is 7; `"5 two-token passes, draft kept in 4 (80.0 %), 2 single steps (0
      gated)"` is 7; `""` is 0.
- [ ] Add `test_the_interval_of_six_rounds`: `interval([3.33, 2.41, 1.93, 2.42, 1.69, 1.11])` rounds to `(2.15, 1.35,
      2.94)` at two decimals; `interval([1.0, 3.0])` rounds to `(2.0, -10.71, 14.71)`; one value and eleven values
      raise ValueError.
- [ ] Add `test_a_short_answer_is_not_counted`: one round, tok/s 100, 50, 10 against 102, 51, 20, counted `[True,
      True, False]`: the only gain is 2.0 (`assertAlmostEqual`).
- [ ] Run: they fail with `AttributeError: module ... has no attribute 'split_trace'` (and the like). Write the
      functions, run again: `OK`.
- [ ] Wire them into `run_server` and `main`. `ruff check` as in section 4. Commit `dev89: the MTP bench pairs passes
      and gives an interval`.
- [ ] Write the rule into the result page and commit, before the run.
- [ ] `$GPU bash sequence.sh`, with in it: the clamp check, `python3 scripts/dev/qwen4_mtp_depth_bench.py "$MODEL"
      --ple "$PLE" --ab RL_QWEN4_NOTHING=0,0 --rounds 6 --out "$REDLITE_MAIN/.deps/dev89/M1/aa"`, the clamp check.
- [ ] Record the interval and the table in the page and in `benchmarks/m4max-dev89-mtp-bench-aa.json`.

**Must not change**: the eight requests, the launcher's settings, the output without `--ab`, the check for equal
answers.

**Done when**: the tests are green and the equal series is recorded. **The bench can decide** when the interval of the
equal series contains 0 and its half-width is at most 1.0 %.

**Not known**: the spread of an equal series. If the half-width is above 1.0 % or 0 is outside, the bench cannot
decide 2 %: say so in the page, do not start M4, and report which request spreads most. That ends M4 to M6 as well.

## M2: What a pass costs by what was kept, by sampling and by new text

**Source**: SPD-7 and SPD-2. **Size**: S (a record, no code). **GPU**: about 1 hour. **Depends on**: M1 (its traces).
**Owner**: none.

**What is wrong today** (computed from logs, not run)
- Without the gate, native passes cost 28.0 ms on the JSON request and 31.6 on Italian; llama.cpp's stay at 24.3 to
  24.7 on all but the agent turn. The cost follows rejection: 28.0 to 28.3 ms where 97 to 98 % of first drafts are
  kept, 30.1 at 65 %, 31.6 at 51 %.
- In dev87's traces with one draft a thrown pass has a median of 25.09 ms (404 passes) against 23.88 kept (1688),
  although it does one step of the MTP block less. That pools requests on a drifting GPU: a lead, not a result.
- In agent work (E5) three-row passes cost 29.9, 30.2 and 30.3 ms at contexts of 2k to 20k, 20k to 50k and 50k to
  140k: the context is not the cause. Only the three-row figure of that fit is firm.
- E5 samples; every profile so far is greedy.

**Files**: `docs/REDLITE_DEV89_MEASURE.md` (a section), `benchmarks/m4max-dev89-pass-cost.json`. Scripts stay in
`$REDLITE_MAIN/.deps/dev89/M2/`.

**Decisions**
- Question 1, rejection. No new run: use M1's equal series. For each counted request, the median ms of three-row
  passes with kept 3 and with kept below 3, and the same for two-row passes (kept 2, kept 1). Compare inside a
  request, never pooled. A class with fewer than 20 passes over the six rounds is "too few".
- **Rule 1:** rejection matters when the thrown three-row pass is at least 1.0 ms dearer than the kept one in more
  than half of the requests with enough of both. Then report it as the next target, with question 3 as its first
  suspect. Else write "rejection does not explain the difference" and close it.
- Question 2, sampling. One server at the launcher's setting (`--mtp --mtp-depth 2 --mtp-pmin1 0.7`, cache 18432 MiB,
  context 32768) with a trace. The BENCH requests `code` and `logic puzzle, thinking`, each at `temperature` 0 and at
  `temperature` 0.7, `top_p` 0.8, `top_k` 20, in the order 0, 0.7, 0.7, 0, three times. The texts differ, so compare
  only three-row passes with kept 3.
- **Rule 2:** under 0.3 ms between the medians, sampling is not the cause and the question closes. From 0.3 ms on,
  report the figure; the sampler reads three rows of 248,320 logits on the CPU.
- Question 3, new text. `redlite-qwen4 generate "$MODEL" --ple "$PLE" --chat --metal --mtp --mtp-depth 2 --mtp-pmin 0
  --cache-mib 18432 --batch 512 --max-tokens 300` with `RL_QWEN4_PROFILE=1`, two texts that were never used here, each
  run twice. Read the line `n-gram table rows`, and `python3 scripts/dev/page_cache_resident.py "$PLE"` before and
  after.
- **Rule 3:** only when that line is at least 0.3 ms higher on the first run than on the second is reading the rows
  ahead (`madvise` with `MADV_WILLNEED` once a draft is known) worth a package; propose it then, do not write it. A
  server that has just started has read the whole table, and dev87 measured no gain in an agent suite, so expect "no".
- Compare with llama.cpp only on three-row passes: it always drafts two, native is gated.

**Steps**
- [ ] Copy the three rules into the page and commit (`dev89: the rules of the pass-cost record`).
- [ ] Question 1 from M1's `.trace` files with `split_trace` and `pass_table`.
- [ ] Questions 2 and 3 as one sequence through `$GPU`, clamp check first and last.
- [ ] Fill the page and the record; commit `dev89: what a verify pass costs by what was kept`.

**Must not change**: no source file.

**Done when**: each question has its figure, its rule and one of "closed" or "next target" in the page.

**Not known**: the cause of the 2 ms between easy benchmark texts and agent work. If all three close, write "not
found"; do not add a fourth run.

## M3: Profile 2 counts and times the products of a verify pass

**Source**: SPD-1. **Size**: S to M. **GPU**: the model-free Metal test, then about 10 minutes on the model. **Depends
on**: nothing. **Owner**: none.

**What is wrong today** (read, not run)
- `RL_QWEN4_PROFILE=2` prints 0.000 ms of products for verify passes. `q4m_rows` (Q4M, about 2227) puts each product
  between two `q4m_gemv_mark` calls; `q4m_rowsv` (about 2283) and the verify branch of `q4m_ffn_pre` (`the MTP verify
  (only with the fused decode above)`) never call it.
- One type shows: Q5_K, 1.904 ms for 39 calls in a D1 log, because the third row of Q5_K falls back to `q4m_rows`.
- The printed cost of an almost empty command buffer differs between logs: 0.0351 ms in one of dev87, 0.0069 ms in one
  of dev88. At 0.035 ms, 39 calls carry 1.4 ms of it.

**Files**
- `native/redmetal_qwen4.m`: `static void q4m_gemv_mark`, `static void q4m_rowsv`, the verify branch, `static void
  q4m_deltanet`, `q4m_attention`, `static void q4m_profile_report`, `rl_qwen4_metal_get_stats`.
- `native/redlite_native_qwen4.h`: `rl_qwen4_metal_stats` (new fields after `state_copied`).
- `native/redlite_native_qwen4_metal_test.c`: a new `profile_check`, called from `suite()` beside the `verify_check`
  calls.

**Decisions**
- **The trap:** `q4m_gemv_mark(g, w, 1, ...)` ends the current encoder and opens another. `q4m_rowsv` and the verify
  branch keep `enc = g->enc` from their first line. After every "before" mark read `enc = g->enc` again, or the
  dispatch goes into an ended encoder.
- In `q4m_rowsv` mark the wide branch and the last branch, before the first `setComputePipelineState` and after the
  dispatch. No mark around the nested calls of `case 13` with three rows, nor around the `if (!p)` fallback: those
  mark themselves.
- In the verify branch mark the router dispatch under the router's weight and the gate and up dispatch under
  `sh_gate`, once each, as the one-token branch above it does. The router dispatch also computes the scalar gate: say
  so in a comment.
- Bytes are counted once per dispatch whatever the number of rows: the weights are read once. The report's line gets
  the number of rows of the passes: `matrix products per weight type (N rows per pass on average):`.
- Consecutive products of one type go into one command buffer, so that the empty-buffer cost is paid once: a field
  `hold` of the profile state; while it is set, an "after" mark does not split and a "before" mark of the same type
  does not either, but both count the call. Set it around the two products at the start of `q4m_deltanet` and around
  q, k and v in `q4m_attention`, and clear it with a split back to the stage's kernels. A before mark of another type
  splits as today.
- The report gets one more column, `net`: ms minus the number of product buffers of that type times the printed floor,
  not below 0. Count those buffers in a new array beside `type_n`.
- New stats fields: `uint64_t prof_type_calls[32]` and `uint64_t prof_passes`, filled by `rl_qwen4_metal_get_stats`
  from the profile (0 without it). The test reads these; it does not parse stderr.
- Profile 4 shares `g->split` and the report (`pre` in `q4m_profile_report`): the hold, the `net` column and the new
  heading are for profile 2 only.
- Without the profile nothing changes: `q4m_gemv_mark` returns on `!g->split` first.

**Steps**
- [ ] `profile_check(path, fx)`: with `RL_QWEN4_PROFILE=2` set by `setenv` and put back to its value from outside at
      the end (the hand run below needs it), open the `with_verify` fixture three times: 8 single steps; 8 two-row
      passes; 8 three-row passes, all inside the indexer's top-k (32 positions; three rows eight times are 24), logits
      asked for everywhere. Per pass and type compare the calls:
      - Q5_K (13): two rows equal the single step, three rows are twice it;
      - every other type that the single step uses (0, 8, 12, 14, 23 in the fixture): equal in all three. BF16 and F16
        matrices are float32 copies in this backend (`q4m_wrap`) and count as type 0. Messages: `CHECK(..., "profile:
        type %u: %llu calls a pass with %u rows, a step has %llu", ...)`.
- [ ] Add the two stats fields and fill them, so that the test compiles.
- [ ] Run it: `$GPU bash scripts/build_qwen4_metal.sh` with `REDLITE_QWEN4_METAL_RUNS=default`. It fails with
      `profile: type 0: 0 calls` (or another type first) for two rows. That is the failing line.
- [ ] Add the marks, then the hold, then the report. The same command passes.
- [ ] `verify_check` run once by hand with `RL_QWEN4_PROFILE=2` still finds every row bit-identical.
- [ ] Commit `dev89: profile 2 times the matrix products of a verify pass`.
- [ ] One sequence through `$GPU`: `bash scripts/build_qwen4.sh`, `metal-parity "$MODEL" --ple "$PLE" --tokens
      9707,11,1879,0,358,1079,264,4108 --verify --mtp-depth 2 --cache-mib 18432`, then `scripts/dev/local_ci.sh`.
- [ ] On the model, profile 2 for one, two and three rows (`generate` as in M2, question 3: without `--mtp`, with
      `--mtp`, with `--mtp --mtp-depth 2 --mtp-pmin 0`), 300 tokens each. The table by type goes into the result page.
- [ ] Under "Entries for shared files": the line on SPD-9 for `docs/WHAT_DID_NOT_WORK.md` (see "Not planned").

**Must not change**: any kernel, any default path, the output of profiles 1, 3 and 4, existing stats fields and their
order.

**Done when**: `LOCAL CI: PASS`, and the page has ms, net ms and GB/s per type for one, two and three rows.

**Not known**: whether the net figures mean anything for the many small Q8_0 products. **Rule:** when the floor is
more than half of a type's time, print the figure and write "not measurable this way" beside it. Do not build
timestamp counters for it. If a type's count differs from the list above in the fixture, find the dispatch that
explains it before you change the expectation.

## M4: The experts side by side, decided again with M1's bench

**Source**: the end of dev88's track D (after the study). **Size**: S. **GPU**: about 1 hour 30 minutes with the
checks. **Depends on**: M1 with "the bench can decide". **Owner** (question M-1): only if it is kept: may
`RL_QWEN4_VERIFY_CONC` be on by default? Options: on by default; off, as an opt-in. Without an answer it is merged off
by default.

**What is wrong today**
- Branch `dev88/verify-conc` (tip `470a710`, not merged) runs verify passes on a concurrent encoder with the experts
  of the rows side by side. Same bits; a three-row pass 1.1 to 1.4 ms shorter; requests +2.58 % and +1.58 % faster in
  two series. By the rule written before those runs it was not kept.
- Read `git show 470a710:docs/REDLITE_DEV88_VERIFY.md` whole before you start.

**Files**: those of the branch (`native/redmetal_qwen4.m`, `native/redmetal_topk.m` and `.h`, tests and pages), no new
code.

**Decisions**
- Work in a worktree of `dev88/verify-conc`. Merge `main` into it (after M1 is on `main`). On 2026-12-27 a trial merge
  with the plan's branch had no conflict. M1 changed BENCH and its test again: where they conflict, take `main`'s
  version of both files whole.
- The rule is M1's, unchanged, with `--ab RL_QWEN4_VERIFY_CONC` (0 against 1). The earlier six rounds do not count.
- **What ends it:** one series of six rounds. Kept: the branch goes to the integrator for a merge with the switch at
  the owner's answer. Not kept: only the bench, the page and the record are merged, `docs/WHAT_DID_NOT_WORK.md` gets
  its entry, the branch stays as it is, and M5 starts only on the integrator's word.

**Steps**
- [ ] Merge; `$GPU scripts/dev/local_ci.sh` prints `LOCAL CI: PASS`.
- [ ] Through `$GPU`: `RL_QWEN4_VERIFY_CONC=1 .deps/redmetal/redlite-qwen4 metal-parity ... --verify --mtp-depth 2`
      (as in M3), bit for bit, and `python3 scripts/dev/qwen4_server_check.py "$MODEL" --ple "$PLE" --mtp --mtp-depth
      2` with the variable at 1.
- [ ] Copy the rule into the page with the commit of the binaries; commit.
- [ ] The series, clamp check first and last, `--rounds 6 --out "$REDLITE_MAIN/.deps/dev89/M4/conc"`.
- [ ] Record: `benchmarks/m4max-dev89-qwen4-verify-conc.json` and the page's verdict in one of the two words "kept",
      "not kept". Commit `dev89: the experts side by side, measured again`.

**Must not change**: the one-token step stays on the serial encoder; rows stay bit-identical.

**Done when**: the page holds the rule, the interval and the verdict.

**Not known**: whether `main`'s changes since 3627945 moved the pass times. If the paired difference of three-row
passes is under 0.6 ms, look for a merge mistake first (the switch not read), once.

## M5: Attention rows and split products side by side too

**Source**: SPD-4. **Size**: M. **GPU**: about 2 hours. **Depends on**: M4's branch, and the integrator's written word
that D3's cancellation is overruled. **Owner**: as M4 (the same switch).

**What is wrong today** (read, not run): the attention dispatches of the rows and the pair and single of a three-row
Q5_K product run one after the other. The work is specified in full as "WP D3" of
`docs/REDLITE_DEV88_PLAN_D_SPEED.md`. It was cancelled by a rule on llama.cpp's figures (its concurrency is worth 0.23
ms). The argument against that rule: llama.cpp has one dispatch where native has one per row, so its figure says
little about native.

**Files, Decisions and Steps** are those of WP D3, word for word, with these differences:
- Its first step (start only if T is at least 5.0) is replaced by the integrator's word.
- The final verdict is on the sum: experts plus the groups that passed their own 0.10 ms, against the serial pass, by
  M1's rule (`--ab RL_QWEN4_VERIFY_CONC`, six rounds, one series).
- `RL_QWEN4_VERIFY_GROUPS` stays, for the mutation test.
- Expected on top of M4: 0.1 to 0.4 ms (an inference). The Q5_K single reads at about 500 GB/s, so memory probably
  limits it.
- [ ] Read WP D3 whole, then do its steps; one commit `dev89: ...` per group kept.
- [ ] The series and its record.

**What ends it**: no group reaches 0.10 ms, or the sum fails M1's rule. Then the branch is not merged.

**Must not change**: as WP D3. **Done when**: WP D3's checks pass and the page has the verdict on the sum.

**Not known**: whether attention rows overlap at all at long contexts. Measure the group at the positions WP D3 names.

## M6: Why the all-barriers control has two levels

**Source**: SPD-5. **Size**: S (no code). **GPU**: about 30 minutes. **Depends on**: M5 going on. **Owner**: none.

**What is wrong today** (read, not run): the concurrent encoder with a barrier after every dispatch (control C of D1)
took 26.399 ms against 25.110 for the serial one, and only +0.42 ms in the repeat. Three of its ten runs lie under the
serial median, seven are 0.9 to 1.6 ms above it. The cause was not looked for.

**Files**: a section of the result page. The script is `$REDLITE_MAIN/.deps/dev88/D1/passes_ab.py`, copied to
`.deps/dev89/M6/` and changed there.

**Decisions**
- Variants A (`RL_QWEN4_VERIFY_CONC=0`) and C (`RL_QWEN4_VERIFY_CONC=1 RL_QWEN4_VERIFY_GROUPS=0`) only, ten runs each,
  alternated, with a clamp check before and after every run, not only around the series.
- **Rule:** if all of C's slow runs have a clamp check that is not "full", the two levels are the GPU's state: write
  it and stop. If C has two levels on a healthy GPU, write that medians of five cannot judge an encoder change here,
  and stop. Only if C has one level, at least 0.4 ms above A, measure `memoryBarrierWithResources:` on the expert
  groups alone, as an upper bound, uncommitted; under 0.3 ms it is dropped.
- Leaving out barriers where the next dispatch reads nothing new is what M5's groups do: not here.

**Steps**
- [ ] The rule into the page.
- [ ] The runs as one sequence.
- [ ] Every single run in a table, not only medians.
- [ ] Commit `dev89: the cost of the concurrent encoder`.

**Must not change**: no source file is committed. **Done when**: the page names one of the outcomes.

**Not known**: what counts as "two levels" (in D1 three of ten runs lay under A's median and seven 0.9 to 1.6 ms above
it): write the definition into the page before the runs. If C has one level less than 0.4 ms above A, no outcome above
fits: write the figure and stop. Also not known: the cost of the clamp checks to the alternation (ten seconds of load
each). Keep the pause between runs equal.

## M7: One dispatch for all experts against several side by side

**Source**: SPD-3. **Size**: M, throwaway code outside git. **GPU**: about 20 minutes. **Depends on**: M4's result;
best after it. **Owner**: none.

**What is wrong today** (read, not run): the experts are the largest part of the third row (2.35 of 5.46 ms). They
read about 395 MiB per row at about 176 GB/s, while Q5_K and Q6_K products reach 306 and 337. llama.cpp uses one
dispatch for all pairs of expert and row. Whether that is an advantage over dispatches side by side is not known. That
idle cores exist is known (D1: 1.0 ms).

**Files**: `$REDLITE_MAIN/.deps/dev89/M7/bench_experts.m` and its build script (start from the timing loop of
`.deps/dev87/vrows/bench.m`, which holds dense kernels only). In git: a section of the result page.

**Decisions**
- Do not touch `native/redmetal_topk.m`. The kernel text for gate and up (`redmetal_topk_gateup_lanes`) and down
  (`redmetal_topk_down_hc`) is copied into the bench. Its gate and up kernel takes two inputs at most, so the
  single-dispatch variant gets its own copy with an input index per pair.
- Random weights of more than 1 GiB in the types of ISTA IQ3_S's expert layers, other experts for every repetition, so
  that caches do not help. 8, 16 and 24 pairs. Three variants: (a) one dispatch after another, (b) side by side on a
  concurrent encoder, (c) one dispatch with every pair. The outputs of (a), (b) and (c) must be equal byte for byte
  before any time is read.
- Seven repetitions, the minimum and the median of each; variants alternated.
- **Rule:** the question closes unless (c) with 24 pairs is at least 10 % under (b) in the median.
- Second, a count: how often two consecutive steps choose the same expert in a layer. `RL_ROUTE_TRACE` exists only in
  Qwen3-Next's `redlite-generate`; use `rl_qwen4_trace.router_ids` over consecutive single steps of one recorded
  answer. It is the ceiling for sharing an unpack. Report the number; it opens nothing by itself.

**Steps**
- [ ] The rule into the page.
- [ ] (a) with 8 pairs, times the number of layers, against the runtime's 2.35 ms for one more row: within 25 %, or
      the bench does not measure the right thing.
- [ ] (b), (c).
- [ ] The count.
- [ ] Commit `dev89: one expert dispatch against several`.

**Must not change**: no file under `native/`. **Done when**: the page has the three times and "closed" or "(c) wins by
N %".

**Not known**: whether (a) reproduces the runtime. If not within 25 % after two attempts, report the bench as not
representative and stop.

## M8: The draft head on Italian text, simulated

**Source**: SPD-8. **Size**: S (a CPU simulation, a record). **GPU**: no, or about 10 minutes for the recorded
answers. **Depends on**: nothing. **Owner**: none.

**What is wrong today** (read, not run): a draft scores only the first 98,304 output rows while at most one of the
last 32 ids lies past them (`rl_qwen4_draft_rows`, `native/redlite_native_qwen4.c`, about 1073). On Italian 607 of 608
drafts used the full head. A full head costs about 0.3 ms more per draft on the English figure. **In agent work only
0.9 % of the drafts (1,544 of 172,490) are concerned, so the gain there is nil:** this is for Italian and other prose
alone.

**Files**: `$REDLITE_MAIN/.deps/dev89/M8/` for the script; a section of the result page.

**Decisions**
- Input: at least ten Italian answers of 300 tokens or more written by this model (existing logs first; else through
  `$GPU`), turned into ids with `.deps/redmetal/redlite-qwen4 tokenize "$MODEL" --file F --no-special`, which runs on
  the CPU.
- First number: the share of ids at or past 98,304, without the four special ids. A token past the prefix can never be
  drafted.
- **Rule:** above 3 % stop: write the number and close. At or under 3 %, simulate four rules (two, three and four ids
  allowed among the last 32; one id in a window of 64) and give for each the share of drafts on the short head and the
  drafts lost.
- The simulation must also say what it cannot see: a short head raises the block's probability of its draft and so
  weakens the gates at 0.7 and 0.9. If a rule still looks better, the next step is a trace of `p1` with
  `RL_QWEN4_MTP_DRAFT_ROWS=98304` and with 0, on two answers. No change of `rl_qwen4_draft_rows` in this package.

**Steps**
- [ ] Collect the answers.
- [ ] Count.
- [ ] Apply the rule.
- [ ] Commit `dev89: how much Italian lies past the draft's short head`.

**Must not change**: no source file. **Done when**: the page has the share and the rule's outcome.

**Not known**: the share. If the answers on disk are too few, say how many were generated for this.

## In work

Nothing of this track was in work on 2026-12-27.

## Not planned

- **SPD-9**, the cost of the recurrent state's snapshots: a third row writes 60 MiB more, which at 300 to 500 GB/s is
  0.13 to 0.21 ms (an estimate, not measured), under 0.5 % of decode; the alternative is a rewritten recurrence
  kernel, which has lost bit identity here before. One line in `docs/WHAT_DID_NOT_WORK.md` with this bound (M3's page
  carries the entry).
- **SPD-10**, one matrix kernel for one, two and three rows: large, about 0.75 ms by the existing bench, and it
  changes the bits of the plain step for every user, which needs the owner before the bench. Nothing on disk says it
  can work.
- **SPD-11**, verify rows that are not bit-identical, as an option: already in the owner's table (section 6 of
  `docs/REDLITE_DEV88_PLAN.md`), not built. Advice: no. The estimate there (about 106 tok/s from 98 on code) is higher
  than what dev87's bench supports (about 0.75 ms a pass, 1.5 %).

## Every item

| Item | Where |
| --- | --- |
| SPD-1 | M3 |
| SPD-2 | M2 |
| SPD-3 | M7 |
| SPD-4 | M5 |
| SPD-5 | M6 |
| SPD-6 | M1 |
| SPD-7 | M2 |
| SPD-8 | M8 |
| SPD-9 | not planned |
| SPD-10 | not planned |
| SPD-11 | not planned |
| D2 of dev88, decided again | M4 |
