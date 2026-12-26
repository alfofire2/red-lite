# dev88: the third token of an MTP pass

With two MTP drafts the native Qwen4 runtime checks three tokens in one pass. In dev87 the third token cost it 6.9 ms
and llama.cpp about 4.5 ([REDLITE_DEV87_ENGINES.md](REDLITE_DEV87_ENGINES.md)). This page collects what track D
measures and tries about that difference.

## llama.cpp's third token

**Question.** How much of the 2.4 ms comes from llama.cpp's concurrent Metal encoder, and how much from its fused
operations? Both can be switched off with an environment variable, so no code was needed.

**Setup.** 2026-12-26, Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger. llama.cpp 3a4d304 (the Qwen4 pin) on
ISTA-DASLab IQ3_S (`Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`), the n-gram table from part 2 of Unsloth's
UD-Q4_K_XL, drafts from `mtp-Qwen4-35B-A3B-Q8_0.gguf`, context 32768. One server per configuration, a discarded warm-up,
then the greedy requests `code` and `rewrite a file with type hints` at 600 tokens twice, the second round used. Twelve
configurations in order, then the same twelve in reverse order. Milliseconds are decode time over passes, from the
server's own log, drafting included.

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
reproduces dev87 (13.1, 19.9 and 24.4 ms). A plain native decode before the runs took 13.36 ms per token (75 tok/s), and
the GPU clamp check said `verdict: full` at every one of its five readings: before and after the state and switch runs,
before the table's runs, after them, and after the drafting runs.

Its concurrent encoder makes the third token 0.23 ms cheaper, 0.1 of the 2.4 ms difference to the native runtime's
6.9 ms; 0.05 of the 0.23 ms are in its second draft and not in the verify pass. Its fusion makes the third token 0.16 ms
cheaper, 0.07 of the difference.

Together the two are worth 0.31 ms. They matter for the rest of the pass: the encoder saves 1.62 ms on a plain step and
1.29 ms on the second token, the fusion 3.20 and 0.16 ms.

**The second draft.** From the server's trace lines on the `code` request, one run per configuration (time of the
drafting calls over their number, warm-up subtracted):

| llama.cpp, ms of drafting per pass | one draft | two drafts | second draft |
| --- | --- | --- | --- |
| as it is | 2.52 | 4.59 | S = 2.07 |
| serial encoder | 2.58 | 4.70 | S' = 2.12 |

S' - S is 0.05 ms. It compares single runs, so it only says that the encoder does little for the second draft. If S is
taken at face value, about 2.5 of the 4.53 ms are left for the third row in the trunk, against 5.46 ms in the native
trunk (dev87): the difference in the trunk row would be about 3 ms, larger than the 2.4 ms of the whole token. This is a
subtraction, not a measurement: the draft context's own pass over the verified rows has no timer.

**Reading.** The rule was written before the run: T is the third token with the serial encoder and the fusion on, less
S' - S. The forward half gives 4.74 ms and the reverse half 4.69, both under 5.0 ms.

- The concurrent encoder does not explain the cheap third token, and neither does fusion. With both off it still costs
  4.84 ms.
- **D3** (attention rows and the Q5_K split side by side, the encoder's kind of overlap) is cancelled by the rule.
- **D1** goes on. llama.cpp puts the experts of all rows into one dispatch under every setting above, so this run could
  not switch that overlap off. That it is the cause is what is left to test, not a result of this page.

## Experts side by side

**What.** With `RL_QWEN4_VERIFY_CONC=1` (off when this section was measured, the default since the next one) a verify
pass of two or three rows is encoded on a concurrent Metal encoder. A barrier follows every dispatch, except inside
three groups per layer whose members do not depend on each other. No kernel changed and no pipeline was added: the rows
use the same kernels with other buffer offsets.

| Group | Dispatches side by side | Reads | Writes |
| --- | --- | --- | --- |
| 1 | the shared expert's down (all rows in one), `rl_route` of each row | the shared activations; the row's router logits, the residency table | the shared output; the row's plan |
| 2 | gate/up of each row | the row's plan and FFN input, the expert slabs | the row's part of the activation buffer |
| 3 | down, weighted sum and residual write of each row | the row's plan, activations, shared output, gate and write weights, the slabs | the row's streams |

Ten dependent dispatches per layer become three. Groups 2 and 3 are one new function,
`redmetal_topk_pool_encode_device_hc_rows`. The one-token step, the prefill and the MTP block's steps stay on the serial
encoder. `RL_QWEN4_VERIFY_GROUPS=0` keeps the concurrent encoder but opens no group: the control C below.

**Same bits, without a model.** `conc_check` in `redlite-qwen4-metal-test` runs thirteen passes and a step ten times and
compares logits, streams and the state after each pass with the serial encoder's. A file whose experts do not fit the
fused kernel takes the old path inside the concurrent encoder and is checked too. The suite's second run has the switch
on for every other check. Two barriers were removed on purpose, one at a time: the one between gate/up and down, and the
one after the routes. Both times the test failed at the first pass of the first round.

**Same bits, on the model.** ISTA-DASLab IQ3_S, `metal-parity --verify`, expert cache 18432 MiB, against single steps:

| Ids | Depth | Passes | Rows and states compared | Not bit-identical | Layers side by side |
| --- | --- | --- | --- | --- | --- |
| 60 from position 0 | 2 | 29 | 59 and 29 | 0 | 1160 |
| 60 from position 0 | 1 | 39 | 59 and 39 | 0 | 1560 |
| 190 from position 230 | 2 | 94 | 189 and 94 | 0 | 3760 |
| 200 from position 2345 (past the indexer's top-k) | 2 | 100 | 199 and 100 | 0 | 4000 |

**Time.** 2026-12-26, Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger, the same file. `RL_QWEN4_PROFILE=1` of
`redlite-qwen4 generate`, a code request, 300 tokens, every pass of three rows, five runs of each variant alternated
(A B C, C B A, ...). The rule asks for a second series when the gain is smaller than A's spread, as it was in the first
one (0.85 ms against 1.33), and then judges by all ten runs.

```bash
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
`verdict: full` before and after both series, and a plain decode before them gave 78.2 and 75.6 tok/s. Every run wrote the
ids of the plain decode. An earlier start at 14:44, right after the model checks, stopped before measuring anything: its
plain decode was 69.8 tok/s and the script asks for 70.

C says that the concurrent encoder with its barriers costs something by itself, 0.4 to 1.3 ms per pass, and that the
cost is not steady. The table gives +1.29 ms of wall time and +0.94 of GPU busy; a repeat of the series by the reviewer
on the same day gave +0.42 and +0.09. In the table's runs C has two levels: three of ten are under A's median and seven
are 0.9 to 1.6 ms above it. The cause was not looked for. What the overlap gains over C is as uncertain.

**Verdict.** The rule, written before the run: B at least 0.40 ms under A in wall time and 0.20 ms in GPU busy time, with
every bit equal. D1 passes, and D2 (the switch on by default, judged on requests) can start. This is a time per pass of
one request under the profiler, not a gain in tokens per second. The switch stays off here.

## On by default

**Verdict: kept.** `RL_QWEN4_VERIFY_CONC` is on unless it is set to 0, which gives the serial pass back. The rule was
written before the run: at least 0.60 ms per three-row pass in the profile, a geometric mean above +2.0 % over eight
requests, no answer different, no request of 160 tokens or more slower than -2 %.

**Profile.** 2026-12-26, 20:16, Apple M4 Max 48 GiB, macOS 27.3.1, 100 W charger, ISTA IQ3_S, on the code with the
growing state (`RL_QWEN4_GROW`, not set here) merged in. Five runs each, alternated, 300 tokens, every pass of three rows.

```bash
$GPU python3 passes_ab.py OUT A=RL_QWEN4_VERIFY_CONC=0 B=RL_QWEN4_VERIFY_CONC=1
```

| ms per pass | Wall, five runs | Median | against A | GPU busy, median | against A |
| --- | --- | --- | --- | --- | --- |
| A: serial encoder | 25.240 / 25.144 / 25.548 / 25.464 / 25.409 | 25.409 | | 24.702 | |
| B: experts side by side | 24.337 / 24.901 / 24.389 / 23.846 / 24.339 | 24.339 | -1.070 | 23.369 | -1.333 |

Plain decode before it gave 74.7 tok/s; the GPU clamp check said `verdict: full` before and after.

**Requests.** The same evening, 20:18 to 20:27, `redlite-qwen4-server` started as `redlite serve --qwen4 --native` starts it
(`--mtp --mtp-depth 2 --mtp-pmin1 0.7`), greedy, 400 tokens at most, context 32768. A discarded server, then three
alternated rounds. Clamp check `verdict: full` before and after.

```bash
$GPU python3 scripts/dev/qwen4_mtp_depth_bench.py "$MODEL" --ple "$PLE" --out OUT --ab RL_QWEN4_VERIFY_CONC
```

| Request | Generated | Off, tok/s | On, tok/s | Medians | Passes (of three tokens) | Single steps |
| --- | --- | --- | --- | --- | --- | --- |
| code | 400 | 96.2 / 96.8 / 96.0 | 99.5 / 98.2 / 99.6 | +3.4 % | 140 (96) | 34 |
| prose | 400 | 84.3 / 83.8 / 84.6 | 84.9 / 85.9 / 84.8 | +0.7 % | 148 (44) | 90 |
| code, thinking | 400 | 90.0 / 91.0 / 90.4 | 92.7 / 92.1 / 93.2 | +2.5 % | 147 (72) | 54 |
| Italian | 400 | 74.8 / 74.5 / 75.0 | 76.3 / 75.5 / 74.9 | +0.9 % | 149 (21) | 120 |
| agent turn, two files read, thinking | 28 | 86.9 / 86.6 / 88.8 | 91.8 / 88.5 / 88.9 | +2.3 % | 10 (7) | 2 |
| rewrite a file with type hints | 400 | 104.0 / 105.3 / 104.4 | 109.8 / 108.5 / 108.8 | +4.2 % | 133 (131) | 4 |
| JSON extraction | 167 | 102.4 / 102.6 / 104.8 | 106.6 / 107.7 / 106.0 | +3.9 % | 57 (53) | 1 |
| logic puzzle, thinking | 400 | 95.1 / 95.1 / 95.1 | 97.3 / 97.6 / 98.1 | +2.6 % | 140 (88) | 41 |

Geometric mean **+2.58 %**, no answer differs. The gain follows the share of three-token passes: 3.4 to 4.2 % where most
passes have three, under 1 % on prose and Italian. On Italian and on the agent turn's 28 tokens the ranges of the two
settings overlap. The figures are in `benchmarks/m4max-dev88-qwen4-verify-conc.json`.

**The test above 256 positions.** Up to 256 positions a row attends in one dispatch; above, or past the indexer's top-k, in
a split and a merge that reads what the split wrote. `conc_check` now also starts at position 250, once with every
position attended and once with 160 kept positions. In a scratch copy the barrier between split and merge was removed, one
place at a time:

| Barrier removed | from 12 (kept positions from 32 on) | from 250, every position | from 250, 160 kept |
| --- | --- | --- | --- |
| none | OK | OK | OK |
| over all positions | OK | **fails** | OK |
| over the kept positions | fails | OK | **fails** |

The first barrier was seen by no model-free check before; the second already was, by both calls from 12. From 250 with
160 kept positions the first pass of the first round differs from the serial one; the other failures show as `a GPU-routed
expert was not resident`, the next router having read garbage activations. One run each.

**Checks of the code before the flip,** each with `RL_QWEN4_VERIFY_CONC=1`, against single steps, every row and state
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

**Checks of the code after the flip,** no variable set, commit e5fd822, 2026-12-26, 22:20 to 23:54:

| Check | Result |
| --- | --- |
| `scripts/build_qwen4_metal.sh`: the suite as it is, on the older kernels with `RL_QWEN4_VERIFY_CONC=0`, and at `RL_QWEN4_GROW=8` | OK, three runs |
| `qwen4_metal_check.sh MODEL --long`, ISTA IQ3_S | exit 0. Verify at depth 1 and 2 over 60 ids and at depth 2 over 2545 (1272 passes, 2544 rows): 0 not bit-identical. `--mtp` and `--mtp --mtp-depth 2` write the text of the plain decode |
| `qwen4_server_check.py --mtp --mtp-depth 2` | `QWEN4 SERVER CHECK: YES` |
| `qwen4_server_check.py --state --mtp` | `QWEN4 STATE CHECK: YES` |
| `local_ci.sh` | `LOCAL CI: PASS` |
| `regress_m4.sh --quick`, Qwen3-Next IQ2_XXS (it shares `redmetal_topk.m`) | pass=57 fail=0 skip=1 |

## Scope boundary

- Implemented: the experts of a verify pass's rows side by side on a concurrent encoder, on by default;
  `RL_QWEN4_VERIFY_CONC=0` is the way back. The one-token step, the prefill and the MTP block's steps are as before.
  `--ab VAR[=V0,V1]` in `scripts/dev/qwen4_mtp_depth_bench.py`. For llama.cpp's part: nothing.
- Tested without a model: concurrent passes against serial ones bit for bit, in float32 and half K/V, with a growing state,
  across position 256 and past the indexer's top-k, and with four barriers removed, one at a time, to see the test fail.
- Bit-checked on the model: ISTA IQ3_S at three places up to position 2545, and UD-Q4_K_XL over 60 ids from position 0.
- Measured: the native pass and eight greedy requests with the switch off and on, on one Apple M4 Max 48 GiB, with ISTA
  IQ3_S only, on 2026-12-26. Nothing is claimed for another Mac, model file, sampled decoding or a long context: the
  longest prompt had 11,951 tokens and an answer of 28.
- Measured: llama.cpp's passes with two of its Metal switches, on the same Mac, one model file and two requests, on
  2026-12-26. The native runtime's 6.9 ms and 5.46 ms it is compared with are dev87's figures.
- Not measured: what a two-row pass gains by itself; tokens per second with `RL_QWEN4_GROW` set.
- Not varied: `GGML_METAL_GRAPH_OPTIMIZE_DISABLE`, llama.cpp's reordering of the graph.
- llama.cpp's timings are those of one session, not a benchmark of it: two of the settings are ones nobody would serve
  with.

## Entries for shared files

CHANGELOG:

- dev88: where llama.cpp's cheaper third draft token comes from, measured with its concurrent encoder and its fusion
  switched off, `docs/REDLITE_DEV88_VERIFY.md`.
- Qwen4 MTP: a pass of two or three tokens runs its rows' experts side by side (`RL_QWEN4_VERIFY_CONC=0` restores the old
  pass); bit-identical; +2.6 % on eight requests on the M4 Max 48 GiB (2026-12-26, ISTA IQ3_S; from +0.7 % on prose to
  +4.2 % on a file rewrite), `docs/REDLITE_DEV88_VERIFY.md`.
- `scripts/dev/qwen4_mtp_depth_bench.py --ab VAR[=V0,V1]` compares two values of one environment variable at the launcher's
  setting.

CLAUDE.md, in the command list:

- `RL_QWEN4_VERIFY_CONC=0 ...   # dev88 A/B: MTP verify passes on a serial encoder (default: concurrent, the rows' experts side by side; RL_QWEN4_VERIFY_GROUPS=0 keeps the encoder and overlaps nothing; docs/REDLITE_DEV88_VERIFY.md)`
- in the line of `qwen4_mtp_depth_bench.py`, after `[--bin DIR]`: `[--ab VAR[=V0,V1]]`, and at the end of its comment: `; dev88: --ab compares two values of one environment variable at the launcher's setting`

docs/FINDINGS.md and the README's "Measured performance": for the integrator, the native server's Qwen4 numbers with MTP
there are of the serial pass. New ones need their own run; the +2.6 % above is not to be multiplied into them.

docs/WHAT_DID_NOT_WORK.md, a row of the table:

| dev88 | Qwen4 MTP verify pass on a concurrent encoder with a barrier after every dispatch (`RL_QWEN4_VERIFY_CONC=1 RL_QWEN4_VERIFY_GROUPS=0`, the control of the experts side by side) | M4 Max 48 GiB, ISTA IQ3_S, three-row passes, 2026-12-26: 26.40 ms against 25.11 on the serial encoder, medians of ten | the encoder type with its barriers costs 0.4 to 1.3 ms per pass, unsteady (a repeat on the same day gave +0.42 ms), cause not looked for; it pays only where dispatches overlap (24.10 ms with the experts side by side) |
