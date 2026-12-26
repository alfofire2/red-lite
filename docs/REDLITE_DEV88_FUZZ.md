# dev88: a fuzz of the server core

`redlite-server-fuzz` (`native/redlite_native_server_fuzz.c`) feeds the HTTP server core of both native servers with
inputs made to break it and checks what the core promises about each one. It needs no model, no GPU and no network, and
it uses the core's public header only. `make sanitize` runs it under AddressSanitizer and UndefinedBehaviorSanitizer,
`make native` runs it plain (`scripts/build_server.sh`), both with 2,000 iterations.

```bash
.deps/redmetal/redlite-server-fuzz                                         # every stage, 2000 iterations
.deps/redmetal/redlite-server-fuzz --stage parse --iterations 1000000 --seed 7
.deps/redmetal/redlite-server-fuzz --stage parse --replay FILE             # one input again
```

The same seed and count give the same cases, and each stage starts from the seed, so a stage run alone sees what it
sees in a full run. A failure prints what was violated and the path of a file with the input
(`$TMPDIR/redlite_server_fuzz_fail_PID.bin`) and exits 1; a case without an answer in 60 s exits 3; a sanitizer report
that aborts also leaves the input. `--stage live`, in the usage line, is H2's and is refused until it exists.

## H1. Parsers and renderers

| Stage | Cases for `--iterations N` | What is checked |
| --- | --- | --- |
| `key` | `N/10` mutated key files | the key is the file's first line, 1 to 512 visible bytes, or there is a message that holds no 8 bytes of it |
| `parse` | `N` OpenAI and `N` Anthropic bodies, then `N` texts for the scanners | below |
| `limits` | 30 fixed bodies | each documented limit accepted, one past it rejected, on both parsers; 4 MiB of escapes accepted |

`parse` first takes its 12 OpenAI and 9 Anthropic seeds: each is accepted, every shorter prefix of each is rejected,
and a marker is put in each of their strings in turn. Then the mutants: half replace one string or number and stay valid
JSON, half are changed as bytes. For every body, with an error buffer of 256 bytes or of 1:

- rejected: the message ends inside its buffer. Nothing is freed afterwards, as the core's own callers do, so a leak of a
  failed parse shows where leaks are detected;
- accepted: the request is within the core's limits; the three prompt formats render, the spans cover the text without a
  gap, the marker never lies in a control span of the Qwen4 prompt, and a second parse renders the same three texts;
- no case takes more than 10 s;
- at least 20 % of the mutants of each parser are accepted, or the run fails (not checked below 100 iterations, where the
  share is noise).

`rl_utf8_complete_prefix`, `rl_stop_scan` and `rl_prefix_reuse` are compared with references written from the header's
comments.

### Runs

Apple M4 Max 48 GiB, macOS 27.3.1, Apple clang 21.0.0, 2026-12-26, commit `d1b8835`, built with the flags of
`scripts/sanitize_offline.sh` (`-O1 -g -fsanitize=address,undefined,float-cast-overflow -fno-sanitize-recover=all`). The six
runs ran at the same time.

| Stage | Seed | Iterations | Cases | Accepted | Wall time | Result |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| parse | 1 | 1,000,000 | 2,000,000 | 771,858 (38.6 %) | 148 s | OK |
| parse | 2 | 1,000,000 | 2,000,000 | 772,074 (38.6 %) | 149 s | OK |
| parse | 3 | 1,000,000 | 2,000,000 | 772,060 (38.6 %) | 149 s | OK |
| parse | 4 | 1,000,000 | 2,000,000 | 771,904 (38.6 %) | 149 s | OK |
| parse | 5 | 1,000,000 | 2,000,000 | 771,370 (38.6 %) | 149 s | OK |
| key | default | 1,000,000 | 100,000 | 60,662 (60.7 %) | 15 s | OK |

So 10,000,000 mutated bodies, 5,000,000 texts for the scanners (not in the table's cases) and 100,000 key files ran
under both sanitizers without a report and without a violated invariant. **No defect was found**, and the server core was
not changed.

The default run of all stages takes 1.7 s under the sanitizers and 0.5 s plain on the same Mac.

Leaks, same Mac and day, with macOS's own tool on a build without the sanitizers (`-O1 -g`), `leaks --atExit -- redlite-server-fuzz`:
0 leaks for the default run and for `--iterations 20000 --seed 11`. The same command on a core that forgets one content
part's type when the part is malformed (planted, not committed) reports 188 leaks, so the tool sees them here.

What the default run reaches (`llvm-cov`, same day): every line of the two parsers, the three renderers and the key reader
but the refusal of a tool call's argument string with more than a million values, the refusal of a conversation that
ends on the assistant (both parsers), the refusal of `enable_thinking: false` with an effort, and
the string builder's formatted pieces longer than 255 bytes.

### The fuzz can fail

Defects planted in `native/redlite_native_server.c` one at a time, never committed; the command is the default sanitized run.

| Planted defect | Exit | First line of the failure |
| --- | ---: | --- |
| no depth check in `jskip_container` | 1 | `server fuzz limits: FAIL case 11 (seed 0x9e3779b97f4a7c15): RL_JSON_MAX_DEPTH, OpenAI body: accepted` |
| no depth check in `jvalue` | 1 | `server fuzz limits: FAIL case 12 (seed 0x9e3779b97f4a7c15): RL_JSON_MAX_DEPTH in a tool, OpenAI body: accepted` |
| a tool result marked as control in `render_qwen4` | 1 | `server fuzz parse: FAIL case 34 (seed 0x9e3779b97f4a7c15): P6: request text at byte 461 of the Qwen4 prompt is marked as control` |
| no length check in `read_hex4` (reads past the body) | 134 | `AddressSanitizer: heap-buffer-overflow redlite_native_server.c:231 in read_hex4`, then `server fuzz parse: FAIL case 8: crashed` |
| `sb_reserve` one byte short (writes past the buffer) | 134 | `AddressSanitizer: heap-buffer-overflow redlite_native_server.c:78 in sb_put`, then `server fuzz parse: FAIL case 2: crashed` |

The other depth checks (`jobject` and the arrays of `messages`, `content`, `tool_calls` and `stop`) sit at a fixed depth of
at most 6, so no body reaches them: removing one of them changes nothing the fuzz or a client can see.

### Seen, not a defect by these rules

- The parsers accept bytes that are not UTF-8 inside a JSON string and pass them on to the prompt as they are. (H2's
  seeds rely on this.)
- A message of an OpenAI body with two `"content"` members, the second an empty array or (assistant only) `null`, keeps
  the first one's text, where a second text or a second `"role"` replaces the first. A `null` followed by a text is
  refused for a user message. No known client sends a member twice. Not changed.

## Scope boundary

- Implemented: the harness and its stages `key`, `parse` and `limits`. The stage that runs the whole server is H2.
- Run without a model, under the sanitizers and plain, on one Apple M4 Max with 48 GiB. Linux was **not** run locally: the
  Linux job of the hosted CI builds and runs the fuzz with leak detection in the sanitizer, which macOS does not have. The
  only leak check so far is the `leaks` run above, on 22,000 iterations.
- Not looked at: HTTP, the streamed answer and the model's tool calls (H2), the model backends and the tokenizer, the Python
  launcher, many connections at once, timing beyond the 10 s of one case, failed allocations.
- Each mutant differs from a seed by one change. A defect that needs two unrelated changes at once is only found by luck.

## Entries for shared files

`CHANGELOG.md`, Unreleased:

> **A fuzz of the server core (dev88 track H).** `redlite-server-fuzz` feeds mutated key files and OpenAI and Anthropic
> bodies to the server's parsers and prompt renderers; it runs in `make sanitize` and `make native`. On 2026-12-26,
> 10,000,000 mutated bodies ran under ASan and UBSan on the M4 Max without a report (`docs/REDLITE_DEV88_FUZZ.md`). No
> defect was found and the server did not change.

`CLAUDE.md`, command list:

> `.deps/redmetal/redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live] [--replay FILE]   # dev88:
> model-free fuzz of the server core (scripts/build_server.sh; sanitized in make sanitize, REDLITE_FUZZ_ITERATIONS); a
> failure names a file for --replay (docs/REDLITE_DEV88_FUZZ.md)`

`docs/README.md`, table:

> | [REDLITE_DEV88_FUZZ.md](REDLITE_DEV88_FUZZ.md) | A fuzz of the server core (dev88): what it feeds the parsers and the prompt renderers, what it checks, the long runs under the sanitizers |

`docs/WHAT_DID_NOT_WORK.md`:

> - **A random marker reached too few places to test anything (dev88, trap).** The server fuzz checks that request text is
>   never control text by a marker in its dictionary. With a tool result marked as control on purpose and the marker
>   left to chance, the default run of 2,000 iterations found it with one of five seeds. It now puts the marker in
>   every string of every seed first, and finds it always.
> - **`data[rng()] ^= 1 << rng()` is not deterministic (dev88, trap).** C does not order the two calls, so two compilers
>   may flip different bits from one seed. Draw the numbers in separate statements in a fuzz. (Seen in review, before a run differed.)
