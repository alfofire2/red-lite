# dev88: the Qwen4 state grows with the context in use

Work of [REDLITE_DEV88_PLAN_C_MEMORY.md](REDLITE_DEV88_PLAN_C_MEMORY.md). Everything here was measured on one Apple M4 Max
48 GiB (macOS 27.3.1, build 26C91), on 2026-12-25 unless a line says 2026-12-26.

## Scope boundary

- **Implemented:** C0, `scripts/dev/metal_buffer_probe.m` and `scripts/dev/qwen4_ctx_mem.py`; C1, four memory fixes in
  `native/redmetal_qwen4.m` ("Four fixes" below); C2, a state that grows in steps of `RL_QWEN4_GROW` positions ("How the
  state grows"). **It is the default since 2026-12-26** (C2b, the integrator's decision), in steps of 16384 positions;
  `RL_QWEN4_GROW=0` gives the whole context at open, as before. Two of the plan's memory limits for a full context did not
  hold, and the step went on by default anyway ("Memory"). The state never shrinks while the model is loaded.
- **Tested without a model:** `python3 scripts/dev/qwen4_ctx_mem.py --selftest`; each of the four fixes in
  `redlite-qwen4-metal-test`, with K and V in float32 and in half; the growth, its failures included, in the same test.
- **Measured:** the probe (a 1024 MiB buffer three times, 256 and 2048 MiB once each, and one run from a warm baseline) and
  the memory runner on ISTA-DASLab IQ3_S at context 131072: one baseline run, two after the four fixes, and the runs of
  "Memory" and "Speed" below. These are field observations, with K and V in float32.
- **Checked on the real model** at the end of C2, for both packages: the parity checks against the CPU reference and the two
  server checks. Again on 2026-12-26 with the step as the default, plus a state that has grown and is unloaded and loaded
  again, and one prompt with K and V in half, Metal against Metal ("Checks").
- **Not covered:** one machine and one model file. Nothing here says anything about a Mac of 24 GiB.

## What a shared buffer costs

`metal_buffer_probe` allocates shared buffers, lets a kernel write them, copies them and releases them. MiB are the process
footprint minus the footprint before the first allocation. Build command: the first line of the source. Run:
`scripts/dev/gpu_job.sh ./metal_buffer_probe [MiB]`.

| Line (1024 MiB buffers) | Run 1 | Run 2 | Run 3 | Median |
|---|---:|---:|---:|---:|
| `alloc_mib` | 0 | 0 | 0 | 0 |
| `gpu16k_mib` | 1185 | 1185 | 1185 | 1185 |
| `gpu_all_mib` | 1185 | 1185 | 1185 | 1185 |
| `memcpy_fresh_ms` | 93.3 | 91.2 | 96.9 | 93.3 |
| `memcpy_fresh_mib` | 2210 | 2210 | 2210 | 2210 |
| `memcpy_again_ms` | 15.2 | 14.9 | 15.0 | 15.0 |
| `blit_fresh_ms` | 24.3 | 23.3 | 23.2 | 23.3 |
| `blit_fresh_mib` | 3234 | 3234 | 3234 | 3234 |
| `blit_again_ms` | 5.2 | 8.0 | 6.4 | 6.4 |
| `release_now_mib` | 2210 | 2210 | 2210 | 2210 |
| `release_100ms_mib` | 2210 | 2209 | 161 | 2209 |
| `release_1s_mib` | 161 | 161 | 161 | 161 |

`recommended_gib` is 37.4. The default math mode (`math_mode`) is **2, fast**.

Verdicts, by the plan's three rules:

1. **Copy in C2: a blit.** The median `blit_fresh_ms`, 23.3, is below half of the median `memcpy_fresh_ms` (46.7).
2. **A bound buffer is resident as a whole: yes.** A kernel that wrote 16 KiB made the whole 1024 MiB count
   (`gpu16k_mib` 1185, at least 900).
3. **A released buffer: by the letter of the rule, none of the three lines is small, which says to stop after C1. The
   buffers themselves are given back, late.** "Small" is at most 154 MiB and `release_1s_mib` is 161. Those 161 MiB are not
   part of the buffers: `gpu16k_mib` is already the buffer's size plus 161 before anything is released, and the same 161
   MiB stay at other sizes (one run each, below). The footprint "before the first allocation" is also before the first
   command buffer, and Metal keeps what that one brings. **Settled as "late"** by the integrator after the review of C0
   ("From a warm baseline", below): C2 goes on.

| Buffer size | `gpu16k_mib` | `release_now_mib` | `release_100ms_mib` | `release_1s_mib` | `memcpy_fresh_ms` | `blit_fresh_ms` |
|---:|---:|---:|---:|---:|---:|---:|
| 256 | 417 | 673 | 673 | 161 | 23.1 | 6.3 |
| 1024 (median of 3) | 1185 | 2210 | 2209 | 161 | 93.3 | 23.3 |
| 2048 | 2209 | 4258 | 4258 | 161 | 188.2 | 48.7 |

With the verdict "late", C2 reports the transient of a grow (`max_footprint_gib` less `requests[0].footprint_gib`) and C3's
budget counts the old buffers as still held during a grow. At `release_now_mib` one of the three buffers is already gone and
two are still counted.

**From a warm baseline.** The reviewer of C0 measured this one, on the same Mac and day: the same probe with one 16 KiB
buffer filled by the GPU before the baseline is read, 1024 MiB buffers, one run. The 161 MiB are gone from every line, so
they are what Metal keeps after a process's first command buffer and not part of the buffers, which are all given back
within 100 ms.

| Line | MiB |
|---|---:|
| `gpu16k_mib` | 1024 |
| `memcpy_fresh_mib` | 2049 |
| `blit_fresh_mib` | 3073 |
| `release_now_mib` | 2049 |
| `release_100ms_mib` | 0 |
| `release_1s_mib` | 0 |

## How memory is measured

`scripts/dev/qwen4_ctx_mem.py` starts `redlite-qwen4-server`, reads its footprint when idle, sends one needle prompt
(three passphrases hidden at 10, 50 and 90 % of C sources) and a second turn of 300 tokens, samples the footprint twice a
second, reads the kernel's lifetime maximum (`max_footprint_gib`) and kills the server above 31 GiB of footprint or 1 GiB
of swap growth. Limits of this track are judged on `max_footprint_gib`. The footprint does not count the mapped dense
weights (about 3 GiB, an estimate of [REDLITE_DEV87_CONTEXT.md](REDLITE_DEV87_CONTEXT.md)).

The prompt is made of the sources next to the needle script, so its length depends on the commit. The baseline uses those
of 23ffb92:

```bash
git archive 23ffb92 native redlite scripts/dev | tar -x -C needle-src
scripts/dev/gpu_job.sh python3 scripts/dev/qwen4_ctx_mem.py --model MODEL --ple TABLE \
    --needle needle-src/scripts/dev/needle_check.py --context 131072 --tokens 20000 --tag base --out DIR
```

MODEL is `Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf`, TABLE is `Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf`. The
server ran with `--cache-mib 18432 --mtp`, chunks of 2048, one draft.

| Baseline (tag `base`, one run) | Value |
|---|---:|
| Prompt tokens | 21579 |
| Passphrases found | 3 of 3 |
| Idle footprint | 17.757 GiB |
| Peak footprint (samples) | 26.203 GiB |
| Lifetime maximum (`max_footprint_gib`) | 26.203 GiB |
| Footprint after the second turn | 26.201 GiB |
| Peak system wired | 31.4 GiB |
| Swap before and after | 40.12 MiB, 40.12 MiB |

The lifetime maximum equals the sampled peak: loading the model has no short peak of its own above it. dev87 recorded
26.147 to 26.196 GiB for the peak of this setup.

## Four fixes

All in `native/redmetal_qwen4.m`, each with a test in `native/redlite_native_qwen4_metal_test.c` that failed before it. The
kernels and the state files are unchanged. `rl_qwen4_metal_stats` has four new fields for the tests: `kept_buffers`,
`mtp_kv_inflight`, `blk_score_bytes`, `attn_blocks`.

| What | Before | Now | Test, and its failure before the fix |
|---|---|---|---|
| Input of the MTP block (`mtp_in`) | a longer buffer took the place of the old one, which stayed allocated until the model was closed; a failed allocation lost the old one | the old one is released once the longer one is in place, and stays when there is none | `mtp_check`, the fill: `left 1 buffers behind` |
| `rl_qwen4_metal_to_cpu` | copied the state while up to two K/V steps of the MTP block could still be writing it | waits for them first | `mtp_check`, the copy: `2 before (want 2), 2 after` |
| Attention partials (`attn_ml`, `attn_acc`) | blocks of 32 positions over the whole context | the same up to a context of 131072, then no more than 4096 blocks (a 256th of a context above 1048576) | `sizes_check`: `context 262144: 8192 partial blocks, not 4096` |
| The indexer's block scores (`blk_score`) | a row over the whole context for every token of a chunk, made with the first chunk | none before the first pass past the indexer's top-k (position 2051), then rows up to the end of the pass, rounded up to 16384 positions | `long_check`, the prefix: `134316032 bytes of block scores before the top-k` |

At a context of 262144 the partials take about 64 MiB less (computed), and a prefill chunk past the top-k goes in groups of
455 tokens instead of 910, as it always did at 131072. `attn_blocks` is fixed when the model is opened and must not follow
the state's capacity later: with too few blocks the prefill picks other kernels, and the outputs change.

**When the attention partials or the prefill's group size are touched**, run
`RL_QWEN4_LONG_TEST=262100 .deps/redmetal/redlite-qwen4-metal-test` too: the default suite runs its long context below
131072, so it cannot notice a wrong group size above it (found by the review of C1 with a mistake put in on purpose).

Checks without a model (2026-12-25): apart from the counters of the added steps and the new test's own line, the output of
`redlite-qwen4-metal-test` is the same line for line as before the fixes, worst differences included. With
`RL_QWEN4_LONG_TEST=262100`, where the grouping changes, the lines of the long context test are the same too.
`scripts/dev/local_ci.sh` printed `LOCAL CI: PASS`.

Memory, with the command of "How memory is measured" and the tags `c1` and `c1b`:

| Context 131072, 21579-token prompt | Before (`base`) | After (`c1`) | After (`c1b`) |
|---|---:|---:|---:|
| Idle footprint | 17.757 GiB | 17.758 GiB | 17.757 GiB |
| Peak footprint (samples) | 26.203 GiB | 26.015 GiB | 26.015 GiB |
| Lifetime maximum | 26.203 GiB | 26.015 GiB | 26.015 GiB |
| Footprint after the second turn | 26.201 GiB | 26.013 GiB | 26.012 GiB |

The computed gain is 0.1875 GiB: the scores of 2048 tokens over 32768 positions take 64 MiB, over 131072 they took 256.
That is 26.016 GiB from this baseline (the plan's 25.96 started from dev87's 26.147). The gain shrinks as the conversation
grows, and is nothing once a full chunk ends past position 114688. The answer and the 300-token second turn are the same
text in all three runs. The Mac slept for 16 minutes in the middle of run `c1`, so its times mean nothing; `c1b` repeats
it on an awake Mac.

## How the state grows

The four buffers of every attention layer and of the MTP block (K rows, V rows, the indexer's raw keys, its pooled blocks)
have room for a number of positions, the capacity, instead of the whole context. `q4m_grow` in `native/redmetal_qwen4.m`
raises it. `RL_QWEN4_GROW=N` is the step in positions. Unset it is 16384, the step measured below; 0 gives the whole context
at open, as before. C2 left the default at 0; the integrator turned the step on on 2026-12-26 (C2b), after the speed pairs
of that day ("Speed").

- **Size.** The capacity is what a pass needs rounded up to a multiple of the step, at most the context. Each buffer keeps
  the formula it had, with the capacity in place of the context, and its spare rows (32 on K and V, 33 on the pooled
  blocks), which kernels read.
- **Order.** First the K/V steps of the MTP block still in flight are waited for. Then, one buffer at a time: the longer
  buffer is made, the whole old one is copied into it by a blit on the GPU, it takes the old one's place, the old one is
  released. The whole buffer is copied because the MTP block writes at and after the trunk's position.
- **The MTP block.** Its rows are copied only once the block has run or a state with its rows was loaded. Before that they
  hold nothing, and copying zeros would make them resident: up to 0.58 GiB at 131072 in a server without `--mtp`.
- **Where.** At open (one step), before a pass that ends past the capacity, before a stored state is read, and in
  `rl_qwen4_metal_reserve`, which makes room ahead of time. No kernel, offset or state file changed.
- **A failure** returns `attention cache allocation failed (N positions)` and leaves the session as it was, at its old
  capacity and position. Buffers already replaced stay longer, and the next grow skips them. What the server does with it is
  unchanged: the request ends with an error, and a stored state whose load fails is deleted.
  A copy that fails adds its reason after that text (`...: copy: REASON`); no test reaches that branch.

`RL_QWEN4_GROW_LOG=1` prints one line per grow. For tests, `RL_QWEN4_GROW_MAX=N` refuses a grow past N positions and
`RL_QWEN4_GROW_FAIL=K` makes the K-th buffer of a grow fail. `rl_qwen4_metal_stats` has `state_positions`, `state_grows`,
`state_bytes` and `state_copied`.

## Checks

Without a model:

| Command | Last line, or what it shows |
|---|---|
| `scripts/build_qwen4_metal.sh` | `Built .../redlite-qwen4-metal-test`, three runs, the third with `RL_QWEN4_GROW=8` |
| `scripts/dev/local_ci.sh` | `LOCAL CI: PASS`; `Metal state growth test ... OK` and `Metal state growth failure test: OK` 12 times each |

`grow_check` makes the same calls with the whole context from the start and with a step of 8 in a context of 45: chunks, MTP
fills, steps, verify passes that straddle a grow, a rewind past three grows, a state saved and loaded after a restart, the last
position. All 54 rows of logits and the saved state are the same bits. `grow_fail_check` makes a grow fail before it starts
and at its first, third and sixth buffer. It also loads a stored state: one with a wrong `with_mtp` and one a byte short are
refused and grow nothing, and a good one whose grow fails is refused with the session still usable. The third run of the suite prints the same lines as the first, worst differences
included.

Two mistakes put in on purpose, to see that the test finds them:

| Mistake | The test says |
|---|---|
| Copy only the rows below the trunk's position | `logits row 3 of 54 differs from the session with the whole context` (the MTP block's first draft) |
| Do not wait for the MTP block's steps | `MTP K/V steps in flight around the reserve: 2, 2 at step 0 (want 2, 2), 2, 2 at step 8 (want 2, 0)` |

On the real model (ISTA IQ3_S, M4 Max 48 GiB, 2026-12-25), with small steps, because these conversations never pass 16384
positions. With `RL_QWEN4_GROW` set, the two scripts fail when nothing grew:

| Command | Last line |
|---|---|
| `RL_QWEN4_GROW=1024 scripts/dev/qwen4_metal_check.sh MODEL --long` | `qwen4.state_grow: OK (3 grows at RL_QWEN4_GROW=1024)`, exit 0, every line `OK` (8 grows, see below) |
| `RL_QWEN4_GROW=128 qwen4_server_check.py MODEL --ple TABLE --mtp --mtp-depth 2` | `PASS  state grow`, `QWEN4 SERVER CHECK: YES (--mtp --mtp-depth 2)` |
| `RL_QWEN4_GROW=1024 qwen4_server_check.py MODEL --ple TABLE --state --mtp` | `PASS  the state grew 12 times at RL_QWEN4_GROW=1024`, `QWEN4 STATE CHECK: YES (--mtp --mtp-depth 1)` |

The first run's logs hold 8 grows, two in each of the four runs over 2545 ids, as computed. The script counted 3: the line of
a grow goes to the same file as the buffered standard output and can start in the middle of another line. The count no longer
asks for it at the start of a line; with that change the script ran again without `--long` and with a step of 16
(`qwen4.state_grow: OK (19 grows at RL_QWEN4_GROW=16)`, exit 0, every line `OK`).

The stored states are the same too. Three servers with `--state-dir` wrote the state of the 21,579-token prompt at 21,504
tokens, 1,186,549,936 bytes each: two with `RL_QWEN4_GROW=0`, one with 16384. `cmp` finds no difference between
the first two (the control) nor between the first and the third.

**Again on the branch as merged** (the integrator, M4 Max 48 GiB, 2026-12-25; pass or fail only, no time is read from
them). The server is the one built after the merge of `main` at 712f194; the Metal files are unchanged by that merge.

| Run | Result |
|---|---|
| `RL_QWEN4_LONG_TEST=262100 redlite-qwen4-metal-test` | exit 0 |
| `qwen4_metal_check.sh MODEL`, cache 18432 MiB, without `--long` | exit 0, every `qwen4.` line `OK` |
| the same with `RL_QWEN4_GROW=16` | exit 0, `qwen4.state_grow: OK (19 grows at RL_QWEN4_GROW=16)` |
| `RL_QWEN4_GROW=128 qwen4_server_check.py MODEL --ple TABLE --mtp` | `PASS  state grow`, `QWEN4 SERVER CHECK: YES (--mtp --mtp-depth 1)` |
| `RL_QWEN4_GROW=1024 qwen4_server_check.py MODEL --ple TABLE --state --mtp` | `PASS  the state grew 12 times`, `QWEN4 STATE CHECK: YES (--mtp --mtp-depth 1)` |

**With the step as the default** (C2b, 2026-12-26, M4 Max 48 GiB, ISTA IQ3_S, both tools built after the change; pass or
fail only). Without a model, `scripts/build_qwen4_metal.sh` passed at the new default and with `RL_QWEN4_GROW=8`, no test
edited, and `scripts/dev/local_ci.sh` printed `LOCAL CI: PASS`. On the real model, `QWEN4_CHECK` standing for
`REDLITE_QWEN4_PLE=TABLE REDLITE_QWEN4_CACHE_MIB=18432 scripts/dev/qwen4_metal_check.sh MODEL --long`:

| | Command | Result |
|---|---|---|
| 1 | `RL_QWEN4_GROW=1024 QWEN4_CHECK` | exit 0, every `qwen4.` line `OK`, `qwen4.state_grow: OK (8 grows at RL_QWEN4_GROW=1024)` |
| 2 | `QWEN4_CHECK`, the default step | exit 0, every `qwen4.` line `OK` (2551 positions: nothing grows) |
| 3 | `RL_QWEN4_GROW=128 qwen4_server_check.py MODEL --ple TABLE --mtp --mtp-depth 2 --mtp-pmin1 0.7` | `PASS  state grow`, `QWEN4 SERVER CHECK: YES (--mtp --mtp-depth 2 --mtp-pmin1 0.7)` |
| 4 | `RL_QWEN4_GROW=1024 qwen4_server_check.py MODEL --ple TABLE --state --mtp` | `PASS  the state grew 12 times at RL_QWEN4_GROW=1024`, `QWEN4 STATE CHECK: YES (--mtp --mtp-depth 1)` |
| 5 | `RL_QWEN4_GROW=128 qwen4_server_check.py MODEL --ple TABLE --unload --mtp --mtp-depth 2 --mtp-pmin1 0.7` | `QWEN4 UNLOAD CHECK: YES (--mtp --mtp-depth 2 --mtp-pmin1 0.7)` |
| 6 | `redlite-qwen4 generate MODEL ... --metal --kv f16 --batch 512 --mtp --max-tokens 120 --context 8192`, a prompt of 2769 tokens, `RL_QWEN4_GROW=0` against 1024 | the same 274 bytes on standard output, 2 grows in the second run |

Run 5 prints no count of the grows. They follow from the positions: the second turn after each reload ends at 136, past the
first step of 128. Run 6 compares Metal with Metal: K and V in half are not parity-exact against the CPU reference.

## Memory

The runner of "How memory is measured", ISTA IQ3_S, context 131072, `--cache-mib 18432`, chunks of 2048, M4 Max 48 GiB,
2026-12-25. "Maximum" is the kernel's lifetime maximum (`max_footprint_gib`), "after" the footprint after the second turn.

A prompt of 21,579 tokens with `--mtp`, three runs of each, alternated:

| | Whole context (`RL_QWEN4_GROW=0`) | Step 16384 | Limit |
|---|---:|---:|---:|
| Idle | 17.757 GiB | 17.757 GiB | |
| Maximum, median (lowest to highest) | 26.015 GiB (26.015 to 26.016) | **21.246 GiB** (21.245 to 21.247) | 21.5 |
| After | 26.013 GiB | 21.244 GiB | |

The answer and the 300-token second turn are the same text in all six runs. The second series ("Speed") gave the same maxima
to 1 MiB (medians 26.016 and 21.246 GiB) and the same texts. So did the six pairs of 2026-12-26: 26.013 to 26.016 GiB
and 21.245 to 21.246.

A prompt of 128,421 tokens, one run each, the three passphrases found and the same texts in all three (the whole context with
`--mtp` was not run at this length that day, see "The decision" below; dev87 measured 26.15 GiB before the four fixes):

| | Maximum | After | Limit on the maximum |
|---|---:|---:|---:|
| `--mtp`, step 16384 | **26.468 GiB** | 26.207 GiB | 26.4: **missed by 0.07** |
| without `--mtp`, whole context | 25.316 GiB | 25.314 GiB | |
| without `--mtp`, step 16384 | **25.639 GiB** | 25.312 GiB | 25.416 (0.1 above the line before): **missed by 0.22** |

**Why the limits of a full context were missed.** After the grow the footprint is the same as with the whole context, and
the MTP block's rows were not made resident in the server without `--mtp` (its first grow copied 741 MiB, with `--mtp`
816). What passes the limits is the moment of the last grow, from 114688 to 131072 positions. A K or V buffer of 114688
positions is 224 MiB, and it is still there while its successor of 256 MiB is filled. When the last V buffer is copied,
only about 10 MiB of that layer have not grown yet, so a grow one buffer at a time has to pass its own end size by about
0.21 GiB (computed). Measured: 0.33 without `--mtp`, 0.26 with it. The rest fits the late release of the probe above: the K
buffer replaced just before can still be counted. The plan put this transient at 256 MiB, but its limit of 0.1 GiB leaves
no room for it.

**The decision.** By the plan's rule the default of C2 was 0. On 2026-12-26 the integrator turned the step on by default,
with these limits missed: about 0.3 GiB more for a moment, at the last grow of a full context, is accepted for 4.77 GiB
less at 21,579 tokens. The same day the full context ran again with `--mtp`, now with the cell C2 had not measured (one run
each, 128,421 tokens, the three passphrases found, the same texts in both and in C2's three runs):

| 128,421 tokens, `--mtp` | Date | Maximum | After |
|---|---|---:|---:|
| Whole context (`RL_QWEN4_GROW=0`) | 2026-12-26 | 26.208 GiB | 26.205 GiB |
| Step 16384, the default | 2026-12-26 | 26.395 GiB | 26.205 GiB |
| Step 16384 | 2026-12-25 | 26.468 GiB | 26.207 GiB |

So the default costs 0.19 GiB above the whole context in this pair, and 0.26 with the run of the day before. The new run
is 0.005 GiB under the limit of 26.4 that the other one missed. One run on each side of a limit does not meet it: it stays
missed. The spread fits the late release of the old buffers. A run of the 21,579-token prompt at the default, nothing set
but `RL_QWEN4_GROW_LOG=1`, had a maximum of 21.245 GiB and the texts of the pairs.

## The pause of a grow

A grow stops the request it happens in for as long as it copies. The lines of `RL_QWEN4_GROW_LOG=1`:

| Run | Grows | Copied | Time |
|---|---:|---:|---:|
| 21,579 tokens, `--mtp`, second series, three runs | 1 | 816 MiB | 46.8, 47.1, 47.5 ms |
| 21,579 tokens, `--mtp`, first series, three runs | 1 | 816 MiB | 98.9, 140.2, 212.3 ms |
| 128,421 tokens, `--mtp`, one run | 7 | 22,806 MiB | 2.27 s in all, from 95 to 803 ms each |
| 128,421 tokens, without `--mtp`, one run | 7 | 20,727 MiB | 1.45 s in all, from 57 to 485 ms each |

All but the first of these lines were measured while the Mac was slow: from 12:28 to 16:50 it decoded without drafts at
24 to 39 tok/s, where 70 to 75 is its normal state. In the first series one configuration read the same prompt at 131 to 320 tok/s, so
nothing about speed can be read from it.

On the healthy machine (2026-12-26, `verdict: full` before and after, step 16384 as the default, one run each):

| Run | Grows | Copied | Time |
|---|---:|---:|---:|
| 21,579 tokens, `--mtp` | 1 | 816 MiB | 50.8 ms |
| 128,421 tokens, `--mtp` | 7 | 22,806 MiB | 1.35 s in all: 66.7, 101.5, 131.2, 157.8, 170.9, 212.8 and 505.0 ms |

The seven grows copy 816, 1630, 2444, 3258, 4072, 4886 and 5700 MiB. The last one, to the full context, is the longest pause.

## Speed

**2026-12-26, the pairs that count.** After a restart of the Mac the integrator repeated the pairs with the GPU checked
before and after each series (`redlite-gpu-clamp 10`): the baseline command of "How memory is measured", context 131072,
21,579 tokens, `--mtp`, ISTA IQ3_S, M4 Max 48 GiB, the server of the main checkout (`main` at 19916b5). Each series is a discarded run
and three alternated pairs, `RL_QWEN4_GROW=0` against 16384. The texts are the same in all twelve runs.

| Median of three (lowest to highest) | Whole context | Step 16384 | |
|---|---:|---:|---:|
| First series, 10:19 to 10:22: prefill | 939.3 tok/s (878.0 to 983.2) | 981.7 tok/s (900.7 to 996.3) | +4.5 % |
| First series: decode of the second turn, 300 tokens | 85.9 tok/s (85.2 to 86.8) | 85.6 tok/s (84.7 to 87.3) | -0.3 % |
| Second series, 10:40 to 10:43: prefill | 979.6 tok/s (895.1 to 1001.2) | 1007.7 tok/s (962.1 to 1011.0) | +2.9 % |
| Second series: decode of the second turn | 84.1 tok/s (83.4 to 85.5) | 83.4 tok/s (83.2 to 85.4) | -0.8 % |

| GPU check | First series | Second series |
|---|---|---|
| Before | `verdict: full`, 11.68 ms per buffer | `verdict: full`, 11.65 ms per buffer |
| After | `verdict: full`, 11.66 ms per buffer | `verdict: full`, 11.71 ms per buffer |

**The speed rule holds in both series:** no median of the growing state is more than 2 % below the one of the whole
context. The first series started sixteen minutes after the boot and ran while the prefill was still rising from run to
run; in the second it rose too. In each pair the growing run came second, so the higher prefill medians of the growing
state are not a gain. The maximum was 26.013 to 26.016 GiB with the whole context and 21.245 to 21.246 with the step.

**2026-12-25, taken on the held-back GPU** (see the end of this section), kept as a record.
The second series, at 17:01: a discarded run, then three pairs, alternated. Same prompt, same texts.

| Median of three (lowest to highest) | Whole context | Step 16384 | |
|---|---:|---:|---:|
| Prefill of 21,579 tokens | 454.3 tok/s (443.5 to 458.1) | 462.6 tok/s (425.2 to 463.5) | +1.8 % |
| Decode of the second turn, 300 tokens | 48.2 tok/s (47.6 to 48.8) | 48.7 tok/s (48.5 to 48.8) | +1.0 % |

No difference was seen between the whole context and the growing state, on a slowed machine. **The speed rule (no more
than 2 % below) was not settled by this series:** a plain decode gave 76.4 tok/s right before the series and 20.8 right
after it, and the runs are steady but well below run `c1b` of the same morning (768 and 73.5 tok/s). The pairs of 2026-12-26 above settle it.

What was seen after the runs ended (M4 Max 48 GiB, 2026-12-25): from a full wake at 12:27 the GPU of this Mac stayed in
its lowest performance states during decode (P1 to P4 of 15, 3.4 to 7.6 W where normal decode draws about 38 to 40 W; a
token's command buffer took 44.7 ms of GPU time instead of about 12), with the die at 41 C, no thermal pressure reported,
low power mode off and the CPU at full speed; plain decode read 20 to 45 tok/s instead of about 74. The cause, not known
that day, was macOS's thermal manager, which held the GPU back until a restart on 2026-12-26. So every time on this page
taken between 12:28 and the evening of 2026-12-25 is a time on a held-back GPU; the footprints (GiB) and the bit-identity results are not affected.

## Entries for shared files

For the integrator. Each sentence that calls the growing state opt-in is quoted with its new wording.

**`CHANGELOG.md`**, "Memory (dev88)": the entry "**A state that grows, opt-in:** ..." becomes:

> - **A state that grows with the context in use, on by default:** `redlite-qwen4-server` and `redlite-qwen4 ... --metal`
>   take memory in steps of 16384 positions (`RL_QWEN4_GROW=N`; `RL_QWEN4_GROW=0` is the whole context at open, as
>   before). A 21,579-token prompt peaks at 21.25 GiB instead of 26.02, outputs bit-identical. No loss of speed above the
>   2 % allowed, in two series of three alternated pairs (2026-12-26). A full context peaks 0.2 to 0.3 GiB higher for a
>   moment, while the state grows for the last time: two of the plan's limits were missed, and the step is the default
>   anyway.

The paragraph's first sentence says "on 2026-12-25": now "on 2026-12-25 and 2026-12-26".

**`CLAUDE.md`**, the command list, the line "`RL_QWEN4_GROW=0|N ...   # dev88 opt-in: ...`" becomes:

```
RL_QWEN4_GROW=0|N ...   # dev88 A/B: the Qwen4 Metal state for the whole context at open (0) / grown in steps of N positions (default 16384, bit-identical; docs/REDLITE_DEV88_MEMORY.md); RL_QWEN4_GROW_LOG=1 prints each grow, RL_QWEN4_GROW_MAX=N and RL_QWEN4_GROW_FAIL=K make one fail (tests); nothing grows before 16384 positions at the default: with a small N qwen4_metal_check.sh --long (1024) and qwen4_server_check.py (128, --state 1024) fail unless the state grew
```

**`docs/FINDINGS.md`**, section 12:

| Now | New wording |
|---|---|
| "**A state that grows with the conversation** (`RL_QWEN4_GROW=16384` in the server's environment) brings it to 21.2 GiB, median of three, with the same texts." | "**A state that grows with the conversation**, the default since 2026-12-26, brings it to 21.2 GiB, median of three, with the same texts. `RL_QWEN4_GROW=0` in the server's environment gives the whole context at open." |
| "**It is opt-in, for two reasons.** With the context nearly full (128,421 tokens) it saves nothing and peaks higher, because old and new buffers exist together during the last step: 25.64 GiB against 25.32 without drafts, one run each. With one draft it reached 26.47 GiB, above the limit of 26.4 set before the work. And its cost in speed is not settled." | "**It saves nothing on a full context.** With 128,421 tokens it peaks higher for a moment, because old and new buffers exist together during the last step: 25.64 GiB against 25.32 without drafts, 26.395 and 26.468 (two runs) against 26.208 with one draft. That missed the limits set before the work, and it is the default anyway. Speed: in two series of three alternated pairs (2026-12-26, 21,579 tokens) the medians were 2.9 and 4.5 % higher for the prefill, which is order and not a gain, and 0.3 and 0.8 % lower for the decode." |
| "**Because the GPU was held back:** the speed cost of the growing state (three pairs showed no difference, but on the slowed Mac, so they do not count), five xhard runs per engine, and ... Neither of the last two was started." | Drop the growing state from the list: it was measured on 2026-12-26. |
| The table row "a Qwen4 state that grows with the context, as the default (dev88) ... opt-in until its speed is measured (section 12)" | Remove the row from the table of what was not kept, or end it with "the default since 2026-12-26 with that cost accepted (section 12)". |

**`README.md`**, "Measured performance": "After 0.11.0 a 21.6K-token prompt peaks at 26.0 GiB (median of three, 2026-12-25), or 21.2
with the opt-in `RL_QWEN4_GROW=16384`, whose speed is not settled (`docs/REDLITE_DEV88_MEMORY.md`)." becomes "After 0.11.0 a
21.6K-token prompt peaks at 21.2 GiB (median of three, 2026-12-25), because the state now grows with the context in use; it was
26.0 with the whole context from the start, which `RL_QWEN4_GROW=0` still gives (`docs/REDLITE_DEV88_MEMORY.md`)."

**`docs/ROADMAP.md`**, "Next", item 2: "A state that grows with the used context is built and opt-in ... Whether it becomes the
default is open: ..." becomes "A state that grows with the used context is the default since 2026-12-26 (dev88): 4.77 GiB less
at 21,579 tokens, 0.2 to 0.3 GiB more for a moment at the peak of a full context
([REDLITE_DEV88_MEMORY.md](REDLITE_DEV88_MEMORY.md), "Memory")."

**`docs/README.md`**, the row of this page: "(opt-in) and why it is not the default" becomes "(the default) and what it costs on a
full context".

**`docs/WHAT_DID_NOT_WORK.md`**, "A growing Qwen4 state as the default (dev88): two memory limits of a full context missed."
stays: the limits stay missed. In it "(`RL_QWEN4_GROW=16384`, opt-in)" becomes "(`RL_QWEN4_GROW`, steps of 16384)", and
it ends with: "The integrator made it the default on 2026-12-26 with that cost accepted. That day one more run with `--mtp`
peaked at 26.395 GiB, 0.187 above the whole context (26.208): a single run just under the limit, which does not undo the
miss."

**`benchmarks/charts.json`**, `qwen4_context_memory`: in `note`, "Whole context: the default. Growing: opt-in, RL_QWEN4_GROW=16384."
becomes "Growing: the default since 2026-12-26. Whole context: RL_QWEN4_GROW=0." and "the long prompt with a draft has no
whole-context run" is no longer true: a bar "128,421 tokens, one draft" can be added with 26.208 and 26.395. Then run
`scripts/dev/make_charts.py`.

**`benchmarks/m4max-dev88-qwen4-memory.json`**: in `note`, "No speed is recorded here" is no longer true once the pairs are in.
Two runs to add to `context_state.runs`, both `prompt_tokens` 128421, `mtp` true, `runs` 1, `date` "2026-12-26",
`idle_gib` 17.757: the whole context (`maximum_gib` 26.208, `after_second_turn_gib` 26.205) and the step 16384 as the default
(26.395, 26.205). And a new object `growing_state_speed` with `date` "2026-12-26", `command` (the baseline one), `rule` ("no median more than
2 % below the whole context"), `gpu_check` ("redlite-gpu-clamp 10: verdict full before and after each series") and `series`, two
objects with these fields, each list in the order of the runs (whole and growing alternated, whole first):

| Field | First series, 10:19 | Second series, 10:40 |
|---|---|---|
| `whole_prefill_tok_s` | 878.0, 939.3, 983.2 | 895.1, 979.6, 1001.2 |
| `growing_prefill_tok_s` | 900.7, 996.3, 981.7 | 962.1, 1007.7, 1011.0 |
| `whole_decode_tok_s` | 86.8, 85.2, 85.9 | 84.1, 83.4, 85.5 |
| `growing_decode_tok_s` | 85.6, 84.7, 87.3 | 83.2, 83.4, 85.4 |
| `whole_maximum_gib` | 26.015, 26.015, 26.016 | 26.015, 26.015, 26.013 |
| `growing_maximum_gib` | 21.246, 21.245, 21.246 | 21.245, 21.246, 21.245 |
| `gpu_ms_per_buffer` (before, after) | 11.68, 11.66 | 11.65, 11.71 |
