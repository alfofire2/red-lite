# Field validation — Apple M4 Pro / 24 GiB

Date: 2026-09-02

Red Lite now has both an interactive field observation and a controlled context-depth sweep on its primary target class.

## Hardware / model

- Apple M4 Pro
- 24 GiB unified memory
- 8 performance CPU cores detected
- Qwen3-Next-80B-A3B-Instruct
- Bartowski IQ2_XXS GGUF
- actual local file size: 17.97 GiB
- llama.cpp Metal backend
- batch / ubatch: 256 / 128
- K/V cache types: q8_0 / q8_0

Metal reported:

- `MTLGPUFamilyApple9`
- simdgroup matrix multiplication enabled
- residency sets enabled
- shared buffers enabled
- recommended maximum working set: 21474.84 MB, which is 20480 MiB. That equals a GPU limit of 20 GiB, above the
  17.76 GiB default measured on this Mac later (dev51, 2026-10-03), so the limit was very likely raised that day.
  Derived from the record: nothing written that day states the limit, and the record does not say which of that day's
  runs printed it
- Tensor API disabled on M4 Pro (expected for pre-M5 hardware in this llama.cpp build)

## Interactive observation

Interactive inference completed successfully at 2K context. Observed timings during the session were approximately:

- prompt processing: 36.7–87.5 tokens/s
- generation: 30.7–40.7 tokens/s

These interactive figures are not a controlled benchmark because prompt lengths, cache state and sampling differed between turns.

## Controlled sweep

Command:

```bash
redlite sweep models/Qwen_Qwen3-Next-80B-A3B-Instruct-IQ2_XXS.gguf \
  --contexts 2048,4096,8192 \
  --prompt-tokens 256 \
  --gen-tokens 128 \
  --max-swap-delta 0.5 \
  --output benchmarks/m4pro-24gb.json
```

Observed results:

| Context | Policy status | Estimated headroom | Prompt tok/s | Generation tok/s | Swap delta |
|---:|---|---:|---:|---:|---:|
| 2048 | CRITICAL | +0.61 GiB | 258.8 | 38.0 | +0.17 GiB |
| 4096 | CRITICAL | +0.50 GiB | 247.2 | 36.4 | +0.02 GiB |
| 8192 | CRITICAL | +0.28 GiB | 236.7 | 36.9 | +0.01 GiB |

All three context depths completed. About 16.6 GiB of swap was already in use when the sweep began, and it grew by
about 0.17, 0.02 and 0.01 GiB at 2K, 4K and 8K, all under the sweep's own limit of 0.5 GiB.

**Correction of 2026-12-27.** This page used to say that no swap growth was observed. That was a reading error:

- **What happened:** macOS prints `vm.swapusage` in the user's locale. The launcher of that day read `16961,xxM`, with
  a decimal comma, as 16961 bytes.
- **What the record holds:** every swap value in `benchmarks/m4pro-24gb.json`, times 2^30, is a whole number: 16961
  and 17136 before and after 2K, 17136 and 17155 for 4K, 17155 and 17165 for 8K. Read as MiB they are the swap in use,
  with the decimals lost, so each growth (175, 19 and 10 MiB) is right to about 1 MiB.
- **How sure it is:** it is an inference from the record. It cannot be measured again, because that Mac is gone.
- **Not known:** how much of the swap belonged to the model run and how much to other programs.

The result is notable because generation throughput stayed essentially flat from 4K to 8K while prompt throughput declined gradually. The policy still labels all three depths `CRITICAL` because its estimated resident margin is below 1 GiB; observed success does not turn a narrow memory margin into a generally safe one.

## Recommended presets for this exact field profile

- **2K, conservative:** largest estimated margin; useful when other applications must remain open.
- **4K, default:** field-validated and preserves more margin than 8K.
- **8K, experimental:** completed with about 0.01 GiB of swap growth, but estimated headroom is only 0.28 GiB. Longer
  sessions and repeated runs are still needed before promoting it to the default.

Red Lite 0.2.1 therefore changes the automatic default to 4096 only for the observed Apple M4 Pro / 24 GiB / ~18 GiB resident profile. Other unvalidated 24 GiB machines remain on the conservative 2K default.

## Planner status model

| Headroom | Status | Meaning |
|---:|---|---|
| >= 2 GiB | SAFE | comfortable policy margin |
| 1–2 GiB | TIGHT | usable, monitor pressure |
| 0–1 GiB | CRITICAL | resident fit with little estimated margin |
| < 0 GiB | UNSAFE | reject resident mode |

The controlled sweep is also stored in `benchmarks/m4pro-24gb-sweep-2026-09-02.json` and summarized in `configs/mac-m4pro-24gb-observed.json`.
