# dev88 track H: a fuzz of the server core

> **For the implementer:** read sections 4 and 5 of [REDLITE_DEV88_PLAN.md](REDLITE_DEV88_PLAN.md) first, then this
> page up to "H1", then only your work package. This page gives no line numbers: search for the quoted strings.
> Track H was added on 2026-12-26, after tracks A and B had changed the server core; it starts from `main` at 55ebca0
> or later.

**Goal:** evidence, kept in the build, that no bytes a client sends and no bytes a model emits make the server core
read or write out of bounds, overflow, leak, answer a 500, answer without the key, or hang. Every defect the fuzz
finds is fixed in the core and kept as a regression input.

**Architecture:** one model-free executable, `redlite-server-fuzz`, built from one new file on the core's public
header only. It has four stages. `key` feeds mutated key files to the key reader. `parse` feeds mutated OpenAI and
Anthropic bodies to the two request parsers and renders what they accept in the three tool formats. `limits` builds
bodies exactly at each documented limit and one past it. `live` (H2) runs the whole server in the same process on a
loopback port, with a backend whose "model output" is chosen by the request, sends raw mutated requests and checks
every answer. Everything is deterministic from one seed; a failing input is written to a file and can be replayed.
The executable runs under ASan and UBSan in `make sanitize` and plain in `make native`, with a small default count;
the long runs are done by hand once and recorded.

**Order.** H1, then H2 on top of it (the chain's stacked branches).

Short names: **S.c** / **S.h** = `native/redlite_native_server.c` / `.h`, **FZ** =
`native/redlite_native_server_fuzz.c`.

## Files

| File | Package | What it is responsible for |
| --- | --- | --- |
| `native/redlite_native_server_fuzz.c` | H1, H2 | create: the whole harness (PRNG, mutators, seeds, stages, replay) |
| `scripts/sanitize_offline.sh` | H1 | builds FZ under the sanitizers and runs it |
| `scripts/build_server.sh` | H1 | builds FZ plain, on macOS and on Linux, and runs it with the default count |
| `native/redlite_native_server.c` | H1, H2 | only fixes of defects the fuzz finds |
| `tests/test_native_server_fuzz_regress.py` | H1, H2 | create only if a defect is found that a client reaches over HTTP |
| `docs/REDLITE_DEV88_FUZZ.md` | H1 creates, H2 completes | the result page |

## Track constraints

- **Public header only.** FZ includes `redlite_native_server.h` and standard headers. It does not include S.c, and
  S.c gets no test-only branch, no new public function and no `#ifdef` for the fuzz. A fix in S.c is a real fix.
- **No GPU, no model, no network beyond 127.0.0.1.** Nothing in this track needs the lock except the two acceptance
  commands that the master's section 4 names (`make sanitize`, `scripts/dev/local_ci.sh`).
- **Portable C11.** FZ builds with the flags of `scripts/sanitize_offline.sh` on macOS (`xcrun clang`) and on Linux
  (`cc`, `-D_POSIX_C_SOURCE=200809L`): no `arc4random`, no BSD-only socket option without a guard. It ignores
  `SIGPIPE` (`signal(SIGPIPE, SIG_IGN)`).
- **Deterministic.** The PRNG is the harness's own (xorshift64*, state from `--seed`, default
  `0x9E3779B97F4A7C15`). The same seed and count give the same cases and the same output lines, on both systems.
  No `rand()`, no time, no address in any decision.
- **Time.** The default run (`--iterations 2000`, all stages) takes at most 10 s under the sanitizers and 3 s plain
  on the development Mac. The hosted macOS job is close to its time limit: every second counts there.
- **No files left behind.** Temporary files go under `${TMPDIR:-/tmp}` with the process id in the name and are
  removed, except the one failing input that a failure reports.
- **Every free is done.** On Linux the sanitizer run detects leaks: the harness frees what the core hands it and what
  it allocates itself, on every path that ends in success.
- **What must not change:** the bytes the server answers to any request the existing tests send. `make test` and the
  sanitized protocol tests stay green without editing an existing test, unless a defect's fix changes an answer that
  was wrong: then the result page says which answer and why.

## Commands of this track

All CPU only unless marked.

```bash
. "$(git rev-parse --git-common-dir)/../.deps/dev88/env.sh"; mkdir -p "$DEV88_OUT/H1" "$DEV88_OUT/H2"
# the harness alone under the sanitizers (the flags of scripts/sanitize_offline.sh)
SAN=(-O1 -g -std=c11 -D_FILE_OFFSET_BITS=64 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Wpedantic
  -Wno-overlength-strings -Inative -fsanitize=address,undefined,float-cast-overflow -fno-sanitize-recover=all
  -fno-omit-frame-pointer)
xcrun --sdk macosx clang "${SAN[@]}" native/redlite_native_server_fuzz.c native/redlite_native_server.c \
  -lm -lpthread -o "$DEV88_OUT/H1/fuzz-san"
"$DEV88_OUT/H1/fuzz-san"                                  # the default run
"$DEV88_OUT/H1/fuzz-san" --stage parse --iterations 1000000 --seed 7
bash scripts/build_server.sh                              # plain build of the servers and of the fuzz, and its run
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_server*.py'    # fake-backend protocol tests
$GPU make sanitize                                        # lock: it also runs Metal self-tests
$GPU bash scripts/dev/local_ci.sh                         # lock
```

## Review focus

1. **A fuzz that never gets past the first check proves nothing.** `parse` must have at least 20 % of its mutants
   accepted by a parser, and `live` at least 30 % of its cases answered by the backend. The harness fails its own run
   below those shares.
2. **A fuzz that cannot fail proves nothing.** Each package plants three defects in S.c, one at a time, and shows
   that the default run fails on each. The planted defects are not committed; the result page records them.
3. **The harness's own checker is wrong.** A false alarm from the harness's JSON validator or UTF-8 check is the
   harness's bug: each has its own table of accepted and rejected examples, run first in every run.
4. **Determinism.** Two runs with the same arguments print the same lines.
5. **Linux.** The Linux job of the hosted CI builds and runs FZ under the sanitizers with leak detection. Nothing in
   this track can run Linux locally: keep to POSIX, and say in the report that Linux was not run.
6. **Ports.** A long `live` run opens hundreds of thousands of loopback connections. A closed connection keeps its
   port pair busy for a while, so one server port runs out of client ports (connect fails with `EADDRNOTAVAIL`).
7. **Timing.** Nothing in the default run may depend on a deadline being met on a slow machine: where the server is
   made to wait for a client, the only accepted outcome is "it answered or closed", never a particular status.

## H1. The harness, the key, parse and limits stages

**Outcome.** `make sanitize` and `make native` run a fuzz of the request parsers and prompt renderers, and
`docs/REDLITE_DEV88_FUZZ.md` says how many cases were run under the sanitizers and what they found.

**Files.** Create FZ and `docs/REDLITE_DEV88_FUZZ.md`. Modify `scripts/sanitize_offline.sh` (beside the lines
`build redlite-gguf-fuzz \` and `"$OUT/redlite-gguf-fuzz" --iterations "${REDLITE_FUZZ_ITERATIONS:-2000}"`) and
`scripts/build_server.sh` (both branches of its `if`, and the run after `"$OUT/redlite-server-fake" --selftest`).
S.c only for a fix.

**Interfaces.** Uses from S.h: `rl_server_read_api_key`, `rl_chat_request_parse`, `rl_messages_request_parse`,
`rl_chat_request_free`, `rl_server_prompt`, `rl_server_prompt_spans`, `rl_server_chatml`, `rl_server_qwen4_effort`,
`rl_utf8_complete_prefix`, `rl_stop_scan`, `rl_prefix_reuse`, the `RL_SERVER_MAX_*` constants, `rl_text_span`
(`offset`, `length`, `data`). Produces for H2, all `static` in FZ: `fz_rng`, the mutators, the body seeds, the JSON
validator `fz_json_valid(const char *p, size_t n)`, the failure reporter, the watchdog and the option parser.

**Decisions.**

- Command line: `redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live] [--replay FILE]`.
  `N` defaults to 2000. Without `--stage` every stage runs in the order key, parse, limits, live. `--replay FILE`
  needs `--stage` and runs that one input through that stage. `--help` prints the usage line and exits 0; an unknown
  option prints it to standard error and exits 2.
- Counts per stage for `--iterations N`: key `N/10`, parse `N` OpenAI mutants and `N` Anthropic mutants, limits its
  fixed list, live as H2 decides.
- Output, standard output, one line per stage, then one last line:
  `server fuzz <stage>: <cases> cases, <accepted> accepted, <rejected> rejected` and
  `server fuzz: OK (seed 0x<hex>, <N> iterations)`. Exit 0.
- A violated invariant prints to standard error
  `server fuzz <stage>: FAIL case <i> (seed 0x<hex>): <what was violated>`, writes the input to
  `${TMPDIR:-/tmp}/redlite_server_fuzz_fail_<pid>.bin`, prints `input: <path>` and exits 1 at once.
- Watchdog: `alarm(60)` before each case. The `SIGALRM` handler writes the current input with `write(2)`, prints
  `server fuzz <stage>: FAIL case <i>: no answer in 60 s` and calls `_exit(3)`.
- Mutators, chosen by the PRNG, half of the cases from each group. Group "inside a value" keeps the document valid
  JSON: it picks one string or number token of the seed and replaces the string's content with a dictionary entry
  (written with the JSON escapes it needs) or with mutated bytes of the old content, or the number with one of
  `0`, `-1`, `1`, `2147483647`, `2147483648`, `4294967295`, `4294967296`, `9223372036854775808`, `1e308`, `1e999`,
  `-0`, `0.5`, `1e-400`. Group "raw": flip 1 to 8 bits, delete a range, duplicate a range, insert a dictionary entry
  unescaped, splice the head of one seed onto the tail of another, cut at a random byte.
- Dictionary (bytes): `{`, `}`, `[`, `]`, `"`, `\`, `,`, `:`, `\u0000`, `\ud800`, `\udc00`, `\ud83d\ude00`,
  the byte 0x00, 0xff, 0xc0 0x80, 0xed 0xa0 0x80, 0xf4 0x90 0x80 0x80, a 4-byte emoji cut after 1, 2 and 3 bytes,
  `<|im_start|>`, `<|im_end|>`, `<think>`, `</think>`, `<tool_call>`, `</tool_call>`, `<function=`, `</function>`,
  `<parameter=`, `</parameter>`, `<tools>`, `</tools>`, `<tool_response>`, `<|endoftext|>`, a newline, a tab, 64
  open brackets, a string of 70,000 `a`, and the canary `@@FZ-7f3a@@`.
- Seeds: at least 10 OpenAI and 8 Anthropic bodies, written in FZ as string constants, each ending in `}` with no
  byte after it. Take real shapes from `tests/test_native_server.py`, `tests/test_native_server_tools.py`,
  `tests/test_native_server_qwen4.py` and `tests/test_native_server_anthropic.py`. Together they cover: a system
  message; content as a string and as an array of parts (text, an image part, a part of an unknown type); `tools`
  with a JSON schema; an assistant message with `tool_calls` and the `tool` messages that answer them;
  `reasoning_content`; `stop` as a string and as an array; `stream` and `stream_options`; `max_tokens`,
  `temperature`, `top_p`, `top_k`, `min_p`, the two penalties, `seed`; `tool_choice` `"none"`; `reasoning_effort`
  and `chat_template_kwargs`; a string with `\u` escapes and a surrogate pair; Anthropic `system` as a string and as
  blocks, `tool_use` and `tool_result` blocks, `thinking` blocks, `input_schema` tools.
- Invariants of `key` (each mutant is written to a temporary file; `key_cap` is `RL_SERVER_MAX_API_KEY + 1`):
  the return is 0 or 1. On 1: the key is 1 to 512 bytes, each from 0x21 to 0x7e, and equals the file's first line
  without its blanks and CR. On 0: `error` is not empty and holds no 8 consecutive bytes of the file's first line
  (S.h: the message never holds the key). Seeds: a good key, an empty file, a key of 512 and of 513 bytes, a key with
  a space inside, CRLF, no newline at the end, two lines.
- Invariants of `parse`, for every input, with `error_cap` 256 on even cases and 1 on odd ones:
  - P1 every seed is accepted by its parser. P2 every strict prefix of every seed is rejected (both run once, before
    the mutants).
  - P3 rejected: `error` is NUL-terminated inside its capacity, and not empty when the capacity is 256. Whatever the
    core's own callers do with the request after a failed parse (read them in S.c), the harness does the same.
  - P4 accepted: `message_count` is at most `RL_SERVER_MAX_MESSAGES`; every message has a `role` that is one of
    `system`, `user`, `assistant`, `tool` and a non-NULL `content`; `tool_call_count` is at most
    `RL_SERVER_MAX_TOOL_CALLS` and each call has a non-NULL `name`; `stop_count` is at most `RL_SERVER_MAX_STOP` and
    each stop has 1 to `RL_SERVER_MAX_STOP_BYTES` bytes; `reasoning_effort` has a NUL in its 16 bytes.
  - P5 accepted, for each of `RL_TOOLS_JSON`, `RL_TOOLS_XML`, `RL_TOOLS_QWEN4`: `rl_server_prompt` is not NULL;
    `rl_server_prompt_spans` gives the same bytes; its spans cover the text in order with no gap and no overlap
    (the first starts at 0, each starts where the one before ends, the last ends at `strlen`); the first two formats
    give exactly one span with `data` 0. `rl_server_chatml` equals the `RL_TOOLS_JSON` text.
    `rl_server_qwen4_effort` gives `off`, `low`, `high` or `xhigh`, or NULL with a non-empty error.
  - P6 the canary: in the `RL_TOOLS_QWEN4` text every occurrence of `@@FZ-7f3a@@` lies wholly inside spans with
    `data` 1 (request text is never control text).
  - P7 parsing the same accepted body a second time and rendering it gives the same three texts.
  - P8 no case takes more than 10 s (`clock_gettime(CLOCK_MONOTONIC)`), in either build.
- The scanners get their own small loop inside `parse`, `N` cases each, on random bytes drawn from the dictionary:
  `rl_utf8_complete_prefix` returns at most `len`, the prefix does not end inside a multi-byte sequence by the
  harness's own decoder, and at most 3 bytes are held back; `rl_stop_scan` agrees with a plain reference written in
  the harness from the comment in S.h (earliest occurrence of any stop, else the longest suffix that is a proper
  prefix of a stop); `rl_prefix_reuse` agrees with its comment in S.h.
- `limits`: one generated body exactly at the limit and one past it, with the verdict the constants give, for:
  messages (`RL_SERVER_MAX_MESSAGES`), stop sequences (`RL_SERVER_MAX_STOP`), bytes of one stop
  (`RL_SERVER_MAX_STOP_BYTES`), tool calls of one assistant message (`RL_SERVER_MAX_TOOL_CALLS`), nesting
  (`RL_JSON_MAX_DEPTH`, 64 in S.c: find which depth is the last accepted one and pin both sides), values of one body
  (`RL_JSON_MAX_VALUES`, 1,000,000 in S.c), and one accepted body of 4 MiB whose single message is a string of
  escapes. Each within the bound of P8. Two constants live in S.c, not in S.h: FZ repeats their values with a comment
  naming S.c, and the "one past" case fails loudly if S.c changes them.
- Accepted share: `parse` fails its run when fewer than 20 % of the mutants of either parser were accepted.
- Regression inputs: an array `fz_regress[]` of `{stage, name, bytes, length, expect}` run first in every run. It
  starts empty of defects and holds, from the start, the harness's own examples of review focus 3.
- Build: `scripts/sanitize_offline.sh` builds `redlite-server-fuzz` from FZ and S.c and runs it as
  `"$OUT/redlite-server-fuzz" --iterations "${REDLITE_FUZZ_ITERATIONS:-2000}"` right after the GGUF fuzz.
  `scripts/build_server.sh` builds it in both branches with the flags of the fake server and runs it with no
  argument after the fake's self-test, then prints `Built $OUT/redlite-server-fuzz`.

**Steps.**

- [ ] 1. Read S.h whole and, in S.c, the JSON parser (from `typedef struct {` of `jp` to `rl_chat_request_parse`),
  `rl_messages_request_parse`, the three renderers (`render_json`, `render_xml`, `render_qwen4`) and
  `rl_server_selftest`. Read `native/redlite_native_gguf_fuzz.c` for the style of a fuzz in this project.
- [ ] 2. Write FZ with the option parser, the PRNG, the failure reporter, the watchdog, `fz_json_valid` with its
  example table, and the stage `key`. Build it with the sanitized command above. Run `--stage key`. Commit
  (`dev88: redlite-server-fuzz, the harness and the key stage`).
- [ ] 3. Add the seeds and P1, P2. Run: every seed accepted, every prefix rejected. A seed that the parser refuses is
  your seed's mistake unless the tests send the same shape and pass: then stop and report. Commit.
- [ ] 4. Add the mutators and P3 to P8, then the scanners' loop. Run the default count. Commit.
- [ ] 5. Add `limits`. Commit.
- [ ] 6. Plant three defects in S.c, one at a time, never committed, and show that the default sanitized run fails
  on each: (a) delete one `if (++j->depth > RL_JSON_MAX_DEPTH)` check; (b) in the Qwen4 renderer mark one kind of
  request text as control (`data` 0); (c) make the string unescape write one byte past what it measured, or another
  one-byte overrun of your choice in the parser. Record the command and the failing line of each. Restore S.c with
  `git checkout native/redlite_native_server.c` and check `git status` is clean.
- [ ] 7. Long runs under the sanitizers, in the background with output under `$DEV88_OUT/H1/`: `--stage parse` with
  1,000,000 iterations for each of the seeds 1, 2, 3, 4, 5, and `--stage key --iterations 1000000`. For each: the
  last line, the wall time, the accepted share.
- [ ] 8. For every failure of steps 4 to 7: find the cause in S.c first, write the input into `fz_regress[]` with a
  name that says what it is, see the run fail on it, fix S.c, see it pass, run
  `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_server*.py'`. When a client can reach the
  defect over HTTP, add a test to `tests/test_native_server_fuzz_regress.py` against the fake server (copy the
  server fixture of `tests/test_native_server.py`). One commit per defect (`dev88: server: <what was wrong>`). Then
  repeat the long run that found it.
- [ ] 9. Wire the two build scripts. Run `bash scripts/build_server.sh`. Commit.
- [ ] 10. Create the result page (below). Commit.
- [ ] 11. Acceptance.

**Acceptance.**

- `"$DEV88_OUT/H1/fuzz-san"` (built from the tip): last line `server fuzz: OK (seed 0x9e3779b97f4a7c15, 2000
  iterations)`, exit 0, at most 10 s (`time`).
- The same command run twice gives the same output (`diff`).
- `bash scripts/build_server.sh`: prints `Built .../redlite-server-fuzz`, exit 0.
- `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_server*.py'`: last line `OK` or
  `OK (skipped=N)`.
- `$GPU make sanitize`: exit 0.
- `$GPU bash scripts/dev/local_ci.sh`: `LOCAL CI: PASS`.
- `git status`: clean. No file of the fuzz is left under `${TMPDIR:-/tmp}`.

**Traps.**

- A seed with a byte after its last `}` makes P2 fail for the prefix that drops only that byte.
- `error_cap` 1 leaves room for the NUL alone: an implementation that writes `error[cap]` or formats before it
  checks is the kind of defect this stage is for. If the core's contract forbids a capacity of 1, say where it says
  so and use the smallest capacity it allows.
- UBSan with `-fno-sanitize-recover=all` aborts on the harness's own mistakes too (a shift by 64 in the PRNG, a
  signed overflow in a length): they are the harness's bugs, not findings.
- A 4 MiB body under ASan is slow to mutate byte by byte: the mutators work on the small seeds, the large bodies are
  generated.
- On macOS the sanitizers do not detect leaks; on Linux they do, and the Linux job is where a leak of the harness
  or of the core shows. Free on every path.

**Result page.** Create `docs/REDLITE_DEV88_FUZZ.md`: title `# dev88: a fuzz of the server core`; a paragraph on
what the executable is and how to run it; "H1. Parsers and renderers" with a table of the long runs (machine, date,
build flags, stage, seed, cases, accepted share, wall time, result), the planted defects of step 6 with the line
each failed on, and one subsection per defect found (the input in one line, the cause, the fix's commit); "Scope
boundary" (what was run under the sanitizers on which machine, that Linux was not run locally, what the fuzz does
not look at: the model backends, the Python launcher, many connections at once, timing); "Entries for shared files"
with the lines for `CHANGELOG.md` (Unreleased), for `CLAUDE.md`'s command list
(`.deps/redmetal/redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live] [--replay FILE]`
with one line of explanation) and, for every trap met, for `docs/WHAT_DID_NOT_WORK.md`.

## H2. The live stage

**Outcome.** The same executable sends mutated raw HTTP requests to the whole server, with a model output chosen by
the request, and the result page says how many were sent under the sanitizers and what they found.

**Files.** FZ, `docs/REDLITE_DEV88_FUZZ.md`; S.c and `tests/test_native_server_fuzz_regress.py` only for a defect.

**Interfaces.** Uses H1's helpers and, from S.h, `rl_server_config_default`, `rl_server_bind`, `rl_server_run`,
`rl_server_backend`, `rl_server_emit_fn`, `rl_server_result`.

**Decisions.**

- The server runs on a thread of the harness: `rl_server_config_default`, `host` `127.0.0.1`, `port` 0,
  `rl_server_bind`, `getsockname` on the returned socket for the port, `cfg.listen_fd` set to it,
  `rl_server_run(&cfg, &backend, &stop, ...)`. It ends when the harness sets `stop` and joins the thread, which must
  happen within 5 s with a return of 1. `write_timeout_s` 2, `ping_ms` 0, `workers` 1, every other field as the
  defaults give it, except in the stall round below.
- The backend: `model_id` `"fuzz"`, `context` 32768, `version` `"fuzz"`, `load` and `unload` NULL. `generate` takes
  the `content` of the request's last message as the model's output and hands it to `emit` in pieces whose sizes
  come from the chunking the harness set for this request (a global set before the request is sent: one worker, one
  request at a time): 0 = one piece, 1 = one byte each, 2 = random sizes from 1 to 16 from a PRNG seeded with the
  case number. It stops when `emit` returns 0. It sets `prompt_tokens` to the number of messages,
  `completion_tokens` to the number of pieces, `finish_length` 0, and returns 1. `count_tokens` returns the length of
  `rl_server_prompt(request, tool_format)` divided by 4, freed. A counter says how many requests reached `generate`.
- Rounds, each with its own server on its own port: one per tool format (`RL_TOOLS_JSON`, `RL_TOOLS_XML`,
  `RL_TOOLS_QWEN4`) without a key, one with `api_key` `fz-key-0123456789abcdefghijklmnop` and `RL_TOOLS_QWEN4`, and
  the stall round. For `--iterations N`: `N/8` cases in each of the first four rounds, `N/200` in the stall round.
  In a long run a round is restarted on a new port after every 4000 cases (review focus 6); a `connect` that fails
  with `EADDRNOTAVAIL` sleeps 1 s and tries again, up to 60 times.
- The client: `connect`, `send` all bytes, `shutdown(fd, SHUT_WR)`, read to the end of the stream with a 5 s
  receive timeout, close. In the stall round only, it does not shut down its sending side, the server has
  `header_ms` 250, `body_grace_ms` 250, `drain_nokey_ms` 100 and `drain_ms` 100, and the only invariants are L1, L2
  and L8.
- Seeds, raw requests with a correct `Content-Length`: `GET /health`, `GET /v1/models`, `POST
  /v1/chat/completions` (plain, `"stream":true`, with tools, with `stop`, with `stream_options`), `POST
  /v1/messages` (plain, stream, tools), `POST /v1/messages/count_tokens`, an unknown path, `DELETE /health`. Their
  bodies are H1's seeds. In each, the last message's content is replaced by a model output: plain text; text that
  holds a stop sequence of the request; text cut inside a multi-byte character; `<think>a</think>b`; an unclosed
  `<think>`; one and two tool calls in the syntax of each format (take the syntax from the renderers and from
  `parse_tool_calls` in S.c), a call cut at every third byte, 17 calls, a call to a tool the request does not
  declare, arguments that are not JSON; `\u` escapes of lone surrogates; and, if H1 found that the request parser
  accepts raw bytes that are not UTF-8 inside a string (its result page says), such bytes too: then the model output
  itself is not UTF-8 and L4 is what checks the answer.
- Mutators: H1's two groups on the body (the `Content-Length` is corrected afterwards in half of the cases and left
  wrong in the other half); on the head: the method, the path, the version, a header's name or value from the
  dictionary, `Content-Length` values `-1`, `+5`, `0x10`, `99999999999999999999`, ` 5`, `5 `, `5, 5`, two
  `Content-Length` lines, `Transfer-Encoding: chunked`, `Expect: 100-continue`, a bare LF for CRLF, a line of 70,000
  bytes, a NUL, a folded line, 200 header lines; on the model output inside the body, written back with JSON
  escapes; a cut at a random byte of the whole request.
- Invariants.
  - L1 after every case the server thread is alive; at the end of a round `GET /health` answers 200 with
    `"status":"ok"`, and the server stops as decided above.
  - L2 an answer is empty or starts with `HTTP/1.1 `, three digits and a space, has a header block ended by an empty
    line, and, when it has `Content-Length`, exactly that many bytes after it. An empty answer is accepted only when
    the request did not hold a complete header block, or in the stall round.
  - L3 the status is one of 200, 400, 401, 404, 405, 408, 411, 413, 501. A 500 fails. A 503 fails outside the stall
    round.
  - L4 a body sent with `Content-Type: application/json` is one valid JSON value by `fz_json_valid`, whose strings
    are valid UTF-8. In a `text/event-stream` body every line that starts with `data: ` holds `[DONE]` or one valid
    JSON value.
  - L5 chunking: a request that reached `generate` is sent again with chunking 1 and with chunking 2. The three
    answers are equal after the harness removes what differs by design (read S.c for what a response carries that
    depends on time or on a counter, and list those fields in the result page). For a stream the harness compares
    the concatenated content, the concatenated reasoning, each tool call's name and arguments, and the finish
    reason, not the raw events.
  - L6 stops: in the `RL_TOOLS_JSON` round, for a request without tools whose model output is valid UTF-8 and holds
    none of the dictionary's markers, the returned content is the model output up to the earliest occurrence of any
    of the request's stops, and all of it when none occurs.
  - L7 the key round. The harness has its own strict reading of a request: it carries the key when one header line
    has the name `Authorization` (any case) and a value that is, after blanks, the word `Bearer` (any case), one or
    more blanks, exactly the key, then only blanks. A request that does not carry the key by that reading is never
    answered with a status from 200 to 299, unless its method is `GET` and its path, up to a `?`, is `/health`. The
    check goes one way only: the server may refuse more than the harness's reading allows. One case in four carries
    the right line; the mutators also change it (its case, its spacing, a prefix of the key, the key followed by a
    byte, a key of the right length with one byte changed, the key in another header, two `Authorization` lines).
  - L8 no case takes more than 5 s.
  - L9 descriptors: the number of open file descriptors of the process, counted before the first case of a round
    and 200 ms after its last, grows by at most 4.
- Share: a round fails when fewer than 30 % of its cases reached `generate` or `count_tokens` (the stall round is
  exempt).
- The output line of the stage: `server fuzz live: <cases> cases, <reached> reached the backend, <refused> refused`.

**Steps.**

- [ ] 1. Read in S.c: `read_request`, `handle_connection`, the functions that answer (`"HTTP/1.1 %d %s"`), the
  stream path from `sink_emit` to the end of a response, `parse_tool_calls`, and `rl_server_run`. Read
  `native/redlite_native_server_fake.c` for a small backend.
- [ ] 2. Write the server thread, the backend, the client and L1, L2, L3, L8 with the seeds only. Run `--stage live`.
  Commit (`dev88: redlite-server-fuzz, the live stage`).
- [ ] 3. Add L4 (reuse `fz_json_valid`; add a UTF-8 check with its example table), then the head and body mutators.
  Commit.
- [ ] 4. Add L5, L6, L7, L9 and the stall round. Commit.
- [ ] 5. Plant three defects in S.c, one at a time, never committed, and show the default sanitized run fails on
  each: (a) make the key comparison accept any key of the right length; (b) in `rl_stop_scan` hold back one byte too
  few; (c) skip the `close` of the connection on one refusal path. Record the command and the failing line.
  Restore S.c and check `git status`.
- [ ] 6. Long runs under the sanitizers, in the background with output under `$DEV88_OUT/H2/`: `--stage live
  --iterations 400000` for each of the seeds 1, 2, 3 (50,000 cases per round each), and one plain build with
  `--iterations 2000000 --seed 4`. For each: the last line, the wall time, the cases per second.
- [ ] 7. For every failure: as H1's step 8.
- [ ] 8. Time the default run of all stages, sanitized and plain. If it is over the track's bound, lower the live
  stage's share of `N` (not the default `N`) and say so in the result page.
- [ ] 9. Complete the result page. Commit.
- [ ] 10. Acceptance.

**Acceptance.** As H1's, with the sanitized binary built at `$DEV88_OUT/H2/fuzz-san`, and:

- `"$DEV88_OUT/H2/fuzz-san" --stage live`: its line shows at least 30 % of the cases reaching the backend, exit 0.
- `"$DEV88_OUT/H2/fuzz-san"` three times in a row: exit 0 each time, the same output.
- `lsof -p` is not needed: L9 is the check. No process of the fuzz is left (`pgrep -f redlite-server-fuzz` and
  `pgrep -f fuzz-san` print nothing).

**Traps.**

- `rl_server_run` prints its own lines. The fuzz's output must stay the lines decided in H1: if the core's lines
  cannot be told apart from them, prefix nothing in the core; point the comparison of the acceptance check at the
  lines that start with `server fuzz`.
- A deadline of the server is counted from the accept. On a slow hosted runner a whole request can arrive late: this
  is why only the stall round shortens the deadlines and why it checks so little.
- The reader threads are detached: "the server thread is alive" is the thread that runs `rl_server_run`; a crashed
  reader takes the process down, which the sanitizer or the exit status shows.
- `SIGALRM` may be delivered to any thread: the handler touches only what was prepared for it.
- The backend's callbacks run on the worker thread and on the count threads, beside the harness's main thread: the
  chunking and the counters they share are read and written under one mutex or are `sig_atomic_t` set before the
  request is sent.
- L5 compares answers of three separate requests. The server may reuse nothing between them here (the backend holds
  no state), but its response ids and times differ: remove them by field name, not by position.
- A model output that looks like a tool call is only parsed as one when the request declares tools: seeds for tool
  calls carry `tools`.
- An invariant of this page may be stricter than what the core means to do (an answer L2 does not allow, a status
  outside L3's list, a field L5 did not expect). Decide from S.c: when a comment or an existing test says the
  behaviour is intended, widen the invariant by that exact case and write the case and the evidence in the result
  page; otherwise it is a finding. Never widen an invariant to make a crash, a sanitizer report, a 500, an answer
  without the key or a hang pass.

**Result page.** Add "H2. The whole server" with the same kind of table (plus cases per second), the fields L5
ignores, the planted defects, one subsection per defect found, and update "Scope boundary" and "Entries for shared
files". State the two numbers a reader wants in one sentence each: how many mutated bodies and how many mutated
requests ran under ASan and UBSan without a report, on which machine and date.
