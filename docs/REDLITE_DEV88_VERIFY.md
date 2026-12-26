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

## Scope boundary

- Implemented: nothing. No file of the runtime changed.
- Tested without a model: nothing.
- Measured: llama.cpp's passes with two of its Metal switches, on one Apple M4 Max 48 GiB, one model file and two
  requests, on 2026-12-26. Nothing is claimed for another Mac, model file or context length.
- Not measured here: the native runtime's 6.9 ms and 5.46 ms are dev87's figures. Of the native server only the plain
  step was run again.
- Not varied: `GGML_METAL_GRAPH_OPTIMIZE_DISABLE`, llama.cpp's reordering of the graph.
- These are timings of one session, not a benchmark of llama.cpp: two of the settings are ones nobody would serve with.

## Entries for shared files

CHANGELOG:

- dev88: where llama.cpp's cheaper third draft token comes from, measured with its concurrent encoder and its fusion
  switched off, `docs/REDLITE_DEV88_VERIFY.md`.
