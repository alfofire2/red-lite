# dev88: the third token of an MTP pass

With two MTP drafts the native Qwen4 runtime checks three tokens in one pass. In dev87 the third token cost it 6.9 ms
and llama.cpp about 4.5 ([REDLITE_DEV87_ENGINES.md](REDLITE_DEV87_ENGINES.md)). This page is what track D of dev88
measured and tried about that difference. One change came out of it, the experts of a pass's rows side by side: the
same bits, a three-token pass about 1 ms shorter, and not merged ([What was decided](#what-was-decided)). The
difference is milliseconds per pass: with two ungated drafts the engines are level in tokens per pass, 2.38 and 2.34
over eight requests ([Tokens per pass](#tokens-per-pass)).

## llama.cpp's third token

**Question.** How much of the 2.4 ms comes from llama.cpp's concurrent Metal encoder, and how much from its fused
operations? Both can be switched off with an environment variable, so no code was needed.

**Setup.** 2026-12-26, Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger. llama.cpp 3a4d304 (the Qwen4 pin) on
ISTA-DASLab IQ3_S (`Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`), the n-gram table from part 2 of Unsloth's
UD-Q4_K_XL, drafts from `mtp-Qwen4-35B-A3B-Q8_0.gguf`, context 32768. One server per configuration, a discarded
warm-up, then the greedy requests `code` and `rewrite a file with type hints` at 600 tokens twice, the second round
used. Twelve configurations in order, then the same twelve in reverse order. Milliseconds are decode time over passes,
from the server's own log, drafting included.

```bash
$GPU bash session1.sh     # the machine's state, and that the switches switch
$GPU bash session2.sh     # run.sh: 24 server starts; then four more at trace level for the drafting time
python3 table.py          # every number below
```

The scripts and logs are in `.deps/dev88/D0/` of the development Mac, not in git.

| llama.cpp, ms | step | two tokens | three tokens | second token | third token | tokens per pass (two drafts) |
| --- | --- | --- | --- | --- | --- | --- |
| as it is | 13.17 | 20.03 | 24.56 | 6.86 | 4.53 | 2.824 |
| serial encoder (`GGML_METAL_CONCURRENCY_DISABLE`) | 14.79 | 22.94 | 27.70 | 8.15 | 4.76 | 2.824 |
| no fusion (`GGML_METAL_FUSION_DISABLE`) | 16.37 | 23.38 | 28.08 | 7.02 | 4.69 | 2.817 |
| serial encoder, no fusion | 17.64 | 25.98 | 30.82 | 8.34 | 4.84 | 2.817 |

Each value is the mean of the forward and the reverse run; the two never differ by more than 0.21 ms. The first row
reproduces dev87 (13.1, 19.9 and 24.4 ms). A plain native decode before the runs took 13.36 ms per token (75 tok/s),
and the GPU clamp check said `verdict: full` at every one of its five readings: before and after the state and switch
runs, before the table's runs, after them, and after the drafting runs.

Its concurrent encoder makes the third token 0.23 ms cheaper, 0.1 of the 2.4 ms difference to the native runtime's 6.9
ms; 0.05 of the 0.23 ms are in its second draft and not in the verify pass. Its fusion makes the third token 0.16 ms
cheaper, 0.07 of the difference.

Together the two are worth 0.31 ms. They matter for the rest of the pass: the encoder saves 1.62 ms on a plain step
and 1.29 ms on the second token, the fusion 3.20 and 0.16 ms.

**The second draft.** From the server's trace lines on the `code` request, one run per configuration (time of the
drafting calls over their number, warm-up subtracted):

| llama.cpp, ms of drafting per pass | one draft | two drafts | second draft |
| --- | --- | --- | --- |
| as it is | 2.52 | 4.59 | S = 2.07 |
| serial encoder | 2.58 | 4.70 | S' = 2.12 |

S' - S is 0.05 ms. It compares single runs, so it only says that the encoder does little for the second draft. If S is
taken at face value, about 2.5 of the 4.53 ms are left for the third row in the trunk, against 5.46 ms in the native
trunk (dev87): the difference in the trunk row would be about 3 ms, larger than the 2.4 ms of the whole token. This is
a subtraction, not a measurement: the draft context's own pass over the verified rows has no timer.

**Reading.** The rule was written before the run: T is the third token with the serial encoder and the fusion on, less
S' - S. The forward half gives 4.74 ms and the reverse half 4.69, both under 5.0 ms.

- The concurrent encoder does not explain the cheap third token, and neither does fusion. With both off it still costs
  4.84 ms.
- **D3** (attention rows and the Q5_K split side by side, the encoder's kind of overlap) is cancelled by the rule.
- **D1** goes on. llama.cpp puts the experts of all rows into one dispatch under every setting above, so this run
  could not switch that overlap off. That it is the cause was left to test, and is not a result of this section.

**A count one too high.** The script counts llama.cpp's passes as tokens less accepted drafts, which includes the
prompt's own first token: one pass too many per request (found in D4, below). Corrected, the first row is 13.19, 20.10
and 24.68 ms, its third token 4.58 ms and the serial encoder's 4.82; T is about 4.77 ms, still under 5.0, so both
decisions stand. The table keeps the figures as they were read.

## Tokens per pass

**Question.** With two drafts llama.cpp got 2.70 tokens out of a pass on the `code` request in dev87 and our server
2.53 ([REDLITE_DEV87_ENGINES.md](REDLITE_DEV87_ENGINES.md)). Is that the draft weights (llama.cpp drafts with a
separate Q8_0 head, the native block is the model file's own Q4_K) or the native gate, which skips a second draft the
block gives less than 0.9?

**Answer.** It is the gate: with it off (`--mtp-pmin 0`) our server gets 2.69 tokens per pass on `code` against
llama.cpp's 2.70, and 2.38 against 2.34 over all eight requests.

**Setup.** 2026-12-26, 11:48 to 11:51, Apple M4 Max 48 GiB, macOS 27.3.1. ISTA-DASLab IQ3_S
(`Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`), the n-gram table from part 2 of Unsloth's UD-Q4_K_XL, context
32768, greedy, at most 600 tokens, one round after a discarded warm-up. Native: `redlite-qwen4-server` of `main` at
55ebca0 with `--mtp --mtp-depth 2 --mtp-pmin 0`, 18432 MiB, no gate on the first draft either. llama.cpp 3a4d304 with
`mtp-Qwen4-35B-A3B-Q8_0.gguf` and `--spec-draft-n-max 2`. The counts are from the servers' own logs. llama.cpp ran at
trace level, so no time is taken from these runs.

```bash
# engine_passes.py run --verbose --rounds 1 --reqs all native:2 llama:2, the machine's state around it
$GPU bash session1.sh
python3 table.py run/result.json   # the table; counters.txt holds the check of the counts
```

Tokens per pass is tokens over passes. P1 is the share of passes that keep the first draft, P2 the share of those that
keep the second too.

| request | passes, native | llama.cpp | tokens per pass, native | llama.cpp | P1, native | llama.cpp | P2, native | llama.cpp |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| code | 223 | 222 | 2.691 | 2.703 | 89.2 % | 91.0 % | 89.4 % | 88.1 % |
| prose | 294 | 292 | 2.041 | 2.055 | 64.6 % | 68.5 % | 61.1 % | 55.0 % |
| code, thinking | 242 | 252 | 2.479 | 2.381 | 82.2 % | 78.2 % | 79.9 % | 77.7 % |
| italian | 304 | 333 | 1.717 | 1.778 | 50.7 % | 55.6 % | 41.6 % | 40.0 % |
| agent turn, 2 files read, thinking | 12 | 11 | 2.333 | 2.545 | 75.0 % | 90.9 % | 88.9 % | 90.0 % |
| rewrite a file with type hints | 203 | 203 | 2.956 | 2.956 | 98.0 % | 99.0 % | 99.0 % | 98.5 % |
| json extraction | 57 | 56 | 2.930 | 3.000 | 96.5 % | 100.0 % | 100.0 % | 100.0 % |
| logic puzzle, thinking | 230 | 251 | 2.609 | 2.390 | 87.8 % | 78.5 % | 83.2 % | 78.2 % |
| all | 1565 | 1620 | 2.375 | 2.338 | 77.1 % | 77.0 % | 78.3 % | 74.7 % |

The rule was written before the run: at 0.98 of llama.cpp's sum or more, the two keep the same, and there is nothing
to fix. The ratio is 1.016. The run with llama.cpp drafting from the model file's own block was for the other case, so
it was not made.

The scripts and logs are in `.deps/dev88/D4/` of the development Mac, not in git.

**How far this goes.**

- Two requests are more than 5 % apart, in opposite directions: the logic puzzle (native 9 % higher) and the agent
  turn (native 8 % lower, on 28 tokens and a dozen passes). Without the logic puzzle the sum is 2.335 against 2.329,
  so the native lead is that one request and is not a finding; that the two are level is.
- The engines do not always write the same answer (Italian ends after 522 tokens in one and 592 in the other), so a
  single row compares two texts as well as two drafters.
- The gated 2.53 is dev87's figure and was not run again. The gate is not a defect: it gives up tokens per pass to
  avoid third rows that would be thrown away ([REDLITE_DEV87_GATE.md](REDLITE_DEV87_GATE.md)).
- The run compares the two set-ups as they are served, not the weights alone. The Q8_0 head and the Q4_K block were
  not swapped inside one engine.
- The script counts llama.cpp's passes as tokens less accepted drafts, which includes the prompt's own first token:
  one pass too many on six of the eight requests. From llama.cpp's draft counters the sum is 2.343 in 1614 passes and
  the ratio 1.014; the agent turn is then 2.42 against 2.70, 10 % apart. The reading does not change.

The GPU clamp check said `verdict: full` before and after the run, and a plain native decode gave 69.4 and 70.1 tok/s.

## Experts side by side

**This code is not on `main`.** This section and the next describe the branch `dev88/verify-conc`, commit `470a710`,
which stays unmerged as the record. The switches `RL_QWEN4_VERIFY_CONC` and `RL_QWEN4_VERIFY_GROUPS` and the test
`conc_check` exist only there: on `main` the two variables do nothing. Every command of the two sections needs
binaries built from that branch; `passes_ab.py` is in `.deps/dev88/D1/` of the development Mac, not in git.

**What.** With the branch's `RL_QWEN4_VERIFY_CONC=1` (off by default) a verify pass of two or three rows is encoded on
a concurrent Metal encoder. A barrier follows every dispatch, except inside three groups per layer whose members do
not depend on each other. No kernel changed and no pipeline was added: the rows use the same kernels with other buffer
offsets.

| Group | Dispatches side by side | Reads | Writes |
| --- | --- | --- | --- |
| 1 | the shared expert's down (all rows in one), `rl_route` of each row | the shared activations; the row's router logits, the residency table | the shared output; the row's plan |
| 2 | gate/up of each row | the row's plan and FFN input, the expert slabs | the row's part of the activation buffer |
| 3 | down, weighted sum and residual write of each row | the row's plan, activations, shared output, gate and write weights, the slabs | the row's streams |

Ten dependent dispatches per layer become three. Groups 2 and 3 are one new function,
`redmetal_topk_pool_encode_device_hc_rows`. The one-token step, the prefill and the MTP block's steps stay on the
serial encoder. `RL_QWEN4_VERIFY_GROUPS=0` keeps the concurrent encoder but opens no group: the control C below.

**Same bits, without a model.** `conc_check` in the branch's `redlite-qwen4-metal-test` runs thirteen passes and a
step ten times and compares logits, streams and the state after each pass with the serial encoder's. A file whose
experts do not fit the fused kernel takes the old path inside the concurrent encoder and is checked too. The suite's
second run has the switch on for every other check. Two barriers were removed on purpose, one at a time: the one
between gate/up and down, and the one after the routes. Both times the test failed at the first pass of the first
round.

**Same bits, on the model.** ISTA-DASLab IQ3_S, `metal-parity --verify`, expert cache 18432 MiB, against single steps:

| Ids | Depth | Passes | Rows and states compared | Not bit-identical | Layers side by side |
| --- | --- | --- | --- | --- | --- |
| 60 from position 0 | 2 | 29 | 59 and 29 | 0 | 1160 |
| 60 from position 0 | 1 | 39 | 59 and 39 | 0 | 1560 |
| 190 from position 230 | 2 | 94 | 189 and 94 | 0 | 3760 |
| 200 from position 2345 (past the indexer's top-k) | 2 | 100 | 199 and 100 | 0 | 4000 |

**Time.** 2026-12-26, Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger, the same file. `RL_QWEN4_PROFILE=1` of
`redlite-qwen4 generate`, a code request, 300 tokens, every pass of three rows, five runs of each variant alternated
(A B C, C B A, ...). The rule asks for a second series when the gain is smaller than A's spread, as it was in the
first one (0.85 ms against 1.33), and then judges by all ten runs.

```bash
# needs the branch dev88/verify-conc
$GPU python3 passes_ab.py OUT A=RL_QWEN4_VERIFY_CONC=0 \
  B=RL_QWEN4_VERIFY_CONC=1,RL_QWEN4_VERIFY_GROUPS=1 C=RL_QWEN4_VERIFY_CONC=1,RL_QWEN4_VERIFY_GROUPS=0
```

| Wall ms per pass | Series 1, 15:03 | Series 2, 15:26 |
| --- | --- | --- |
| A: serial encoder | 24.061 / 24.886 / 24.652 / 25.016 / 25.395 | 25.505 / 24.990 / 25.403 / 25.583 / 25.204 |
| B: experts side by side | 24.039 / 23.922 / 24.002 / 24.332 / 24.820 | 24.120 / 23.960 / 24.192 / 24.079 / 24.415 |
| C: concurrent encoder, a barrier after every dispatch | 24.614 / 24.459 / 26.041 / 26.507 / 26.291 | 26.690 / 26.707 / 26.704 / 26.517 / 24.770 |

| Median of ten, ms | Wall | against A | GPU busy | against A |
| --- | --- | --- | --- | --- |
| A | 25.110 | | 24.398 | |
| B | 24.099 | -1.011 | 23.127 | -1.270 |
| C | 26.399 | +1.289 | 25.337 | +0.939 |

By series B's median wall is 0.85 and 1.28 ms under A's, its GPU busy 1.11 and 1.49 ms. The GPU clamp check said
`verdict: full` before and after both series, and a plain decode before them gave 78.2 and 75.6 tok/s. Every run wrote
the ids of the plain decode. An earlier start at 14:44, right after the model checks, stopped before measuring
anything: its plain decode was 69.8 tok/s and the script asks for 70.

C says that the concurrent encoder with its barriers costs something by itself, 0.4 to 1.3 ms per pass, and that the
cost is not steady. The table gives +1.29 ms of wall time and +0.94 of GPU busy; a repeat of the series by the
reviewer on the same day gave +0.42 and +0.09. In the table's runs C has two levels: three of ten are under A's median
and seven are 0.9 to 1.6 ms above it. The cause was not looked for. What the overlap gains over C is as uncertain.

**Verdict.** The rule, written before the run: B at least 0.40 ms under A in wall time and 0.20 ms in GPU busy time,
with every bit equal. D1 passes, and D2 (the switch on by default, judged on requests) could start. This is a time per
pass of one request under the profiler, not a gain in tokens per second. The switch stayed off at this point.

## Not kept alone

**Verdict: not kept alone.** D2 was to make the overlap the default. The rule was written before the run: at least
0.60 ms per three-row pass in the profile, a geometric mean above +2.0 % over eight requests, no answer different, no
request of 160 tokens or more slower than -2 %. Two full series of the same bench gave **+2.58 %** and **+1.58 %**:
the first is above the bar, the second is not. Everything else in the rule holds in both. A gain that passes in one
series of two is not shown to be above +2.0 %, so on the branch the switch stays off unless it is set to 1.

After the first series the switch was on by default on the branch for a while (commit e5fd822, taken back). The second
is the reviewer's.

**Profile.** Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger, ISTA IQ3_S, on the code with the growing state
(`RL_QWEN4_GROW` not set, which on that code meant the whole context at open) merged in. Series 1 on 2026-12-26 at
20:16, series 2 on 2026-12-27 at 01:50. Five runs each, alternated, 300 tokens, every pass of three rows.

```bash
# needs the branch dev88/verify-conc
$GPU python3 passes_ab.py OUT A=RL_QWEN4_VERIFY_CONC=0 B=RL_QWEN4_VERIFY_CONC=1
```

| ms per pass | Wall, five runs | Median | against A | GPU busy, median | against A |
| --- | --- | --- | --- | --- | --- |
| 1, A: serial encoder | 25.240 / 25.144 / 25.548 / 25.464 / 25.409 | 25.409 | | 24.702 | |
| 1, B: experts side by side | 24.337 / 24.901 / 24.389 / 23.846 / 24.339 | 24.339 | -1.070 | 23.369 | -1.333 |
| 2, A: serial encoder | 25.269 / 24.567 / 25.183 / 29.425 / 24.748 | 25.183 | | 24.450 | |
| 2, B: experts side by side | 23.812 / 23.284 / 23.680 / 24.135 / 23.909 | 23.812 | -1.371 | 22.826 | -1.624 |

Plain decode before them gave 74.7 and 75.0 tok/s; the GPU clamp check said `verdict: full` before and after each
series. The gain per pass is there both times.

**Requests.** Right after each profile, 20:18 to 20:27 and 01:52 to 02:00, `redlite-qwen4-server` started as `redlite
serve --qwen4 --native` starts it (`--mtp --mtp-depth 2 --mtp-pmin1 0.7`), greedy, 400 tokens at most, context 32768.
A discarded server, then three alternated rounds. Clamp check `verdict: full` before and after both.

```bash
# the script is on main; the server must be built from the branch dev88/verify-conc (--bin DIR names its directory)
$GPU python3 scripts/dev/qwen4_mtp_depth_bench.py "$MODEL" --ple "$PLE" --out OUT --ab RL_QWEN4_VERIFY_CONC
```

| Request | Generated | 1: off, tok/s | 1: on, tok/s | 1: medians | 2: off, tok/s | 2: on, tok/s | 2: medians | Passes (of three tokens) | Single steps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| code | 400 | 96.2 / 96.8 / 96.0 | 99.5 / 98.2 / 99.6 | +3.4 % | 97.2 / 97.9 / 97.8 | 100.7 / 100.5 / 100.6 | +2.9 % | 140 (96) | 34 |
| prose | 400 | 84.3 / 83.8 / 84.6 | 84.9 / 85.9 / 84.8 | +0.7 % | 86.2 / 84.6 / 87.0 | 86.7 / 87.3 / 86.4 | +0.6 % | 148 (44) | 90 |
| code, thinking | 400 | 90.0 / 91.0 / 90.4 | 92.7 / 92.1 / 93.2 | +2.5 % | 91.7 / 90.7 / 92.8 | 93.7 / 93.4 / 93.4 | +1.9 % | 147 (72) | 54 |
| Italian | 400 | 74.8 / 74.5 / 75.0 | 76.3 / 75.5 / 74.9 | +0.9 % | 75.9 / 74.9 / 76.5 | 75.4 / 76.1 / 75.8 | -0.1 % | 149 (21) | 120 |
| agent turn, two files read, thinking | 28 | 86.9 / 86.6 / 88.8 | 91.8 / 88.5 / 88.9 | +2.3 % | 87.7 / 94.0 / 92.1 | 89.5 / 90.8 / 91.5 | -1.4 % | 10 (7) | 2 |
| rewrite a file with type hints | 400 | 104.0 / 105.3 / 104.4 | 109.8 / 108.5 / 108.8 | +4.2 % | 107.2 / 107.7 / 108.4 | 110.8 / 111.1 / 111.8 | +3.2 % | 133 (131) | 4 |
| JSON extraction | 167 | 102.4 / 102.6 / 104.8 | 106.6 / 107.7 / 106.0 | +3.9 % | 104.3 / 103.4 / 105.8 | 107.8 / 107.2 / 109.4 | +3.4 % | 57 (53) | 1 |
| logic puzzle, thinking | 400 | 95.1 / 95.1 / 95.1 | 97.3 / 97.6 / 98.1 | +2.6 % | 97.2 / 98.3 / 99.5 | 102.1 / 98.2 / 100.7 | +2.4 % | 140 (88) | 41 |
| **geometric mean** | | | | **+2.58 %** | | | **+1.58 %** | | |

No answer differs within a series, and the pass counters are the same in both. The three rounds taken one by one give
+3.33, +2.41 and +1.93 % in the first series, +2.42, +1.69 and +1.11 % in the second. The agent turn, 28 tokens long,
moves most between the series; without it they give +2.62 and +2.01 %, which is not the number the rule asks for.

The gain is larger where more passes have three tokens. Code, the rewrite and JSON (69 to 98 % of the passes): +3.4 to
+4.2 %, then +2.9 to +3.4 %. Code with thinking and the puzzle (49 and 63 %): +2.5 and +2.6 %, then +1.9 and +2.4 %.
Prose and Italian (30 and 14 %): under 1 % both times, and in the second series the ranges of the two settings overlap
on both.

Other agents ran CPU-only tests on the machine around the second series; whether that moved it was not measured. The
figures of both series are in `benchmarks/m4max-dev88-qwen4-verify-conc.json`.

**The test above 256 positions.** Up to 256 positions a row attends in one dispatch; above, or past the indexer's
top-k, in a split and a merge that reads what the split wrote. On the branch `conc_check` also starts at position 250,
once with every position attended and once with 160 kept positions. In a scratch copy the barrier between split and
merge was removed, one place at a time:

| Barrier removed | from 12 (kept positions from 32 on) | from 250, every position | from 250, 160 kept |
| --- | --- | --- | --- |
| none | OK | OK | OK |
| over all positions | OK | **fails** | OK |
| over the kept positions | fails | OK | **fails** |

The first barrier was seen by no model-free check before that; the second already was, by both calls from 12. From 250
with 160 kept positions the first pass of the first round differs from the serial one; the other failures show as `a
GPU-routed expert was not resident`, the next router having read garbage activations. One run each.

**Checks with the switch on,** each with `RL_QWEN4_VERIFY_CONC=1`, against single steps, every row and state
bit-identical:

| Check | Passes | Layers side by side |
| --- | --- | --- |
| ISTA IQ3_S, 60 ids from position 0, two drafts | 29 | 1160 |
| the same, one draft | 39 | 1560 |
| ISTA IQ3_S, 190 ids from position 230 | 94 | 3760 |
| ISTA IQ3_S, 200 ids from position 2345 | 100 | 4000 |
| the same with `RL_QWEN4_GROW=1024 RL_QWEN4_GROW_LOG=1`: two grow lines (1024 to 2048 to 2545 positions) | 100 | 4000 |
| Unsloth UD-Q4_K_XL, 60 ids from position 0 | 29 | 1160 |
| `RL_QWEN4_GROW=8 redlite-qwen4-metal-test`, the whole model-free suite | OK | |

**Checks with the switch on by default,** no variable set, commit e5fd822 (since taken back), 2026-12-26, 22:20 to
23:54. The runtime differs from the branch's last one only in what an unset `RL_QWEN4_VERIFY_CONC` means:

| Check | Result |
| --- | --- |
| `scripts/build_qwen4_metal.sh`: the suite as it is, on the older kernels with `RL_QWEN4_VERIFY_CONC=0`, and at `RL_QWEN4_GROW=8` | OK, three runs |
| `qwen4_metal_check.sh MODEL --long`, ISTA IQ3_S | exit 0. Verify at depth 1 and 2 over 60 ids and at depth 2 over 2545 (1272 passes, 2544 rows): 0 not bit-identical. `--mtp` and `--mtp --mtp-depth 2` write the text of the plain decode |
| `qwen4_server_check.py --mtp --mtp-depth 2` | `QWEN4 SERVER CHECK: YES` |
| `qwen4_server_check.py --state --mtp` | `QWEN4 STATE CHECK: YES` |
| `local_ci.sh` | `LOCAL CI: PASS` |
| `regress_m4.sh --quick`, Qwen3-Next IQ2_XXS (it shares `redmetal_topk.m`) | pass=57 fail=0 skip=1 |

**Checks of the branch's last code,** the switch off by default, no variable set where none is named, commit cebf518,
2026-12-27, 02:14 to 02:30. The long Metal check and the Qwen3-Next regression of the table above were not repeated:

| Check | Result |
| --- | --- |
| `scripts/build_qwen4_metal.sh`: the suite as it is, on the older kernels with `RL_QWEN4_VERIFY_CONC=1`, and at `RL_QWEN4_GROW=8` | OK, three runs |
| `metal-parity --verify --mtp-depth 2`, ISTA IQ3_S, 60 ids from position 0 | 29 passes, 0 not bit-identical, side by side on 0 layers |
| the same with `RL_QWEN4_VERIFY_CONC=1` | 29 passes, 0 not bit-identical, 1160 layers |
| 200 ids from position 2345 with `RL_QWEN4_VERIFY_CONC=1` | 100 passes, 0 not bit-identical, 4000 layers |
| `qwen4_server_check.py --mtp --mtp-depth 2` | `QWEN4 SERVER CHECK: YES` |
| `qwen4_server_check.py --state --mtp` | `QWEN4 STATE CHECK: YES` |
| `local_ci.sh` | `LOCAL CI: PASS` |

## What was decided

2026-12-27. The plan's stop rule for D2 ([REDLITE_DEV88_PLAN_D_SPEED.md](REDLITE_DEV88_PLAN_D_SPEED.md), WP D2): when
the change is "not kept alone" and there is no D3 to add to it, its branch stays unmerged as the record, and the bench
and this page go to `main` by themselves. D3 was cancelled by D0, so the rule applies.

- **On `main`:** the bench's option `--ab VAR[=V0,V1]` with its tests, this page, and the record
  `benchmarks/m4max-dev88-qwen4-verify-conc.json`.
- **Not on `main`:** the concurrent encoder of the verify pass, its two switches and `conc_check`. They are the branch
  `dev88/verify-conc`, commit `470a710`.

The gain per three-row pass, B under A, every series that was completed (medians of five runs each):

| Series | Wall, ms | GPU busy, ms |
| --- | --- | --- |
| D1, first, 2026-12-26 | 0.847 | 1.113 |
| D1, second, 2026-12-26 | 1.283 | 1.489 |
| D1, the reviewer's, 2026-12-26 | 1.436 | 1.714 |
| D2, the author's, 2026-12-26 | 1.070 | 1.333 |
| D2, the first review's, 2026-12-27 | 1.371 | 1.624 |
| D2, the second review's, 2026-12-27 | 1.432 | 1.679 |

In three of the six the gain is smaller than the spread of A's five runs: D1's first (1.33 ms), D1's reviewer's (3.85)
and D2's first review's (4.86). The sign is the same in all six.

The gain on the eight requests, geometric mean, against a bar of more than +2.0 %: **+2.58 %** in the author's series,
**+1.58 %** in the reviewer's.

**The integrator's reason.** The gain per pass is real and repeatable, but the gain on requests sits at the bar. Two
series of the same bench on the same runtime code, the switch set explicitly in both, differ by one point. This bench
cannot tell whether the true gain is above or below +2 %, and in the integrator's judgement more runs of it would not
change that.

**What would let the decision be taken again:** a bench that separates 2 %. One is planned in dev89.

## Scope boundary

- Implemented on `main`: `--ab VAR[=V0,V1]` in `scripts/dev/qwen4_mtp_depth_bench.py`. No runtime change.
- Implemented on the branch `dev88/verify-conc` (commit `470a710`), not merged: the experts of a verify pass's rows
  side by side on a concurrent encoder, opt-in with `RL_QWEN4_VERIFY_CONC=1`. The tests, bit checks and times of the
  next three bullets are of that branch.
- Tested without a model, on the branch: concurrent passes against serial ones bit for bit, in float32 and half K/V,
  with a growing state, across position 256 and past the indexer's top-k, and with four barriers removed, one at a
  time, to see the test fail.
- Bit-checked on the model, on the branch: ISTA IQ3_S at three places up to position 2545, and UD-Q4_K_XL over 60 ids
  from position 0.
- Measured: the native pass (six series) and eight greedy requests (two series) with the switch off and on, on one
  Apple M4 Max 48 GiB, with ISTA IQ3_S only, on 2026-12-26 and 2026-12-27. Nothing is claimed for another Mac, model
  file, sampled decoding or a long context: the longest prompt had 11,951 tokens and an answer of 28.
- Measured: llama.cpp's passes with two of its Metal switches, on the same Mac, one model file and two requests, on
  2026-12-26. The native runtime's 6.9 ms and 5.46 ms it is compared with are dev87's figures.
- Target not reached: a gain above +2.0 % on the eight requests (+2.58 %, but +1.58 % in the repeat).
- `RL_QWEN4_VERIFY_GROUPS` was to go at the end of the track. It is still on the branch because `conc_check` uses it
  for its control run.
- Measured: tokens per pass of both engines with two ungated drafts, eight requests, one round, one Mac, one model
  file, 2026-12-26. No runtime change follows.
- Not measured: llama.cpp drafting with the model file's own block (`--spec-type draft-mtp` without `-md`).
- Not measured: what a two-row pass gains by itself; tokens per second of these series with the growing state (the
  default since track C's pull request; here the whole context was allocated at open).
- Not varied: `GGML_METAL_GRAPH_OPTIMIZE_DISABLE`, llama.cpp's reordering of the graph.
- llama.cpp's timings are those of one session, not a benchmark of it: two of the settings are ones nobody would serve
  with.