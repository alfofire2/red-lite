# dev89 plan, track K: what agent clients get from the native servers

> **For the implementer:** read sections 4 and 5 of `REDLITE_DEV89_PLAN.md` first (rules, environment, checks), then
> this page up to "K1", then only your work package. One work package at a time, in the order below. Line numbers are
> those of 2026-12-27; earlier packages move them, so search for the quoted string.

## Where this comes from

The lens "server" of the study of 2026-12-27 (`.deps/dev89/study/server_findings.md` in the main checkout, not in
git): 12 items, S1 to S12, each read again by a second reader, whose corrections are part of the decisions here. The
probes ran on the echo server on the Apple M4 Max 48 GiB, without a model: they show what the core does with a given
output, not how often a model writes it. The code was read again on 2026-12-27, after pull request 127.

Short names: **S.c** = `native/redlite_native_server.c`, **S.h** = `native/redlite_native_server.h`, **FAKE** =
`native/redlite_native_server_fake.c`, **FUZZ** = `native/redlite_native_server_fuzz.c`, **Q4** =
`native/redlite_native_qwen4_server_cli.c`, **Q3** = `native/redlite_native_server_cli.c`. "Both routes" =
`POST /v1/chat/completions` and `POST /v1/messages`.

| WP | What | Size | State |
| --- | --- | --- | --- |
| K1 | Typed tool arguments behind `$ref`, `anyOf`, `enum` | S | in work since 2026-12-27 |
| K2 | One bad byte no longer loses the good tool calls of a turn | M | open |
| K3 | A literal `<tool_call>` in prose does not stop the stream | S | open |
| K4 | Retry advice and a request id on every answer | S | open |
| K5 | A missing or null `content` of an assistant or tool message is empty text | S | open |
| K6 | A fuzz stage that storms the queue, the readers and the unload | M | open |
| K7 | A named tool is really called (Qwen4) | M | open |
| K8 | `response_format` and `logprobs`: refuse instead of silence | S | waits for the owner |
| K9 | Times and draft counts in the core's log line | S | open |
| K10 | A side request does not cost a long conversation its state | M | open, measurement first |
| K11 | A slow reader does not hold the worker, Ctrl-C does not wait for one | M | open |

This is the second reader's ranking. K2 and K3 share one branch, cut after K1 is merged (same functions).

## Commands of this track

From the root of the worktree. The tests compile S.c and FAKE themselves with `-Wall -Wextra -Wpedantic -Werror`.

```bash
# one test (CPU)
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_server_tools.py' -k WORD -v
# "all server tests" (CPU)
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_native_server*.py'
# "both servers build": the two real servers and the fuzz compile and their selftests pass (CPU)
bash scripts/build_server.sh && bash scripts/build_qwen4_server.sh
# "SDK suite" (CPU; the first line downloads the two SDKs from PyPI when the environment is missing)
bash scripts/dev/sdk_venv.sh
PYTHONPATH=. .deps/venv-sdk/bin/python -m unittest discover -s tests -p 'test_native_server_sdk.py' -v
# "final checks": once, at the end of a branch; it runs make native, make sanitize and make test, so Metal tests too
$GPU scripts/dev/local_ci.sh        # last line: LOCAL CI: PASS
```

A result page `docs/REDLITE_DEV89_CLIENTS.md` is created by the first package that lands and gets one section per
package. Shared pages (CHANGELOG, CLAUDE.md, ROADMAP, README, FINDINGS, WHAT_DID_NOT_WORK) are not edited: their
entries go under "Entries for shared files" of the result page. No package changes the prompt of a request that does
not use the new feature, or the rendering of replayed turns.

## K1: Typed tool arguments behind `$ref`, `anyOf`, `enum`

**In work since 2026-12-27 on branch `dev89/tool-arg-types`.** Not planned here a second time.

**Source:** S1. **Decisions, in short** (from the task file `.deps/dev89/first/tool-arg-types.md`):

- `param_type` of S.c is replaced by a test "may this parameter be text", which follows `$ref` (`#/$defs/NAME`,
  `#/definitions/NAME`, at most 16 hops), `type` lists, `const`, `enum`, `anyOf`, `oneOf` and `allOf`. Text stays a
  JSON string; anything else is read as JSON, and stays a string when it does not parse.
- A schema that says nothing, a circular `$ref` and one that is not found keep the string.
- `True`, `False` and `None` alone are read as JSON for a non-text parameter, in a commit of its own.
- Both routes, both XML formats (Qwen4, Qwen3-Coder); fuzz seeds with `$ref` and `anyOf`.

The branch holds four commits on `982c19b`; until it is merged `param_type` is still in S.c.

## K2: One bad byte no longer loses the good tool calls of a turn

**Source:** S5. **Size:** M. **GPU:** no. **Depends on:** K1 (same functions). **Owner:** none.

**What is wrong today.** `parse_tool_calls` accepts whole calls and nothing else; for anything more it returns 0 and
`run_chat` sends everything as text with `finish_reason` `stop`, which an agent takes for the end of its task. Run on
the echo server, each of these lost every call: a call followed by `\nDone.`; a call followed by an unfinished one; a
string value that holds `</tool_call>`; a value that holds `</parameter>` on a line of its own; 17 calls (the limit is
16). The JSON format fails in the same way. In the kept logs no run with a model shows one of the five: possible, not
observed.

**Files**

- S.c 2278, search `static int parse_tool_calls`; 2181, `static int parse_xml_call`; 2456,
  `output that is not a well-formed call goes out as text`
- FUZZ 1311, `static const fz_output fz_outputs[]`
- `tests/test_native_server_tools.py`, beside `test_malformed_call_comes_back_as_text`

**Decisions**

1. `parse_tool_calls` gets one more output, `size_t *used`: the offset just after the last whole call. It returns the
   number of whole calls (0 to 16) and stops at the first thing that is not a whole call. The slots of a call that
   failed half way are freed and set to NULL.
2. `run_chat`, with at least one whole call: the text from `used` on is the *rest*. A rest of white space only is
   dropped, as today. Any other rest goes to the client as content exactly as written, its leading newline included,
   and to the log: `request %lu: %zu bytes after %u tool call(s) sent as text: %s` (same `log_text` limit of 2000
   bytes as the line for unparsed calls). `finish_reason` is `tool_calls`, `stop_reason` is `tool_use`.
3. The rest first goes through `rl_stop_scan` with the request's stop sequences, which are not looked at while a call
   is captured; it is cut where a stop begins. The finish reason stays the one of the calls.
4. The answer was cut by `max_tokens` (`result.finish_length`) and there is a rest: as today, everything is text and
   the finish reason is `length`. An agent must not run the first of two calls when the second was cut. Whole calls
   only, at the limit: `tool_calls`, as today.
5. More than 16 calls: the first 16 are sent, the others are the rest of decision 2.
6. No whole call: everything as today, the log line included.
7. Where an XML call ends (both XML formats): at the first `</tool_call>` whose text before it, white space trimmed,
   ends in `</function>`. When there is none, at the first `</tool_call>`, as today.
8. Where an XML value ends: at the first `</parameter>` that is followed, after white space, by `<parameter=`, by
   `</function>` or by `<KEY>` where KEY is a property of that tool's schema. When there is none, at the first
   `</parameter>`, as today. KEY is checked against the schema because a value can hold HTML. The rule for `</KEY>` of
   the short form does not change.
9. Where a JSON call ends: skip white space and one JSON value (`jskip`, as `jobject` does for members); when a
   `</tool_call>` follows after white space, that is the end. Otherwise the first `</tool_call>`, and then
   `repair_closers`, as today.
10. Accepted, and written on the result page: the rest arrives before the calls it followed, on both routes, so the
    replayed turn is not what the model wrote and the next request returns to the server's mark. A value that holds a
    whole `</function>` + newline + `</tool_call>` still ends the call there.

**Steps**

- [ ] Add `test_text_after_a_call_keeps_the_call` to `tests/test_native_server_tools.py`: a `subTest` per format
  (`json`, `xml`), per route and with and without a stream. Output: one valid call, then `\nDone.`. Assert one call
  with the arguments of the call, finish `tool_calls` (`tool_use`), content `\nDone.`.
- [ ] Add `test_an_unfinished_second_call_keeps_the_first` (the content is the unfinished text), and two whole calls
  with a `max_tokens` that ends inside the second one (the echo server's token is 3 bytes): no call, all text, finish
  `length`.
- [ ] Add `test_markers_inside_a_value`: `</tool_call>` inside a string (json, xml), `</parameter>` on its own line
  (xml), `</parameter>` followed by `<div>` inside a value (xml). The argument equals the whole value.
- [ ] Add `test_seventeen_calls_send_sixteen`: 16 calls, and the 17th in the content.
- [ ] Add `test_a_stop_sequence_in_the_text_after_a_call`: stop `END`, output call + `\nDone END more`, content
  `\nDone `, finish `tool_calls`.
- [ ] Run them. They fail; the line that means so is `AssertionError: 'stop' != 'tool_calls'`.
- [ ] Implement 1 to 9. Run the new tests, then all server tests.
- [ ] Add the four new outputs to `fz_outputs[]` (both formats where they differ) and run
  `.deps/redmetal/redlite-server-fuzz --stage live` after `bash scripts/build_server.sh`: it must end with exit 0. The
  existing seed that ends in `</tool_call> and more` is now a call with a rest: L5 compares it with itself only.
- [ ] Commit `dev89: text after a tool call, or a marker inside a value, no longer turns the calls into text`.

**Must not change:** `test_wrong_closing_brackets_are_repaired`, `test_xml_short_parameter_tags_are_accepted`,
`test_malformed_call_comes_back_as_text`, a single cut call, the content before the first call.

**Done when:** the new tests and all server tests pass, both servers build, the final checks pass (with K3).

**Not known:** whether llama.cpp's parser ends a value at the same places (its rule was read as "until the suffix").

**Corrected on 2026-12-28.** Decision 2, and decision 5 where it differs, were replaced: when the text after the last
whole call, those beyond the 16th included, holds a marker of the call syntax, no call of the turn is sent and all of
it is text, as before K2. Nothing escapes a marker inside a value, so sending the calls before a broken one ran a
`write` cut at a call its content quoted, and the quoted call itself. Decision 8 got a budget, because its search
multiplied the closing tags of an answer by the properties of a tool, and `<tool_call>` after a `</parameter>` now
ends the value and makes the call not whole, because a call that had lost both closing tags took the next one into its
argument. For the same reason a value ends at its first `</parameter>` when a `<function=` stands between that one and
the one decision 8 would take. The step `test_an_unfinished_second_call_keeps_the_first` became
`test_an_unfinished_second_call_sends_no_call`. Still open: by decision 8 a value that quotes parameters can be cut
and its call sent, where it was text before K2. The rules now, the accepted cases and the known limits are in
[REDLITE_DEV89_CLIENTS.md](REDLITE_DEV89_CLIENTS.md), section K2.

## K3: A literal `<tool_call>` in prose does not stop the stream

**Source:** S6. **Size:** S. **GPU:** no. **Depends on:** K2 (same branch, next commit). **Owner:** none.

**What is wrong today.** With tools in the request, `sink_emit` captures everything from the first `<tool_call>` on. A
model that explains the marker in prose is silent from there: run at 10 ms per token, three events in the first 0.11
s, then nothing until 3.11 s, when 1226 bytes came at once. Only a ping goes out meanwhile, where pings are on. One
newline before the marker is lost.

**Files:** S.c 2068, search `static int sink_emit`, the block `if (found && !stop_first)`; `sink_state`, search
`int capturing;`; `run_chat`, search `s.tools_on = req.tools != NULL`. Tests: `tests/test_native_server_tools.py`;
`tests/test_native_server_clients.py`, `test_client_and_model_text_is_escaped_in_the_log`.

**Decisions**

1. A marker is judged before anything is captured. New function
   `static int call_follows(const char *p, size_t n, int format)` on the bytes after the marker: skip white space,
   then `RL_TOOLS_JSON`: 1 for `{`, else -1; the XML formats: 1 when `<function=` is there, 0 while the bytes are a
   proper prefix of it, else -1. No byte but white space: 0. `parse_xml_call` has no short form of `<function=`, so
   there is no other case.
2. Result 1: as today (content without the one newline, `capturing = 1`).
3. Result 0: nothing is captured. The marker and what follows stay in `pending`; what stands before the marker may go
   out, by today's rule for white space. The stop scan of this call looks only at the bytes up to the end of the
   marker, so that a stop sequence inside the undecided bytes is not found before the call is. Return as the capturing
   branch does: `s->ping_ms ? sse_ping(s) : 1`.
4. Result -1: it is text. New field `size_t scan_from` of `sink_state`: the marker search starts there; set it to the
   end of the marker, and look for the next marker in the same buffer. The stop scan covers all of `pending`, so the
   text passes it like any other. `scan_from` goes down by the bytes sent whenever `pending` is moved.
5. An answer that ends undecided is sent by the flush in `run_chat`, as text, with its newline and without a log line.
6. `sink_state` gets `int tool_format`, set in `run_chat` from `backend->tool_format`.

**Steps**

- [ ] Add `test_a_marker_in_prose_does_not_stop_the_stream` to `tests/test_native_server_tools.py`, for `json` and
  `xml`, with a stream: output `The tag\n<tool_call> opens a call. ` followed by 300 characters of prose. Assert that
  the joined content equals the output (newline included), more than 20 content events, finish `stop`.
- [ ] Add the case "prose with the marker, then a real call": content is the prose, one call.
- [ ] Add `test_a_call_split_at_every_byte_still_parses` when no existing test covers it:
  `test_native_server_fuzz_regress.py` pads the output by 1, 2 and 3 bytes for this; do the same.
- [ ] Run: the first fails with `AssertionError: N not greater than 20`, N under 10.
- [ ] Implement. `test_client_and_model_text_is_escaped_in_the_log` writes `<tool_call>` and then an escape byte and
  expects the log line `unparsed tool call`: that output is no longer captured. The test's server runs the Qwen4
  format: put `<function=` directly after the marker, so that the line is still written and its escaping still
  checked.
- [ ] All server tests; then add the first output to `fz_outputs[]` and run the stage `live`.
- [ ] Commit `dev89: a tool-call marker in prose is streamed as text`. Then the final checks for K2 and K3.

**Must not change:** `test_malformed_call_comes_back_as_text` (its marker is followed by `{`, so it stays captured and
loses its newline); `test_stop_that_ends_where_the_opening_of_a_tool_call_ends`; requests without tools.

**Done when:** the tests above, all server tests and `$GPU scripts/dev/local_ci.sh` pass on the branch of K2 and K3.

**Not known:** how often a model writes the marker in prose (never seen in the logs that were read).

## K4: Retry advice and a request id on every answer

**Source:** S7. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** none.

**What is wrong today.** Only `turn_away` sends `Retry-After`. Run with both official SDKs against a full queue: 3
requests in 1.3 to 1.4 s, then the error. With a model that cannot be loaded, one `create()` caused 3 loads. No answer
carries an id, and a refusal's log line has no request number, so a user cannot find the error in the log.

**Files:** S.c 1587 `static int send_response`, 1595 `send_json_error`, 1608 `send_anthropic_error`, 1620
`send_api_error`, 1915 `static int sse_headers`, 2039 `static void sse_error`, 2585 `static void ping_queued`, 2717
`static void log_refusal`, 2734 `static void refuse`, 2946 `static void turn_away`, 2697
`the model could not be loaded`, 2896 `server busy: %u requests already waiting`. Tests:
`tests/test_native_server_clients.py` (class `ClientTests`), `tests/test_native_server_sdk.py`.

**Decisions**

1. The id is `req_N`, N the number the log lines already use (`request N`).
2. A `static _Thread_local unsigned long answering;` in S.c holds the number of the request the thread is writing for.
   It is set at the start of `handle_connection`, when a worker takes a job, in `ping_queued` before `sse_ping`, and
   in `turn_away`. A thread serves one request at a time, so this is enough and no signature changes for it.
3. `send_response` and `sse_headers` write two headers on every answer, whatever the route: `request-id: req_N` (the
   Anthropic SDK reads it) and `x-request-id: req_N` (the OpenAI SDK).
4. `send_anthropic_error` and the Anthropic form of `sse_error` add `"request_id":"req_N"` after the `error` object,
   at the top level. OpenAI's bodies do not change.
5. `refuse`, `send_api_error`, the two functions under it and `send_response` get a last parameter
   `const char *extra`, a whole header line with its `\r\n`, or `""` (`refuse` too, because the full queue answers
   through it). Used in three places: the full queue, `Retry-After: 5\r\n`; a model that
   could not be loaded and a generation that failed with 500, `x-should-retry: false\r\n`.
6. 5 s is a choice: with the SDKs' two retries a client then waits about 10 s in all instead of 1.4 s. By their source
   openai honours up to 120 s and anthropic has no practical limit.
7. `log_refusal` writes ` (request N)` at the end of the line, before the count of dropped lines. At the end, because
   tests and people search for `refused POST /path 400: `.
8. `turn_away` gets the request number from `start_reader` and writes both headers and `request_id`. It keeps its
   `Retry-After: 1`.
9. A stream that was pinged while it waited has its 200 already: it gets the `error` event and no header. Say so on
   the result page.

**Steps**

- [ ] In `ClientTests`: `test_every_answer_has_a_request_id`: `GET /health`, `GET /v1/models`, one chat with and one
  without a stream, one refusal, on both routes. The two headers are equal and match `^req_\d+$`; the refusal's number
  is in its log line; the Anthropic body has the same `request_id`.
- [ ] `test_retry_advice`: with `--queue 1`, a long answer running and one request waiting, the third gets 503 and
  `Retry-After: 5`; `__fail__` gets 500 and `x-should-retry: false`; a 400 has neither header.
- [ ] In `tests/test_native_server_sdk.py`, for both SDKs with their default retries: a server that fails to load
  (`--idle-unload`, `--fail-loads`, as in `tests/test_native_server_idle.py`) loads once for one `create()`: count
  `[fake] load` in the log.
- [ ] Run: `AssertionError: None is not true` for the missing headers; the load count is 3 instead of 1.
- [ ] Implement; all server tests; SDK suite; both servers build; final checks.
- [ ] Commit `dev89: every answer carries a request id, errors say whether a retry makes sense`.

**Must not change:** the existing fields of every body, the status codes, the text of the messages,
`WWW-Authenticate`.

**Done when:** the tests above and the SDK suite pass, and `LOCAL CI: PASS`.

**Not known:** how often a queue of 16 fills in practice: no such refusal in the logs that were searched.

## K5: A missing or null `content` of an assistant or tool message is empty text

**Source:** S9, only this part. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** none.

**What is wrong today.** Run: an assistant message in the history with `reasoning_content`, no `content` and no calls
is a 400, and so is a tool message with `content: null`:
`every message needs "content" (null only for an assistant message)`. The client keeps the message and sends it again,
so every later request of that conversation fails too. No client was seen doing it.

**Files:** S.c 763, search `every message needs \"content\"`; the selftest at 3278, search `expect_parse_error(`; FUZZ
440, `static const char *const fz_openai[]`. Tests: `tests/test_native_server_tools.py`, `test_request_validation`.

**Decisions**

1. For `assistant` and `tool`, a missing or null `content` is the empty string. An assistant message without content
   and without calls is accepted.
2. For `user`, `system` and `developer` it stays a 400 with the new text:
   `every message needs "content" (only an assistant or tool message may leave it out)`. The two selftest rows look
   for `null` and `content`: change the first to `content`.
3. `/v1/messages` does not change: its parser takes a tool result without content already (`am_result_text`); check it
   with one case.
4. The rest of S9 (`seed: -1`, `top_k: -1`, `max_tokens: -1`, `top_p: 0`, more than four stop sequences, top-level
   `enable_thinking`) is not built: no client was shown to send those forms.

**Steps**

- [ ] `test_an_empty_assistant_or_tool_message_is_accepted`: four histories (assistant with `reasoning_content` only,
  assistant with `content: null` and no calls, tool with `content: null`, tool without `content`), each followed by a
  user message; status 200. With `__prompt__` as the last message the rendered prompt equals the one of the same
  history with `"content": ""`.
- [ ] Run: `AssertionError: 400 != 200`.
- [ ] Implement, change the selftest row, add one such history to `fz_openai[]`.
- [ ] All server tests; both servers build (they run the selftest); final checks.
- [ ] Commit `dev89: an assistant or tool message without content is empty text, not a 400`.

**Must not change:** `test_request_validation` (a user message with null is a 400); the refusal of wrong types.

**Done when:** the tests above and the final checks pass.

**Not known:** which real client sends these forms.

## K6: A fuzz stage that storms the queue, the readers and the unload

**Source:** S11, its first half. **Size:** M. **GPU:** no. **Depends on:** nothing; before K11. **Owner:** none.

**What is wrong today.** `docs/REDLITE_DEV88_FUZZ.md` lists what the fuzz does not reach: pings, a failing backend, a
client that leaves during its answer, the queue behind a running request, the busy 503, idle unload. Its stage `live`
has one client at a time. `docs/REDLITE_DEV88_CLIENTS.md`, "What the tests do not prove": without the wait for the
readers at shutdown every test still passes. The Python tests check these things one by one; their mixture is
unchecked.

**Files:** FUZZ: `FZ_USAGE` (31), `static void stage_live` (1669), `static void server_start` (998),
`static int live_generate` (929), `main`; `scripts/sanitize_offline.sh` runs all stages already (search
`redlite-server-fuzz`); `docs/REDLITE_DEV88_FUZZ.md`, "H2. The whole server".

**Decisions**

1. A fifth stage, `storm`, last in the default order and selectable with `--stage storm`. The four others keep their
   cases and numbers. `--replay` refuses it with exit 2:
   `storm cannot be replayed: thread timing is not part of a case`. Like `live` it runs between `live_quiet(1)` and
   `live_quiet(0)`, and each round starts with `case_begin`, which names the stage and the round in a failure and
   starts the 60 s watchdog.
2. One round = one server: `queue_max` 2, `readers` 3, `ping_ms` 20, `idle_unload_s` 1, `reader_wait_ms` 100, the
   short deadlines of the stall round. Rounds: `iterations / 500`, at least 3; each starts 12 client threads which
   repeat drawn actions until the stop flag is set, at a moment drawn between 500 and 2500 ms after the start.
3. Each thread has a PRNG seeded from the round's before it starts, so a seed fixes its actions but not their timing:
   complete with a stream; complete without; leave while queued; leave after the first piece of the answer; send half
   a request and close; send a request in pieces 1 to 20 ms apart; count tokens; `GET /health`; sleep 0 to 1200 ms, so
   that the model unloads.
4. A backend of its own: 0 to 40 pieces, 0 to 5 ms before each; one `generate` in 16 fails; one `load` in 8 fails.
5. Invariants, reported with the stage's name, the round and the seed:
   - T1 `rl_server_run` returns 1 within 5 s of the stop flag;
   - T2 a client that stayed got one whole answer or one error in its API's shape. Exceptions: a request that began
     after the stop flag, and one turned away by a full backlog, may see a reset;
   - T3 `generate` never overlaps `load` or `unload`, and `generate` never runs unloaded (a flag and a mutex in the
     backend);
   - T4 after the round there are at most 4 more open descriptors than before the first.
6. The stage runs under ASan and UBSan with the others. A ThreadSanitizer build is a second package, not planned here:
   the stop flag is a `volatile sig_atomic_t` written by another thread, so a report is certain; making it a C11
   atomic changes the signature of `rl_server_run` and every caller, and a suppression by name can hide real races.
7. It must be shown to fail. Two defects, planted one at a time and never committed, in the sanitized build: the loop
   `while (q.readers) pthread_cond_wait` removed; the condition `job != q->held` removed from `sweep_left`. State on
   the page how many of 20 default runs caught each. A defect caught in none of 20: raise the threads or the rounds
   until it is caught, or write that this stage does not find it.
8. Budget: at most 10 s more for the default sanitized run on the M4 Max. The macOS CI job already takes 50 to 58 of
   its 90 minutes.

**Steps**

- [ ] Write the stage with T1 to T4. Run it plain, then sanitized: build the sanitized binary with the `FLAGS` and the
  `redlite-server-fuzz` line of `scripts/sanitize_offline.sh` (CPU only).
- [ ] 200 rounds (`--stage storm --iterations 100000 --seed S`) with three seeds, sanitized: no
  report. A failure is a finding: stop, write it down with the seed, and fix the core in a commit of its own with a
  Python test where one can be written.
- [ ] The two planted defects of decision 7. Restore S.c and check `git diff --stat native/redlite_native_server.c`:
  no line.
- [ ] Update "H2" and the sentence "What the default run does not reach" of the fuzz page.
- [ ] Final checks. Commit `dev89: a fuzz stage with many clients, a full queue, failing loads and unloads`.

**Must not change:** the counts printed for `key`, `parse`, `limits` and `live` with the default seed.

**Done when:** the default run passes sanitized, both planted defects have a stated catch rate, `LOCAL CI: PASS`.

**Not known:** the catch rates; the run time on Linux. Whether the model unloads at all: the worker must see no
request for a whole second, and twelve busy clients may never leave one. Print the stage's unloads, failed loads and
full-queue answers in its last line. When one of them is 0 over 200 rounds, T3 and the second planted defect test
nothing: add a pause of 1200 ms that all clients of a round take together, make a load last 50 ms or more, and
lengthen the rounds within the budget of decision 8.

## K7: A named tool is really called (Qwen4)

**Source:** S3, the named tool. **Size:** M. **GPU:** one forced call on the M4 Max, under 5 minutes. **Depends on:**
K1, K2. **Owner:** none.

**What is wrong today.** The comment in S.c says it:
`"none" drops the tools; "auto", "required" and objects act as auto`. Run with the openai SDK:
`tool_choice={"type":"function","function":{"name":"f"}}` on an output of prose gives `stop` and no call.
`docs/REDLITE_DEV59_TOOL_CALLS.md` lists it as a limit. Programs that get structured data through a forced tool cannot
use the server.

**Files:** S.h, `} rl_chat_request;`; S.c 918 `if (strcmp(key, "tool_choice") == 0)`, 1176
`jget(root, "tool_choice")`, 1403 `static void render_qwen4` and its end, 2414 `static void run_chat`, 2876
`const int off = effort &&`; `rl_chat_request_free`. Tests: `tests/test_native_server_qwen4.py`,
`tests/test_native_server_sdk.py`, `scripts/dev/qwen4_server_check.py`. Pages: `docs/REDLITE_DEV59_TOOL_CALLS.md`,
search `do not force a call`.

**Decisions**

1. `rl_chat_request` gets `char *forced_tool` (freed with the request). OpenAI:
   `{"type":"function","function": {"name":NAME}}`. Anthropic: `{"type":"tool","name":NAME}`. It is checked after the
   whole body is read, because `tool_choice` can come before `tools`. A name that is not in `tools`, or no tools: 400,
   `tool_choice names "NAME", which is not in tools`. An object without a name: 400,
   `tool_choice needs the name of a tool`. Both rules hold only for an object whose `type` is `function` (OpenAI) or
   `tool` (Anthropic). Every other object (`{"type":"auto"}`, `{"type":"any"}`, a type the core does not know) stays
   as today, `{"type":"none"}` on `/v1/messages` included.
2. Only the Qwen4 format forces. With the Qwen3 formats the name is checked and then the request is `auto`, as today.
   `required` and `any` stay `auto` everywhere: a prefix that ends in `<function=` cuts a token in the middle of the
   tool's name. Both sentences go on the dev59 page.
3. The generation prompt of a forced request is `<|im_start|>assistant\n<think></think><tool_call>\n` as protocol
   text, then `<function=NAME>\n` as a data span (`sb_data_end`). That is what the template renders later for a turn
   with no reasoning and one call. The system line `Reasoning effort is set to ...` keeps the request's effort: a
   changed first line would cost the whole reuse.
4. `run_chat` starts with `thinking = 0`, `capturing = 1` and `calls` = `<tool_call>\n<function=NAME>\n`.
5. Sampling: the non-thinking preset, because the answer has no thinking. In `handle_connection` the variable `off` is
   also 1 for a forced request; the effort itself does not change.
6. Only the first call is sent, also when `max_tokens` cut what follows it (K2's decision 4 is not for a forced
   request). Further calls and any rest are not sent. K2's log line says "sent as text", so this case has its own:
   `request %lu: %zu bytes after the forced call not sent: %s`.
7. When no whole call comes out, what goes to the client as text is what the model wrote, without the prefix; the log
   line shows the whole capture.
8. `count_tokens` counts the prefix, because it uses the same renderer.

**Steps**

- [ ] Before the server work, CPU only: with `redlite-qwen4 tokenize $MODEL --chat-json FILE`, a history with an
  assistant turn of empty reasoning and one call to `NAME`, then its tool result (the last turn may not be the
  assistant's), and the prefix of decision 3 tokenized alone with `--text` (a tool's name holds no control token, so
  the spans make no difference). The ids of the prefix must be the first ids of that turn. When they are not, stop and
  report: the next turn would never match the mark.
- [ ] `tests/test_native_server_qwen4.py`: `test_a_named_tool_is_forced`: `__prompt__` ends in the prefix, and its
  first line is the one of the same request without `tool_choice`; `__emit__` of
  `<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>` gives the call `read` with `{"path": "a.py"}` on
  both routes, streamed and not; an unknown name is a 400 with the message above; prose gives the prose as content,
  without the prefix, finish `stop`.
- [ ] `__params__` with the forced tool shows temperature 0.70 when the config has the preset; use the options that
  `test_non_thinking_preset_applies_when_the_effort_is_off` uses.
- [ ] Run: the first assertion fails because the prompt ends in `<think>`.
- [ ] Implement; all server tests; one SDK test per SDK with a named tool.
- [ ] `qwen4_server_check.py`: one forced call of its weather tool in the default checks: finish `tool_calls`, the
  name, arguments that parse and hold `city`. A second turn on it must reuse at least the prompt of the first
  (`cached_tokens`).
- [ ] Final checks, then as one locked job: `$GPU python3 scripts/dev/qwen4_server_check.py $MODEL --ple $PLE --mtp`,
  last line starting with `QWEN4 SERVER CHECK: YES`.
- [ ] Commit `dev89: a named tool_choice forces the call on Qwen4`.

**Must not change:** the prompt and the ids of every request without a named tool; `tool_choice: "none"`.

**Done when:** the tests, the check on the model and `LOCAL CI: PASS`.

**Not known:** how good the arguments are without thinking first.

## K8: `response_format` and `logprobs`: refuse instead of silence

**Source:** S2, part (a). **Size:** S. **GPU:** no. **Depends on:** the owner's answer; K7 first is better, because it
gives such programs another way. **Owner:** should a request for JSON output be refused?

- Option 1, refuse: 400 as below. A program that copes with prose today starts to fail, with a message that says why.
- Option 2, stay silent: nothing changes, and the limit is written under "Known limits" of
  `docs/REDLITE_DEV88_CLIENTS.md` (no page has a table of ignored fields today).
- When the owner says nothing: option 2 without any code, the package waits.

**What is wrong today.** `return jskip(j); /* model, user, ... are accepted and ignored */`. Run with the SDKs:
`chat.completions.parse` and `messages.parse` get a 200 and then raise `ValidationError ... Invalid JSON` in the
client's own code; `logprobs: true` ends in an `AttributeError`. That the features are missing is documented; that
they are accepted silently is not.

**Files:** S.c 941, search `are accepted and ignored`; 1194, search `output_config.effort names`. Tests:
`tests/test_native_server_tools.py`, `tests/test_native_server_anthropic.py`, `tests/test_native_server_sdk.py`.

**Decisions** (option 1)

1. OpenAI route: `response_format` null or `{"type":"text"}` as now; `json_object` and `json_schema`: 400,
   `response_format json_object is not supported by this server` (the same with `json_schema`); any other type: 400,
   `unknown response_format`. `logprobs: true`: 400, `logprobs is not supported by this server`; false and null as
   now.
2. Anthropic route: `output_config.format` is not refused, because Claude Code may send it for side requests such as
   titles (an inference of the dev88 study). One log line per request: `request N: output_config.format is ignored`.
   The parser has no number: it sets a flag in the request and `run_chat` writes the line.
3. Constrained output itself is not planned, see "Not planned".

**Steps**

- [ ] Tests first, one row per form above on both routes; they fail with `AssertionError: 200 != 400`.
- [ ] Implement; all server tests; SDK suite with one test per SDK (`BadRequestError` for openai's `parse`).
- [ ] Final checks. Commit `dev89: JSON output and logprobs are refused by name instead of ignored`.

**Must not change:** requests without these fields. **Done when:** the tests and the final checks pass.

**Not known:** which clients send `response_format` to this server today.

## K9: Times and draft counts in the core's log line

**Source:** S12, the log fields. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** none.

**What is wrong today.** `scripts/dev/agent_eval.py` reads the native server's times and drafts from lines of Q4 with
three patterns (`QN4`, `QN4_MTP`, `QN4_MTP2`): a changed word there makes the numbers disappear without an error. The
core's own line has no times and nothing says how long a request waited in the queue.

**Files:** S.h 89, `} rl_server_result;`; S.c 2541, search `prompt=%u cached=%u completion=%u finish=`, and 2489,
`client disconnected after`; Q4, search `result->completion_tokens = generated`; Q3, the same string; FAKE,
`static int fake_generate`; `scripts/dev/agent_eval.py` 315, `REQ = re.compile`. Tests:
`tests/test_native_server_clients.py`, `tests/test_agent_eval.py`.

**Decisions**

1. `rl_server_result` gets `double prefill_ms, decode_ms;` and `uint32_t drafts1, drafts2, kept1, kept2;`: first
   drafts, second drafts, and how many of each were kept. A backend that does not know leaves them 0. Q4:
   `prefill_ms`, `gen_ms`, `passes`, `three`, `kept`, `kept2`. Q3: its two times, and for its one-draft speculation
   `spec_cycles` and the drafts accepted.
2. The core's line gets, at its very end, after `finish=...` and the words in brackets:
   ` queued_ms=%.0f prefill_ms=%.0f decode_ms=%.0f`, and when `drafts1` is above 0 ` drafts=%u,%u kept=%u,%u`. At the
   end, because `REQ` stops at `finish=(\w+)`. The line `client disconnected after %u tokens` gets the same tail.
3. `queued_ms` is the time from the end of reading the request to the start of `generate`. It includes loading the
   model again after an idle unload.
4. Q4's own lines stay. `agent_eval.py` gets one new pattern beside the old ones; when a log holds at least one line
   with `queued_ms=`, `prompt_s`, `completion_s`, `draft_tokens` (first + second) and `draft_accepted` come from it,
   otherwise from the old patterns: old logs must stay readable. The record also gets `queued_s`.
5. No `timings` object in the answer and no `/metrics` route.

**Steps**

- [ ] `test_the_log_line_has_the_times`: FAKE with `--prefill-ms 200` and `--token-delay-ms 10`, a second request sent
  while the first runs. Match the whole line; the first has `prefill_ms` of at least 200, the second `queued_ms` of at
  least 200. FAKE fills the two times from its own clock.
- [ ] `tests/test_agent_eval.py`: a log text with a new line at depth 2 and an old log text give the expected
  `prompt_s`, `completion_s`, `draft_tokens`, `draft_accepted`; move the reading of the log out of `run_task` into
  `native_times(log: str) -> dict` for it.
- [ ] Run: the first fails because no line matches, the second with `has no attribute 'native_times'`.
- [ ] Implement; all server tests; `test_agent_eval.py`; both servers build; final checks.
- [ ] Commit `dev89: the core's log line carries the times and the draft counts of a request`.

**Must not change:** `usage` on both routes; the `REQ` pattern still matches; `result["prompt_s"]` for old logs.

**Done when:** the tests and the final checks pass. The first agent run after the merge must show `prompt_s` above 0.

**Not known:** nothing that matters.

## K10: A side request does not cost a long conversation its state

**Source:** S4. **Size:** M. **GPU:** the state check on the M4 Max, about 20 minutes (estimate). **Depends on:** C3
of dev88 (it changes the same functions; not merged on 2026-12-27). **Owner:** none.

**What is wrong today.** Read, not run: `prefill_stored` writes checkpoints only for a cold or restored prompt. A
conversation that grows in memory stores nothing more, and a request that does not match resets the state at once. So
a session that began at 20,000 tokens and grew to 80,000, then one title request, restores about 20,000 and reads
about 60,000 again. `docs/REDLITE_DEV87_STATE.md` states the limit. `q4_unload` already solves the same loss for the
idle unload. No kept log of a session shows a disk restore (about 40 logs, all with one client).

**Files:** Q4: `static void q4_unload`, `static void q4_state_store`, `static uint32_t q4_state_restore`, and in
`q4_generate` the block `if (!reused) {` with `rl_qwen4_metal_reset(c->m);`. `scripts/dev/qwen4_server_check.py`,
`def state_check`. New: `scripts/dev/session_interleave.py`.

**Decisions**

1. Measure first. `session_interleave.py LOG...` reads Q4's `prefill N tok (M cached...)` lines and prints, per log:
   requests, requests that kept less than half of the previous prompt although a later request came back to it, and
   the tokens read again. Run it on a server log of at least one working day with the owner's usual clients. **Stop
   rule:** fewer than 1 return in 50 requests, or fewer than 20,000 tokens read again a day: write the numbers on the
   result page and close the package without code.
2. New `static void q4_session_store(q4srv *c)`: rewind to the mark and store it, the second half of what `q4_unload`
   does. `q4_unload` keeps storing its history first and then calls it. `q4_generate` calls it before
   `rl_qwen4_metal_reset`, when a store is set, there is a mark, and the mark is at least 4096 tokens longer than the
   longest checkpoint of this conversation (`uint32_t on_disk` in `q4srv`: set by store and restore, 0 after a reset).
   `RL_QWEN4_SWITCH_MIN=N` replaces 4096, for the test.
3. Only the mark, the end of the last prompt, because that is the prefix the next turn extends. After an interrupted
   read there is no mark: nothing is stored.
4. Size: 50.7 KiB per token with `--mtp`. The only limit is the one `q4_state_store` has: a file above
   `--state-max-mib` (default 8192) is not written. A lower one, half of it, was considered and rejected: it is about
   81,000 tokens, and would leave out the longest conversations, where the gain is largest.
5. The trim after such a file can delete older checkpoints, the system prompt's among them: the check asserts what is
   left, and the page says it.
6. The log line of the store shows the size already; add the sum of bytes written since the start to it: a pair of
   sessions that alternate writes a new file at every switch.

**Steps**

- [ ] Decision 1, with a test of the script on a made-up log (`tests/test_session_interleave.py`). Commit it alone:
  `dev89: a script that counts how often sessions interleave on a server`. Apply the stop rule.
- [ ] Extend `state_check` with a sequence on a server of its own, `RL_QWEN4_SWITCH_MIN=512`: A1, A2 (A1 and its
  answer plus a long question), B, A3 (A2 extended). `cached_tokens` of A3 is at least the prompt of A2; its text
  equals the one of a server that never saw B; the system prompt's file is still there. It fails today: A3 restores
  only A1's checkpoint.
- [ ] Implement 2 to 6. `$GPU python3 scripts/dev/qwen4_server_check.py $MODEL --ple $PLE --state --mtp`, last line
  starting with `QWEN4 STATE CHECK: YES`; then the same command with `--unload` in place of `--state`, last line
  starting with `QWEN4 UNLOAD CHECK: YES`.
- [ ] Once by hand, no claim from one run: the time of one store at 40,000 tokens or more, from the log line.
- [ ] Final checks. Commit
  `dev89: the native Qwen4 server stores a grown conversation before another one replaces it`.

**Must not change:** a server without `--state-dir`; the files' format; the idle unload's files and their order.

**Done when:** the stop rule closed it, or both checks print YES and `LOCAL CI: PASS`.

**Not known:** the time of a 4 GiB store. The page's 60 to 115 ms for 419 MiB would give about 0.6 to 1.1 s.

## K11: A slow reader does not hold the worker, Ctrl-C does not wait for one

**Source:** S8. **Size:** M. **GPU:** no. **Depends on:** K6. **Owner:** none.

**What is wrong today.** `send_all` relies on `SO_SNDTIMEO`, which starts again at every `send`. Run with
`--write-timeout 2`: a client that read a 3.1 MB answer at 128 KiB/s held the only worker for 24.6 s, and the next
client waited 11.7 s. Ctrl-C waits for the same write, up to 30 s (`docs/ROADMAP.md`, "Next", item 5). On one Mac with
local clients this is rare: the package is worth it mainly for Ctrl-C.

**Files:** S.c 1556 `static int send_all`, 1672 `static ssize_t recv_by` (the model for the slices), 38
`RL_SERVER_BODY_BYTES_PER_S`, 2585 `static void ping_queued`, 3145 `SO_SNDTIMEO`; S.h 151 `write_timeout_s`. Tests:
`tests/test_native_server_clients.py`, search `--write-timeout`. Pages: `docs/REDLITE_DEV88_CLIENTS.md`, "Known
limits".

**Decisions**

1. `send_all(int fd, const char *p, size_t n, const send_limits *w)`, with
   `typedef struct { volatile sig_atomic_t *stop; double silence_ms, stop_ms; int no_wait; } send_limits;`. One limits
   object per `rl_server_run`, reached through the sink, the job or the reader's arguments; `ping_queued` has one with
   `no_wait = 1`, said explicitly and not read from the descriptor's flags. `send_response`, the error functions
   above it and `refuse` get the same pointer as a parameter. `turn_away` writes with its own `send` and stays.
2. Each round is one `send` with `MSG_DONTWAIT`. An event for a normal client therefore stays one system call. Only on
   `EAGAIN`: with `no_wait` the client counts as gone, as today; otherwise `poll` for `POLLOUT` in slices of at most
   250 ms that look at `*stop`.
3. Two limits, both from `write_timeout_s` (default 30): no byte taken for that long; and a debt: from the first
   `EAGAIN` of this call on the client must take 16 KiB/s (`RL_SERVER_BODY_BYTES_PER_S`) and may fall behind by
   `write_timeout_s`. A client that misses one is dropped as today.
4. After `*stop`: one second for what is being written, then the client is dropped.
5. `SO_SNDTIMEO` is no longer set.

**Steps**

- [ ] `test_ctrl_c_does_not_wait_for_a_client_that_stopped_reading`: default timeout, an answer of several MiB to a
  client that reads nothing, SIGINT once the write is blocked: exit within 2 s. It fails today (up to 30 s; give the
  test a limit of 10 s: `AssertionError: ... not less than 2`).
- [ ] `test_a_drip_reader_is_dropped`: `--write-timeout 8`, an answer of 6 MiB, not streamed, read at 4 KiB/s: the
  server drops it within 25 s, and a request that waited is answered. The echo server writes at most 1048576 tokens of
  3 bytes, so 6 MiB of plain text is not possible: send `__emit__:` and 1 MiB of the character U+0001, which the
  answer writes as six bytes each.
- [ ] `test_a_slow_but_steady_reader_is_served`: the same limits, 2 MiB at 128 KiB/s, complete. The limit is 8 and not
  2 because a steady reader on loopback leaves the sender without progress for up to 5.1 s after about 1 MiB of
  buffering (measured with plain sockets on the M4 Max, 2026-12-27).
- [ ] Implement; all server tests; the stage `storm` with three seeds, sanitized.
- [ ] By hand, the ThreadSanitizer run of `docs/REDLITE_DEV88_CLIENTS.md`: reports only on `g_stop`.
- [ ] Update "Known limits", and under "Entries for shared files" say that item 5 of the roadmap's "Next" is closed.
- [ ] Final checks. Commit `dev89: writes look at the stop flag and at how fast the client reads`.

**Must not change:** `test_native_server_clients.py`'s client that never reads is still dropped; pings of queued
requests never wait; `write_timeout_s` keeps its name and default.

**Done when:** the three tests, the storm and the final checks pass, on macOS and on the hosted Linux job.

**Not known:** how Linux splits a blocked send. The three tests above will say on the hosted job.

## Not planned

- **S10, `POST /v1/responses`:** a question the owner has already answered for dev88 (left out). It is a third
  protocol to keep in step, and the events Codex needs were not looked up. llama-server at the pin is reported to have
  the route.
- **S2 (b), constrained JSON output:** needs a design page first (who knows that the thinking ended, what happens with
  tools, how Q3's own speculative paths stay exact). A named tool (K7) covers part of the use.
- **The rest of S9** (`-1` forms, `top_p: 0`, more stop sequences, top-level `enable_thinking`): until a real client
  is shown to send them.
- **The `timings` object of S12:** nobody but the project's own evaluation asked for the times, and the log serves it.
- **S3 for `required` and `any`:** the prefix would cut a token in the middle of the tool's name; after K7 has shown
  that forcing works.
- **S11's ThreadSanitizer build in CI:** needs the decision on the stop flag's type first (K6, decision 6).

## Every item of the lens

| Item | Closed by |
| --- | --- |
| S1 tool arguments behind `$ref`, `anyOf`, `enum` | K1 |
| S2 `response_format`, `output_config.format`, `logprobs` | (a) K8; (b) not planned |
| S3 forced tool | K7 (named tool); `required` and `any` not planned |
| S4 a side request and the state | K10 |
| S5 one stray byte loses the calls | K2 |
| S6 the marker in prose | K3 |
| S7 retry advice and request id | K4 |
| S8 slow readers | K11 |
| S9 "no value" and "no limit" forms | K5 (null or missing `content`); the rest not planned |
| S10 `/v1/responses` | not planned |
| S11 the fuzz and the threads | K6; the ThreadSanitizer build not planned |
| S12 times | K9; the `timings` object not planned |
