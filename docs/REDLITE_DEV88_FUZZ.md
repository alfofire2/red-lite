# dev88: a fuzz of the server core

`redlite-server-fuzz` (`native/redlite_native_server_fuzz.c`) feeds the HTTP server core of both native servers with
inputs made to break it and checks what the core promises about each one. It needs no model, no GPU and no network
beyond 127.0.0.1, and it uses the core's public header only. `make sanitize` runs it under AddressSanitizer and
UndefinedBehaviorSanitizer, `make native` runs it plain (`scripts/build_server.sh`), both with 2,000 iterations.

```bash
.deps/redmetal/redlite-server-fuzz                                         # every stage, 2000 iterations
.deps/redmetal/redlite-server-fuzz --stage parse --iterations 1000000 --seed 7
.deps/redmetal/redlite-server-fuzz --stage live --iterations 400000 --seed 1
.deps/redmetal/redlite-server-fuzz --stage storm --iterations 100000 --seed 1   # 200 rounds (dev89)
.deps/redmetal/redlite-server-fuzz --stage parse --replay FILE   # one input again; live: in every round
```

The same seed and count give the same cases, and each stage starts from the seed, so a stage run alone sees what it
sees in a full run. A failure prints what was violated and the path of a file with the input
(`$TMPDIR/redlite_server_fuzz_fail_PID.bin`) and exits 1; a case without an answer in 60 s exits 3; a sanitizer report
that aborts also leaves the input. A bad option and a `--replay` file that cannot be read (a directory too) exit 2. In
`parse`, which counts its cases from 0 in five loops, the line names the loop: `FAIL case 34 of the marker's strings`.

## H1. Parsers and renderers

| Stage | Cases for `--iterations N` | What is checked |
| --- | --- | --- |
| `key` | `N/10` mutated key files | the key is the file's first line, 1 to 512 visible bytes, or there is a message that holds no 8 bytes of it |
| `parse` | `N` OpenAI and `N` Anthropic bodies, then `N` texts for the scanners | below |
| `limits` | 30 fixed bodies | each documented limit accepted, one past it rejected, on both parsers; 4 MiB of escapes accepted |

`parse` first takes its 12 OpenAI and 9 Anthropic seeds: each is accepted, every shorter prefix of each is rejected,
each followed by one of `x` `{` `]` `0` `"` `{}` is rejected, each followed by white space of JSON only is accepted
and renders the same three texts as alone, and a marker is put in each of their strings in turn. Then the mutants:
half replace one string or number and stay valid JSON, half are changed as bytes. For every body, with an error buffer
of 256 bytes or of 1:

- rejected: the message ends inside its buffer. Nothing is freed afterwards, as the core's own callers do, so a leak
  of a failed parse shows where leaks are detected;
- accepted: the request is within the core's limits; the three prompt formats render, the spans cover the text without
  a gap, the marker never lies in a control span of the Qwen4 prompt, and a second parse renders the same three texts;
- no case takes more than 10 s;
- at least 20 % of the mutants of each parser are accepted, or the run fails (not checked below 100 iterations, where
  the share is noise).

`rl_utf8_complete_prefix`, `rl_stop_scan` and `rl_prefix_reuse` are compared with references written from the header's
comments.

### Runs

Apple M4 Max 48 GiB, macOS 27.3.1, Apple clang 21.0.0, 2026-12-26, commit `d1b8835`, built with the flags of
`scripts/sanitize_offline.sh` (`-O1 -g -fsanitize=address,undefined,float-cast-overflow -fno-sanitize-recover=all`).
The six runs ran at the same time.

| Stage | Seed | Iterations | Cases | Accepted | Wall time | Result |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| parse | 1 | 1,000,000 | 2,000,000 | 771,858 (38.6 %) | 148 s | OK |
| parse | 2 | 1,000,000 | 2,000,000 | 772,074 (38.6 %) | 149 s | OK |
| parse | 3 | 1,000,000 | 2,000,000 | 772,060 (38.6 %) | 149 s | OK |
| parse | 4 | 1,000,000 | 2,000,000 | 771,904 (38.6 %) | 149 s | OK |
| parse | 5 | 1,000,000 | 2,000,000 | 771,370 (38.6 %) | 149 s | OK |
| key | default | 1,000,000 | 100,000 | 60,662 (60.7 %) | 15 s | OK |

So 10,000,000 mutated bodies, 5,000,000 texts for the scanners (not in the table's cases) and 100,000 key files ran
under both sanitizers without a report and without a violated invariant. **No defect was found**, and the server core
was not changed.

The default run of these three stages takes 1.7 s under the sanitizers and 0.5 s plain on the same Mac (with `live`:
see H2).

Leaks, same Mac and day, with macOS's own tool on a build without the sanitizers (`-O1 -g`), `leaks --atExit --
redlite-server-fuzz`: 0 leaks for the default run and for `--iterations 20000 --seed 11`. The same command on a core
that forgets one content part's type when the part is malformed (planted, not committed) reports 188 leaks, so the
tool sees them here.

What the default run reaches (`llvm-cov`, same day, read again at integration): every line of the two parsers, the
three renderers and the key reader but the refusal of a tool call's argument string with more than a million values,
the refusal of a conversation that ends on the assistant (both parsers), the refusal of `enable_thinking: false` with
an effort, the string builder's formatted pieces longer than 255 bytes, and three cases of the JSON escaping the
renderers use: carriage return, backspace and form feed.

### The fuzz can fail

Defects planted in `native/redlite_native_server.c` one at a time, never committed; the command is the default
sanitized run.

| Planted defect | Exit | First line of the failure |
| --- | ---: | --- |
| no depth check in `jskip_container` | 1 | `server fuzz limits: FAIL case 11 (seed 0x9e3779b97f4a7c15): RL_JSON_MAX_DEPTH, OpenAI body: accepted` |
| no depth check in `jvalue` | 1 | `server fuzz limits: FAIL case 12 (seed 0x9e3779b97f4a7c15): RL_JSON_MAX_DEPTH in a tool, OpenAI body: accepted` |
| a tool result marked as control in `render_qwen4` | 1 | `server fuzz parse: FAIL case 34 of the marker's strings (seed 0x9e3779b97f4a7c15): P6: request text at byte 461 of the Qwen4 prompt is marked as control` |
| no length check in `read_hex4` (reads past the body) | 134 | `AddressSanitizer: heap-buffer-overflow redlite_native_server.c:231 in read_hex4`, then `server fuzz parse: FAIL case 8 of the seeds: crashed` |
| `sb_reserve` one byte short (writes past the buffer) | 134 | `AddressSanitizer: heap-buffer-overflow redlite_native_server.c:78 in sb_put`, then `server fuzz parse: FAIL case 2 of the seeds: crashed` |
| `rl_chat_request_parse` without its check for trailing data | 1 | `server fuzz parse: FAIL case 0 of the trailing bytes (seed 0x9e3779b97f4a7c15): OpenAI seed 0 with x after its end was accepted` |
| `rl_messages_request_parse` without it | 1 | `server fuzz parse: FAIL case 132 of the trailing bytes (seed 0x9e3779b97f4a7c15): Anthropic seed 0 with x after its end was accepted` |
| white space after an Anthropic body not skipped | 1 | `server fuzz parse: FAIL case 138 of the trailing bytes (seed 0x9e3779b97f4a7c15): Anthropic seed 0 with white space after its end was rejected` |

The other depth checks (`jobject` and the arrays of `messages`, `content`, `tool_calls` and `stop`) sit at a fixed
depth of at most 6, so no body reaches them: removing one of them changes nothing the fuzz or a client can see.

### Seen, not a defect by these rules

- The parsers accept bytes that are not UTF-8 inside a JSON string and pass them on to the prompt as they are. (H2's
  seeds rely on this.)
- A message of an OpenAI body with two `"content"` members, the second an empty array or (assistant only) `null`,
  keeps the first one's text, where a second text or a second `"role"` replaces the first. A `null` followed by a text
  is refused for a user message. No known client sends a member twice. Not changed.

## H2. The whole server

`live` runs `rl_server_run` on a thread of the harness, on a loopback port, and sends it raw requests. The backend's
"model output" is the content of the request's last message, so a request chooses what the model writes. Rounds, each
with its own server: the three tool formats without a key, Qwen4's format with a key, and a stall round where the
client never closes its side of a request cut short and the server's deadlines are 100 to 250 ms.

A round (but the stall one) first sends fixed requests, which must get the status they are meant to get: every route,
every body of `parse` with and without a stream, 29 model outputs, a tool call cut at every third byte, the
overlapping stops below, and a `Content-Length` with a `+` before it (400). Then `N/8` random cases (the stall round:
`N/400`). Of 16, 8 change the model's output, 4 the body (its `Content-Length` corrected in half of them), 3 the head,
1 is cut at a random byte. The reported line counts the random cases only.

What is checked for each case:

- L1 the server runs, answers `GET /health` with `ok` at the end of a round, and stops within 5 s;
- L2 one status line, one header block, exactly `Content-Length` bytes; L3 the status is 200, 400, 401, 404, 405, 408,
  411, 413 or 501 (not in the stall round);
- L4 a JSON body is one valid JSON value in UTF-8, and so is every event of a stream but `[DONE]`;
- L5 a request that reached the backend is sent twice more, with the output in single bytes and in pieces of 1 to 16:
  the same answer;
- L6 (first round) the text is the model's output up to the stop that is complete first;
- L7 (key round) no 2xx without the key, but for the health routes;
- L8 at most 5 s; L9 at most 4 more open descriptors at the end of a round, and at each restart of its server (every
  4,000 cases), than before the round's first server: the count is taken once per round and holds across the restarts;
- at least 30 % of a round's cases reach the backend. This is checked only when at least 60 cases of a round carry the
  key (without a key in the round: when it has 60 cases), so a very small `--iterations` run does not check it.

L5 ignores the values of `id`, `created`, `completion_tokens`, `total_tokens` and `output_tokens` in a JSON body (the
backend counts pieces). Of a stream it compares the joined text, the joined reasoning, and `name`, `arguments`,
`partial_json`, `finish_reason`, `stop_reason`, `stop_sequence`.

### Runs

Apple M4 Max 48 GiB, macOS 27.3.1, Apple clang 21.0.0, 2026-12-26, commit `1df0553`; the sanitized build has the flags
of `scripts/sanitize_offline.sh`, the plain one `-O2`. One run at a time, behind the machine's job lock.

| Build | Seed | Iterations | Cases | Reached the backend | Refused | Wall time | Cases/s | Result |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| sanitized | 1 | 400,000 | 201,000 | 100,872 (50.2 %) | 71,808 | 293 s | 687 | OK |
| sanitized | 2 | 400,000 | 201,000 | 100,886 (50.2 %) | 72,037 | 289 s | 695 | OK |
| sanitized | 3 | 400,000 | 201,000 | 100,706 (50.1 %) | 71,933 | 292 s | 689 | OK |
| sanitized, `95eb77d` | 1 | 400,000 | 201,000 | 100,872 (50.2 %) | 71,808 | 292 s | 688 | OK |
| plain | 4 | 2,000,000 | 1,005,000 | 504,716 (50.2 %) | 358,602 | 1,241 s | 810 | OK |

The fourth sanitized run is the code after integration (the last commit that changed it): the same random cases as the
first, with the same counts, and L9 counted across the restarts.

A case that reaches `generate` is three requests, and about one case in sixteen is a seed as it is. More than half of
the wall time is the stall round, where nearly every case waits.

In the first three sanitized runs 603,000 mutated requests ran through the whole server under ASan and UBSan without a
report and without a violated invariant (Apple M4 Max 48 GiB, 2026-12-26). In the runs of H1 10,000,000 mutated bodies
ran through the parsers and the renderers under both, also without a report (same Mac and day). They ran before the
fix below, which changes `rl_stop_scan` and nothing of the parsers; `parse` with seed 1 ran again after it, with
150,000 iterations: OK.

The default run of all stages takes 3.1 to 3.4 s under the sanitizers and 2.0 to 2.2 s plain on the same Mac (six and
three runs); at integration, with the added cases and other jobs on the machine, 3.6 to 3.9 s and 2.4 to 2.6 s (three
runs each). With the stall round at the planned `N/200` the plain run took 3.2 to 3.3 s, over the track's 3 s, so its
share was halved. `leaks --atExit` on a build without the sanitizers: 0 leaks for the default `live` run.

What the stage `live` does not reach in the HTTP part of the core (`llvm-cov`, 2026-12-26): pings, a backend that
fails, a client that leaves while its answer is written, the queue behind a running request, a busy server's 503, idle
unload, the 413 of a token count. All but the last are what the stage `storm` drives (below; coverage not measured
again).

### The storm (dev89, K6)

`storm` runs last in the default order. A round is one server with a queue of 2, 3 readers, `ping_ms` 20,
`--idle-unload 1`, a `reader_wait_ms` of 100 and the short deadlines of the stall round, and 12 client threads that
draw: complete with a stream or without, leave while queued or after the first piece, send half a request or a request
in pieces, count tokens, `GET /health`, sleep up to 1.2 s. Its backend writes 0 to 40 pieces with 0 to 5 ms before
each, fails one generation in 16 and one load in 8 (a load takes 50 to 150 ms). Once in a round, 100 to 400 ms in, all
clients pause together for 1.2 s, so that the model unloads and twelve requests then meet a load; the stop flag is set
100 to 500 ms after the pause, in a quarter of the rounds during it. `--iterations N` gives N/500 rounds, at least 3.

The seed fixes what each thread draws, not when it acts, so there is nothing to replay: `--replay` refuses the stage
(exit 2), and a failure names the stage, the round and the seed.

- T1: `rl_server_run` returns 1 within 5 s of the stop flag, and no `count_tokens`, `generate`, load or unload is
  still running then.
- T2: a client that stayed got one whole answer, or one error in its API's shape. A request the server had not read
  when the stop flag was set may be closed without one; a reset may follow the 503 of a connection no reader took and,
  for a request sent in pieces, the 408.
- T3: `generate` never overlaps a load or an unload, and never runs unloaded.
- T4: after a round at most 4 more descriptors are open than before the first.

Runs: Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, the flags of `scripts/sanitize_offline.sh`, three seeds at the
same time, with the server core of this branch.

| Seed | Rounds | Requests of clients that stayed | Unloads | Failed loads | Full-queue answers | Result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| default | 200 | 13,208 | 168 | 18 | 6,193 | OK |
| 1 | 200 | 12,563 | 169 | 30 | 5,913 | OK |
| 2 | 200 | 13,336 | 168 | 27 | 6,301 | OK |

**No defect of the server core was found.** Without the common pause, 200 rounds had 0 unloads and 0 failed loads.

Defects planted in the server core one at a time, never committed, 20 default runs of the stage each, sanitized:

| Planted defect | Caught | What named it |
| --- | ---: | --- |
| `rl_server_run` does not wait for the readers | 13 of 20 | T1 (6), a sanitizer crash (6), T2 (1) |
| `sweep_left` also takes the job held for a load | 12 of 20 | AddressSanitizer, use after free |
| a failed load leaves the model counted as loaded | 6 of 20 | T3 |
| no answer to a queued request when the load fails | 4 of 20 | T2 |
| a token count keeps a descriptor | 20 of 20 | T4 |
| every refusal in the OpenAI shape | 20 of 20 | T2 |

A request that was queued and is dropped without an answer at shutdown (the 503 removed) was caught in 0 of 20: T2
cannot tell it from a request the server had not read yet. A descriptor left open only for a client that left while
queued was also caught in 0 of 20: a default run takes that path too rarely to pass 4 descriptors. The protocol tests
are what covers the first.

Time: about 9 s more for the default run under the sanitizers on the same Mac (11.6 to 12.1 s for all stages, three runs; the stage alone 8.4 to 8.7 s). Not run here: Linux,
ThreadSanitizer.

### Defect: overlapping stops depended on the token boundaries

- **Input:** `"stop":["abc","b"]` and a model that writes `xabcd`. In one token the text was `x`, in single bytes
  `xa`. With `["abc","ab"]` Anthropic's `stop_sequence` named one or the other. With tools, a stop that ends inside
  the opening of a call (`<tool`, `<tool_call`) or runs across it (`x<tool_call>{`) gave the call or the stop, by how
  the tokens fell.
- **Cause:** `rl_stop_scan` took the match that begins first in what had arrived, and `sink_emit` compared where a
  stop and `<tool_call>` begin. Which matches had arrived depended on the tokens.
- **Fix** (`ab167ba`): what is complete first wins, as when the text comes a byte at a time; of two that end together,
  the one that began first (a stop and the marker that begin and end together: the call). The answers to requests
  without overlapping stops do not change. `rl_stop_scan`'s contract in `redlite_native_server.h` says it, and the
  reference of the stage `parse` follows it.
- **Found** while the seeds of L5 were written, by reading what they should cover, not by a random case: none of
  60,600 random cases before the fix failed on it. Kept as `fz_overlaps[]`, sent in every round, and in
  `tests/test_native_server_fuzz_regress.py` against the echo server, whose three-byte tokens show it: 8 of 12 cases
  failed before the fix.
- **The tie at the marker** (a stop that ends where `<tool_call>` ends) had no test of its own until integration:
  L5 compares chunkings with each other, and a wrong tie rule is wrong in all of them alike. Now
  `test_stop_that_ends_where_the_opening_of_a_tool_call_ends` pins the three cases (`x<tool_call>`: the stop;
  `<tool_call>` and `call>`: the call); three defects planted in the condition each fail it.

Accepted at integration (2026-12-26). "The stop that is complete first" is what a server gives that looks for stop
sequences after every byte the model produces, and both APIs describe a stop sequence as something that ends
generation when it is produced. "The earliest occurrence in the whole text" cannot be decided before the text has
ended. The answer no longer depends on where tokens are cut.

### Fixed at integration

`Content-Length: +5` was read as 5 and `-0` as 0 (`strtoll`), and an empty value as 0 where `strtoll` does not report
that it found no number (macOS reports it, POSIX leaves it open). RFC 9110 allows digits only. It matters behind a
proxy that reads the value otherwise; every response closes its connection here, so no second request could hide in
the first. Now a value is digits with blanks around them, or the answer is the 400 "invalid Content-Length"
(`test_content_length_is_digits_only` in `tests/test_native_server.py`; `live_signed_length` in every round of the
fuzz but the stall one).

### Where the harness allows more than the plan's page

- **The client closes its sending side only when the server may wait for more bytes.** The page had it do so after
  every request. The core drops a request whose client did that (`client_closed`: "also one that only shut down its
  sending side"; `docs/REDLITE_DEV88_CLIENTS.md`), so the first request of the first round got no answer.
- **An empty answer** is also accepted when the body is shorter than its `Content-Length`: `read_request` gives up on
  a body that ends early ("connection unusable").
- **`HTTP/1.1 100 Continue`** may come before the answer to a request with `Expect` (`docs/REDLITE_DEV88_CLIENTS.md`,
  and a test of `test_native_server_clients2.py`).
- **`x-api-key: KEY`** carries the key as `Authorization` does, and `GET /v1/health` needs none
  (`redlite_native_server.h`, `test_native_server_anthropic.py`, `test_native_server.py`).
- **The 30 % of the key round** is of the cases that carry the key: only one in four gets the right header line (some
  of the changed ones carry it too), so 30 % of all of them cannot be reached.
- L6 follows the fix above: the stop that is complete first, not the one that begins first. It is checked only when
  the stops are UTF-8 too.

### The fuzz can fail

Defects planted in a copy of `native/redlite_native_server.c` one at a time, never committed; the command is the
default sanitized run (all stages). The first three are the plan's. The rows of the live stage were recorded at
`1df0553`, before integration added two refused requests to every round, so their case numbers and counts are of that
commit: at the tip the third row's plant fails the same way with 17 open files (the reviewer's run, 2026-12-26).

| Planted defect | Exit | First line of the failure |
| --- | ---: | --- |
| the comparison of a `Bearer` key accepts any key of the right length | 1 | `server fuzz live: FAIL case 43 (seed 0x9e3779b97f4a7c15): L7, round key: status 200 without the key` |
| `rl_stop_scan` holds back one byte too few | 1 | `server fuzz parse: FAIL case 26 of the scanners (...): rl_stop_scan gives 0/3, not 0/2`; with `--stage live`: `FAIL case 37 (...): L5, round json: with the output in single bytes the answer has another text` |
| no `close` after a refused request (its side shut down) | 1 | `server fuzz live: FAIL case 249 (...): L9, round json: 15 open files, 4 before its first case` |
| the same without the shutdown | 1 | `server fuzz live: FAIL case 20 (...): L8, round json: nothing for 5 s after 211 bytes of an answer` |
| the comparison of an `x-api-key` accepts any key of the right length | 1 | `server fuzz live: FAIL case 89 (...): L7, round key: status 200 without the key` |
| a byte that is not UTF-8 goes into the answer as it is | 1 | `server fuzz live: FAIL case 43 (...): L4, round json: an event is not JSON` |
| the text goes on one byte into the stop | 1 | `server fuzz live: FAIL case 37 (...): L6, round json: the text of the answer is not the model's output up to byte 3` |
| spaces before `</think>` sent when they arrive | 1 | `server fuzz live: FAIL case 51 (...): L5, round qwen4: with the output in single bytes the answer has another reasoning` |
| a 405 with a `Content-Length` one too large | 1 | `server fuzz live: FAIL case 6 (...): L2, round json: status 405, Content-Length 88 and 87 bytes` |
| a request body allocated one byte short | 134 | `AddressSanitizer: heap-buffer-overflow`, then `server fuzz live: FAIL case 0: crashed` |
| a 17th tool call accepted | 134 | `AddressSanitizer: stack-buffer-overflow`, then `server fuzz live: FAIL case 66: crashed` |

L9 across restarts, planted the same way at integration, with `--stage live --iterations 160000 --seed 1`:

| Planted defect | Exit | First line of the failure |
| --- | ---: | --- |
| an extra `dup` of every 300th client socket, never closed | 1 | `server fuzz live: FAIL case 3999 (seed 0x1): L9, round json: 34 open files, 4 before its first case` |
| the same for every 3,000th | 1 | `server fuzz live: FAIL case 7999 (seed 0x1): L9, round json: 10 open files, 4 before its first case` |

The harness before that change passes the second one (OK, 80,400 cases): it counted again at every restart.

Two planted defects passed, because they change the answer the same way for every chunking and nothing here knows the
right one: the space at the start of the reasoning kept, and the last byte of a streamed call's arguments cut. The
protocol tests are for those.

### Seen, not a defect by these rules

- When a `<tool_call>` turns out not to be a call, its text is sent, but the newline before it is not: `sink_emit` had
  taken it for the one the template puts there. The comment in `run_chat` says nothing is lost.

## Scope boundary

- Implemented: the harness and its four stages (a fifth, `storm`, since dev89: "The storm" above), and two fixes of
  the server core (the stop scan, `Content-Length`).
- Run without a model, under the sanitizers and plain, on one Apple M4 Max with 48 GiB. With a real model the
  core with both changes ran once, after this page was first written: the Qwen4 server check on ISTA IQ3_S with MTP
  depth 2, a tool round trip included (2026-12-26, [REDLITE_DEV88_REVIEW.md](REDLITE_DEV88_REVIEW.md)). No request
  there had stop sequences: the overlap itself has only the protocol tests and this fuzz as evidence. Linux was
  **not** run locally: the hosted Linux job is the first Linux build and the first LeakSanitizer run, which macOS does
  not have. The only leak checks so far are the `leaks` runs above.
- Not looked at: the model backends and the tokenizer, the Python launcher, timing beyond the bounds of one case,
  failed allocations, and several workers (`--workers`); many connections at once, pings, a failing backend and idle
  unload only as far as "The storm" says.
- Each mutant differs from a seed by one change. A defect that needs two unrelated changes at once is only found by
  luck, as the overlapping stops show.

## Entries for shared files

`CHANGELOG.md`, Unreleased:

> **A fuzz of the server core (dev88 track H).** `redlite-server-fuzz` feeds mutated key files and OpenAI and
> Anthropic bodies to the server's parsers and prompt renderers, and raw requests to the whole server with a model
> output of the request's choice; it runs in `make sanitize` and `make native`. On 2026-12-26, 10,000,000 mutated
> bodies and 603,000 mutated requests ran under ASan and UBSan on the M4 Max without a report
> (`docs/REDLITE_DEV88_FUZZ.md`).
>
> **Overlapping stop sequences (both native servers).** With two stop sequences that overlap (`"abc"` and `"b"`), or
> one that overlaps the opening of a tool call, the answer depended on how the text fell into tokens. The one that is
> complete first now ends it.
>
> **`Content-Length` is digits only (both native servers).** `+5` was read as 5 and `-0` as 0; both are a 400 now, and
> so is an empty value on every system.

`CLAUDE.md`, command list:

> `.deps/redmetal/redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live] [--replay FILE]   #
> dev88: model-free fuzz of the server core (scripts/build_server.sh; sanitized in make sanitize,
> REDLITE_FUZZ_ITERATIONS); a failure names a file for --replay (docs/REDLITE_DEV88_FUZZ.md)`

`docs/README.md`, table:

> | [REDLITE_DEV88_FUZZ.md](REDLITE_DEV88_FUZZ.md) | A fuzz of the server core (dev88): what it feeds the parsers, the prompt renderers and the whole server, what it checks, the long runs under the sanitizers, the two defects fixed with it |

`docs/WHAT_DID_NOT_WORK.md`:

> - **A random marker reached too few places to test anything (dev88, trap).** The server fuzz checks that request
>   text is never control text by a marker in its dictionary. With a tool result marked as control on purpose and the
>   marker left to chance, the default run of 2,000 iterations found it with one of five seeds. It now puts the marker
>   in every string of every seed first, and finds it always.
> - **`data[rng()] ^= 1 << rng()` is not deterministic (dev88, trap).** C does not order the two calls, so two
>   compilers may flip different bits from one seed. Draw the numbers in separate statements in a fuzz. (Seen in
>   review, before a run differed.)
> - **A test client that half-closes gets no answer (dev88, trap).** A client that sends its request and then shuts
>   down its sending side looks to the native servers like one that left, and its generation is dropped. The fuzz's
>   client does it only when its request is cut short.
> - **A fuzz of a local server fills the machine with closed connections (dev88, trap).** Twelve runs of about 5,000
>   requests left 39,000 entries in TIME_WAIT, half a minute each, many of them on ports every program on the Mac
>   shares. The client now closes with `SO_LINGER` 0 after it has read the end of the answer: 17 were left after
>   20,000 cases.
