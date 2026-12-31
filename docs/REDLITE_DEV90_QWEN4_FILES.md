# dev90: a Qwen4 file of our own, and Unsloth's UD-IQ3_XXS, against the recommended one

Can a better file than ISTA-DASLab's IQ3_S (16.61 GB) be put together for the native Qwen4 runtime, as was done for
Qwen3-Next? Closer to the full model, yes. Better at the agent tasks, not measurably. **ISTA IQ3_S stays the file Red
Lite recommends.** Record: `benchmarks/m4max-dev90-qwen4-files.json`.

## Scope boundary

- Measured on one Mac, an Apple M4 Max 48 GiB with macOS 27.3.1, on 2026-12-30. Nothing was run on 24 GiB.
- No code of Red Lite changed. The scripts that build and compare the files are not in the repository.
- The KL divergence comes from llama.cpp 3a4d304 on Metal, over small texts of our own. No public benchmark was run.
- The agent runs are three for UD-IQ3_XXS and two for our mix, against five of ISTA IQ3_S made two and three days
  earlier at another commit (`8c480c0` against `7110c6a`). They were not alternated, and between the two commits the
  worker behind `redlite delegate`, the evaluation script and the native server changed too.
- The speeds are one code prompt and one Italian prompt, two rounds each.

## The files

| name here | what it is | part 1 |
|---|---|---:|
| ISTA IQ3_S | ISTA-DASLab's GSQ-RCO build, the recommended file | 16.61 GB |
| H7 | our mix, below | 16.61 GB |
| UD-IQ3_XXS | Unsloth | 17.30 GB |
| UD-IQ3_S | Unsloth | 18.37 GB |
| ISTA Q3_K_XL | ISTA-DASLab's GSQ-RCO build | 18.77 GB |

All of them use the same n-gram table (Unsloth's part 2, 11.52 GB).

H7 takes every tensor from UD-IQ3_S except the experts of layers 0 to 39, which are ISTA IQ3_S's with two changes:
`gate` and `up` of layers 0 to 4 stay UD-IQ3_S's (IQ3_XXS, where ISTA's file goes below 3 bits), and `gate` and `up`
of layers 34 to 39 are ours, IQ4_XS from Unsloth's Q8_0 with an importance matrix.

It is public at the owner's word as
[alfodaniello/Qwen4-35B-A3B-RedLite-GGUF](https://huggingface.co/alfodaniello/Qwen4-35B-A3B-RedLite-GGUF), with the main
results on its page. `redlite download` does not know it; `redlite serve --qwen4 PATH --native` takes it by path.

## Distance from the full model

Mean KL divergence from Unsloth's Q8_0, chunks of 512 tokens, lower is closer. Every choice was made on `dev`. `test`
has other files and other agent sessions, `prose` is Italian and English.

| file | dev (67 chunks) | test, code and agents (101) | prose (51) |
|---|---:|---:|---:|
| ISTA IQ3_S | 0.257 | 0.113 | 0.118 |
| H7 | 0.207 | 0.089 | 0.095 |
| UD-IQ3_XXS | 0.185 | 0.081 | 0.080 |
| UD-IQ3_S | 0.179 | 0.069 | not run |
| ISTA Q3_K_XL | 0.202 | 0.084 | not run |

The files were compared chunk by chunk: the ratio is the geometric mean of one file's divergence over the other's.

- H7 against ISTA IQ3_S, the same size: 0.822 on `test` (closer in 90 of 101 chunks), 0.809 on prose (49 of 51).
- UD-IQ3_XXS against H7, 0.7 GB larger: 0.862 on `test` (77 of 101), 0.843 on prose (48 of 51).
- The means alone mislead. One early mix had a mean 5 % below UD-IQ3_S's and was closer in 34 chunks of 67.

The agent sessions in `test` were written by UD-Q4_K_XL, an Unsloth build of this model. Whether that favors Unsloth's
files was not checked. On the prose the order of the three files run there is the same.

## What the search showed

All on `dev`; ratios below 1 are closer to the full model.

- **An importance matrix made from code did not help.** Our own experts with ISTA IQ3_S's types, quantized with a
  matrix from code and agent sessions, with Unsloth's, and with the two merged: 0.994 and 0.988 against Unsloth's
  alone, 34 and 35 chunks of 67.
- **ISTA's learned IQ3_S experts are better than ours.** At the same types, our experts inside ISTA's file are at 1.37
  of it, and a whole file quantized by us at 1.40 to 1.42. Against Unsloth's IQ3_S and IQ3_XXS experts, ISTA's only
  tie: 0.987 inside UD-IQ3_S, 1.001 to 1.027 inside UD-IQ3_XXS.
- **Below 3 bits in the first layers costs.** Giving `gate` and `up` of layers 0 to 4 the 4-bit tensors of UD-Q4_K_XL
  gave 0.914. IQ3_XXS there is about as good (1.022 against the 4-bit version, which also differs in the embedding).
- **More bits for one group of five layers at a time change little.** With UD-Q4_K_XL's tensors (4 to 6 bits, from
  about 3) in ISTA IQ3_S: 0.950 to 1.028 for `gate` and `up` of the other layers, 0.970 to 1.005 for `down`.
- **These single steps did not predict the best file.** They said `gate` and `up` of the last layers, so H7 spends its
  bits there. UD-IQ3_XXS keeps `gate` and `up` at 3 bits and gives `down` of layers 8 to 31 four bits, and it is
  closer. The two files differ in more than that, so the cause is not isolated.
- **Most of H7's gain needs no tensor of ours.** Without the six layers we quantized, the same mix is 16.26 GB and at
  0.865 of ISTA IQ3_S; they bring it to 0.844 for 0.35 GB.
- **At 17.8 to 18.8 GB nothing of ours beats UD-IQ3_S by more than the noise between chunks:** nine mixes, 0.975 to
  1.210. ISTA Q3_K_XL is at 1.209.
- **At 17.29 GB three mixes on UD-IQ3_XXS's layout tie it, at 16.88 GB two lose** (1.113 and 1.092). The search
  stopped there.

## In the native runtime

`scripts/dev/qwen4_metal_check.sh` passes on H7 and on UD-IQ3_XXS (short prompts, prefill, the MTP verify pass at
depth 1 and 2, greedy answers equal to the CPU reference), without `--long`. With two drafts behind the launcher's
gate, greedy:

| file | code, tok/s | Italian, tok/s | code without drafts | peak footprint |
|---|---:|---:|---:|---:|
| ISTA IQ3_S | 95.7, 100.2 | 83.4, 83.4 | 75.8, 76.2 | 18.1 to 18.2 GiB |
| UD-IQ3_XXS | 101.6, 101.3 | 93.4, 93.3 | 75.8, 76.6 | 18.0 to 18.1 GiB |

Those are answers of 300 tokens. In another pair of rounds with 400, H7 gave 98.6 and 99.8 on code and 92.0 and 92.1
on Italian, ISTA IQ3_S 97.6 and 100.0, 82.6 and 83.4. Without drafts the two files of the table decode the code prompt
at the same speed. With drafts each file writes its own text and keeps other drafts, so the Italian gain is one text,
not a property of the file.

## The agent tasks

The ten `xhard` tasks graded by hidden tests, thinking `high`, `redlite delegate` through pi, native server:

| | ISTA IQ3_S, 5 runs | H7, 2 runs | UD-IQ3_XXS, 3 runs |
|---|---:|---:|---:|
| tasks passed of 10 | 8, 8, 10, 7, 9 | 8, 9 | 9, 8, 7 |
| mean | 8.4 | 8.5 | 8.0 |
| hidden tests of 360 | 341, 357, 360, 355, 358 | 357, 359 | 334, 358, 357 |
| minutes per run, mean | 54.6 | 62.7 | 59.6 |
| tokens written per run, mean | 208 K | 277 K | 256 K |
| GPU energy per run, mean | 87 kJ | 109 kJ | 99 kJ |

- **No measurable difference in tasks passed.** Half a task between the means is inside the spread of one file's runs.
- UD-IQ3_XXS had six failures over its three runs. Five missed one hidden test each; the sixth, `refactor_split` in
  run 1, was cut at 32768 tokens inside its thinking and passed 6 of 32.
- Both files wrote more than ISTA IQ3_S on average. With so few runs, on another day and with a changed worker, this
  is an observation.
- A KL divergence 29 % lower on code (32 % on prose) did not show in the tasks. That is why the recommended file did
  not change: ISTA IQ3_S is also smaller than UD-IQ3_XXS, and it is the file the runtime's long checks were made on.

## Not tried

Perplexity or KL divergence in Red Lite's own runtime (`redlite-qwen4` has no such command), a layout with 4-bit
`down` at 16.6 GB with every other tensor held fixed, UD-IQ3_S on the agent tasks, more runs.
