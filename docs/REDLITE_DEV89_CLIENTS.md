# dev89: what agent clients get from the native servers

Track K of [the dev89 plan](REDLITE_DEV89_PLAN_K_CLIENTS.md). One section per work package, then the scope boundary and
the entries for the shared files. Typed tool arguments (K1) are in
[REDLITE_DEV89_FIRST_FIXES.md](REDLITE_DEV89_FIRST_FIXES.md), section 2.

## K2: one bad byte no longer loses the good tool calls of a turn

The server core accepted a captured answer as tool calls only when all of it was whole calls. Anything else went to the
client as text with `finish_reason` `stop`, which an agent takes for the end of its task. Each case below was written
by the echo backend and failed before the change. No run with a model in the kept logs shows one: possible, not
observed. Release 0.11.0 has the same parser (read in its source, not run).

| The model writes | What the client gets now | Test (`tests/test_native_server_tools.py`) |
| --- | --- | --- |
| a call, then `Done.` | the call, `tool_calls`, and the text as content | `test_text_after_a_call_keeps_the_call` |
| a call, then an unfinished one | the first call, and the unfinished text as content | `test_an_unfinished_second_call_keeps_the_first` |
| `</tool_call>` inside a value | the call, with the whole value | `test_markers_inside_a_value` |
| `</parameter>` on a line of its own inside a value, or before HTML (XML) | the call, with the whole value | the same |
| 17 calls | the first 16, and the 17th as content | `test_seventeen_calls_send_sixteen` |

Two reviews of the change found that it ran a call that had lost a tag, with the whole next call inside its argument:
first with the next call on the following line, then with a line of prose, a doubled `<tool_call>` or a next call
without its `<tool_call>` between them. Those answers were text before the change and are text now
(`test_a_call_that_lost_a_tag_does_not_run_into_the_next`).

**Open, and worse than before the change.** A value that quotes a whole call ends the call at the quote. Seen on the
echo backend (XML), a `write` whose content is `Example:`, a whole `bash` call with `ls`, then `The end.`:

| Parser | What the client gets |
| --- | --- |
| before the change | no call; the whole answer as text, `stop` |
| now | `write` with the content cut inside the quoted call, the rest as text, `tool_calls` |
| now, a second quoted call with `rm x` | that `write`, and `bash` with `rm x` as a call of its own |

So a file can be written half, and a command the model only quoted can be run. This follows the plan's decisions 2
and 10. The correction, no call at all when the text after the calls holds a call marker, is a separate task and is not
in this branch: K2 should not reach `main` without it.

The rules, for both routes, with and without a stream:

- The calls are the whole ones the captured answer begins with, 16 at most. What follows the last of them is content,
  as written, its leading newline included; white space alone is dropped. The log says how much:
  `request N: B bytes after C tool call(s) sent as text: ...`.
- The request's stop sequences, which are not looked at while a call is captured, cut that text. The finish reason
  stays the one of the calls.
- When `max_tokens` cut the answer and text is left after the calls (after the stop sequences), no call is sent: all of
  it is text and the finish reason is `length`. An agent must not run the first of two calls when the second was cut
  (`test_a_cut_after_a_call_runs_no_call`).
- An XML call ends at the first `</tool_call>` that `</function>` stands before. It never runs past a `<function=`
  that follows its first `</tool_call>`: a call that lost `</function>`, or `</parameter>` and `</function>`, before
  another call is not whole, so it and what follows it are content. This goes beyond the plan's decision 7.
- An XML value ends at the first `</parameter>` followed by `<parameter=`, `</function>` or `<KEY>`, KEY a property of
  the tool's schema. The search has a budget for each call (`VALUE_MAX_LOOKS`, 16 million bytes scanned and compared);
  past it the first `</parameter>` counts. A property's name is compared only as far as it matches, so a long name
  costs nothing by itself. An answer of about 90 KB with 4000 short-form parameters and 4000 closing tags, on a tool
  with 200 properties, took 1.8 s with the budget taken out and 0.03 s with it (echo backend built with `-O2`, M4 Max
  48 GiB, 2026-12-27; `test_many_closing_tags_are_parsed_in_time`).
- A JSON call ends after its JSON value.
- Where none of these is found, the first closing tag counts, as before.

What this accepts:

- The text after the calls reaches the client before them, on both routes. The replayed turn is then not what the model
  wrote, and the next request cannot extend the state: by the code, both real servers go back to the mark they leave
  after a prompt (Qwen3-Next only with one slot). Not measured.
- A value that holds a whole `</function>`, a newline and `</tool_call>` still ends the call there (see "Open" above).
  A value that holds `</tool_call>` and, anywhere after it, `<function=`, without `</function>` before the first
  `</tool_call>`, makes the call not whole: it is content, as before.
- A call that lost its `</tool_call>` as well, so that the first one in the answer is the next call's, still takes that
  call in and is sent. What is sent depends on what else it lost:
  - `</parameter>` too: the next call is inside its argument, before the change as now;
  - `</function>` and `</tool_call>` only: before the change the argument was right (`pwd`) and the next call became a
    second argument, `tool_call`; now the whole next call is inside the argument. Seen on the echo backend.
- A change for the short form (`<KEY>`) of a parameter the tool does not declare: it no longer ends a value before it
  that is closed by `</parameter>`. Seen on the echo backend, before and after:
  - closed by `</parameter>`, it is now part of the value before it; before, it was an argument of its own;
  - closed by `</KEY>`, it is read as before when it is the last parameter. When a `<parameter=...>` closed by
    `</parameter>` follows it, the value before now runs on to that one, and both parameters are inside it: an argument
    the tool declares can be lost.

  A tool the request does not declare has no declared parameter, so `<q>1</parameter><r>2</parameter>` was two
  arguments and is now one. Whether to take any `<KEY>` when the tool or its properties are not declared would change
  the plan's decision 8: left to the plan's owner.

The fuzz's live stage has nine more scripted outputs: text after a call and an unfinished second call in both formats,
`</tool_call>` inside a value in both, `</parameter>` inside a value (XML), and a call that lost a tag before a good
one, with and without prose between them (XML).

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 191 tests, 15 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz --stage live`, and an ASan and UBSan build of the echo server and
the fuzz (the tool tests, the fuzz, and its live stage with three more seeds).

## K3: a literal `<tool_call>` in prose does not stop the stream

With tools in the request, the server core captured everything from the first `<tool_call>` on. A model that only
named the marker was silent from there to the end of its answer, and one newline before the marker was lost.

A probe on the echo backend (XML format, 10 ms per 3-byte token, `The tag`, a newline, `<tool_call> opens a call. `
and 900 more bytes, with a stream; the script and its output are kept outside git, in `.deps/dev89/K3/`), on 2026-12-27
on the Apple M4 Max 48 GiB:

| Server core | Chunks with a `content` field | Longest silence | Whole stream |
| --- | --- | --- | --- |
| before this step (`e7766ff`) | 5 | 4.340 s | 4.37 s |
| with it | 310 | 0.056 s | 4.39 s |

The rules, for both routes:

- A `<tool_call>` starts a call only when `{` (the JSON format) or `<function=` (both XML formats) follows it, white
  space aside. Otherwise the marker is text, and the next one is looked for.
- While the bytes do not say which, the marker and what follows it wait. The text before it goes out, by the old rule
  for white space, and a ping goes out where pings are on.
- A text marker and what follows it pass the request's stop sequences like any text. Stop sequences are not looked for
  behind an undecided marker.
- A stop sequence that ends with the marker does not count before the marker is known to be text. The plan says the
  stop scan looks at the bytes up to the end of the marker; it leaves out the marker's last byte. With that byte in,
  `test_stop_that_ends_where_the_opening_of_a_tool_call_ends` fails (two subtests: the answer ended at the stop
  sequence and the call was lost).
- An answer that ends undecided is sent as text, its newline included, with no log line. A stop sequence inside those
  last bytes is not applied: `a <tool_call>` with the stop sequence `<tool_call>` arrives whole, as the unparsed text
  did before.
- Requests without tools are not looked at.

Every answer that gave calls before gives the same calls now. What changes beyond prose:

- **A quoted call after a mention of the marker is now run.** Seen on the echo backend (XML): ``The `<tool_call>` tag
  wraps a call. Example:`` and then a whole `bash` call with `ls` was all text before, and is now that call. A quoted
  call with no mention before it was already run before. This follows the plan's decisions 1 and 4; the correction of
  the open point under K2 looks at the text after the calls and does not reach it.
- A doubled `<tool_call>` before a call: the first is content and the call is sent. Before, all of it was text.
- A marker that `{` or `<function=` does follow is captured as before, also in prose: the stream is silent from there.

Tests in `tests/test_native_server_tools.py`: a marker in prose is streamed; a call after it is a call; a call cut at
every byte still parses; an answer that ends after a marker is text; stop sequences around an undecided marker.
`test_client_and_model_text_is_escaped_in_the_log` wrote a marker followed by an escape byte, which is text now: its
output has `<function=` after the marker, so that the log line it checks is still written. The fuzz has one more
scripted output, a marker in prose.

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 196 tests, 15 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check redlite
tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests, the fuzz,
and its live stage with seeds 1, 2 and 3).

## K4: retry advice and a request id on every answer

Before this change only the 503 of a server with no free reader carried `Retry-After`, no answer carried an id and a
refusal's log line had no request number. The study behind the plan ran both official SDKs against the echo backend:
on a full queue 3 requests in 1.3 to 1.4 s and then the error, and with a model that cannot be loaded 3 loads for one
`create()`.

- Every final answer, on every route, carries `request-id: req_N` (Anthropic's SDK reads it) and `x-request-id: req_N`
  (OpenAI's). N is the number in the server's log lines. It is taken by every connection, health checks included, and
  starts at 1 again when the server starts.
- An Anthropic error, as a body or as an `error` event, also has `"request_id":"req_N"` beside `error`. OpenAI's error
  bodies are unchanged.
- A refusal's log line ends with ` (request N)`, before the count of dropped lines.
- The full queue's 503 has `Retry-After: 5`: by the plan's reading of their source, the two retries of the SDKs then take about 10 s.
  The 503 of a server with no free reader keeps `Retry-After: 1`.
- A model that could not be loaded and a generation that failed with 500 have `x-should-retry: false`, also when the
  backend failed because it ran out of memory. No other answer has it: the server core's own out-of-memory 500s (while
  it reads or queues a request, or builds an answer that is not streamed) and those of `count_tokens` do not.
- A stream that was pinged while it waited has its 200 already: it gets the `error` event, with the id headers that
  went out with the first ping and with neither `Retry-After` nor `x-should-retry`.

- Two requests that the worker does not run now have a log line with their number: `request N: the model could not be
  loaded` (the reason is on the `model load failed` line before it) and `request N: not answered, the server is shutting
  down`, for a request still queued at shutdown. The plan does not ask for these lines; the message of that 500 sends
  the user to the log.

Status codes, messages and the existing fields of every body are unchanged.

Tests: `test_every_answer_has_a_request_id`, `test_each_request_in_flight_has_its_own_id` (a stream pinged while it
waits, `/health` and the request ahead of them, on both routes) and `test_retry_advice`
(`tests/test_native_server_clients.py`), the failed load in `tests/test_native_server_idle.py`, the full readers, and for each SDK
`test_a_model_that_cannot_be_loaded_is_not_retried` (`tests/test_native_server_sdk.py`). Three older tests were changed:
the one that compares two raw streams leaves the id out, the one on dropped log lines expects the request number, and
the one on an answer cut by a shutdown also checks that its 503 has no `x-should-retry`.

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 201 tests, 17 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check redlite
tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests, the fuzz,
and its live stage with seeds 1, 2 and 3). The two SDK tests were not run here: the SDKs are not installed, so they
were skipped, and they have not been seen to fail before the change.

## K5: an assistant or tool message without content is empty text

On `/v1/chat/completions`, an assistant message with `reasoning_content` and neither `content` nor calls, and a tool
message with `content` null or missing, were a 400. A client sends its history again with every request, so every
later request of that conversation would have failed too. No client was seen doing it.

- For `assistant` and `tool`, a missing or null `content` is the empty string. The rendered prompt is the one of the
  same history with `"content": ""`.
- For `user`, `system` and `developer` it stays a 400, now with the words
  `every message needs "content" (only an assistant or tool message may leave it out)`.
- A content that is not a string, an array or null is refused as before.
- `/v1/messages` is unchanged: it took a `tool_result` without content before this change.
- A repeated `content` key: the last value now counts, for every role. Before, a `null` anywhere in the message was a
  400 for every role but assistant, and a string followed by `null` (assistant) or by `[]` (any role) stayed. So `null`
  followed by a string on a user, system, developer or tool message was a 400 and is now accepted.

Tests: `test_an_empty_assistant_or_tool_message_is_accepted` (`tests/test_native_server_tools.py`): four histories on
the three tool formats (JSON, XML, Qwen4), and one `/v1/messages` case. Before the change nine of the twelve failed
with `400 != 200`; the assistant message with `content: null` and no calls was already accepted.
`test_the_other_roles_need_content_and_a_repeated_key_counts_last` pins the refusal and its words for user, system and
developer, and the last value of a repeated key. The server's selftest row for a user message with null now looks for
`content`, and the fuzz has one more seed with these forms.

Run on 2026-12-28 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 203 tests, 17 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check redlite
tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests, the fuzz
and the echo server's selftest).

The rest of the study's item (`seed: -1`, `top_k: -1`, `max_tokens: -1`, `top_p: 0`, more than four stop sequences, a
top-level `enable_thinking`) is not built: no client was shown to send those forms.

## K9: times and draft counts in the core's log line

`scripts/dev/agent_eval.py` read the native server's times and drafts from lines of `redlite-qwen4-server` with three
patterns, so a changed word there made the numbers disappear without an error. The core's own line had no times, and
nothing said how long a request waited.

The line of a request, on both native servers, now ends with, for example (made-up numbers):

```
request 3: prompt=812 cached=640 completion=93 finish=stop queued_ms=1 prefill_ms=240 decode_ms=1210 drafts=60,21 kept=44,12
```

The line `client disconnected after N tokens` has the same tail. A failed request's line has none.

- `queued_ms`: from the request read and parsed to the start of the generation. It includes loading the model again
  after an idle unload.
- `prefill_ms`, `decode_ms`: the backend's two times, 0 where it does not know. Both real servers give the values their
  own lines print.
- `drafts=first,second kept=first,second`: only when a first draft was made. `redlite-qwen4-server`: its passes, its
  three-token passes and the drafts kept. `redlite-server`: its one-draft speculation's cycles and accepted drafts, with
  0 for the second.
- The new words come after `finish=...` and the words in brackets, so the older pattern `REQ` of `agent_eval.py` still
  matches. `usage` is unchanged, and there is no `timings` object and no `/metrics` route.

`agent_eval.py` reads the log in `native_times`. With at least one such line, `prompt_s`, `completion_s`,
`draft_tokens` (first and second), `draft_accepted` and the new `queued_s` come from these lines, each a sum over the
task's requests; otherwise from the old patterns, so old logs read as before. A run against `redlite-server` gets these
numbers too now; before, that server's lines matched no pattern. The pattern wants the whole start of the line, because
other lines of the log quote the model. The server's `/metrics` numbers still come first where there are any
(llama-server).

Tests: `test_the_log_line_has_the_times` (`tests/test_native_server_clients.py`) and
`test_times_and_drafts_come_from_the_cores_line_or_from_the_old_lines` (`tests/test_agent_eval.py`); both failed before
the change, the first because no line matched, the second with `has no attribute 'native_times'`. The echo backend times
its two loops with its own clock. It also has a new special content, `__drafts__`, which the plan does not name: it
reports fixed draft counts, so that the core's `drafts=... kept=...` words are tested against what a backend sets.

Run on 2026-12-28 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 204 tests, 17 skipped), `test_agent_eval.py` (24 tests), `scripts/build_server.sh` with its
selftest and fuzz, `scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`,
`ruff check redlite tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all
server tests, the fuzz and the echo server's selftest).

**Not seen:** a line written by `redlite-server` or `redlite-qwen4-server` with a model; their new assignments are
compiled and were not run. The plan asks that the first agent run after the merge show `prompt_s` above 0: open.

## Scope boundary

- **Implemented:** the rules above, in the server core that both native servers share. For K9 also the two times and the
  draft counts in the two real servers, and the reading of them in `scripts/dev/agent_eval.py`.
- **Tested without a model:** with the echo backend and the server fuzz only; K9's reading of the log with made-up log text.
- **Not run:** no model and nothing on the GPU; `scripts/dev/local_ci.sh`, `make test`, `make native` and
  `make sanitize` (left to the end of the chain); the OpenAI and Anthropic SDK suite, K4's two SDK tests with it. For
  K5 and K9 too, the final checks and the SDK suite were not run here (`scripts/dev/sdk_venv.sh` downloads from PyPI).
- **K4's SDK acceptance is open.** The hosted CI does not run that suite either: it installs neither SDK, so its tests
  are skipped there and nothing fails. It has to be run by hand before the merge (`bash scripts/dev/sdk_venv.sh`, which
  downloads from PyPI, then `test_native_server_sdk.py` with `.deps/venv-sdk/bin/python`). Until then one load for one
  `create()` with the SDKs' default retries has not been seen, nor the three loads without this change.
- **Not known:** how often a model writes any of these, or the marker in prose; whether llama.cpp's parser ends a value
  at the same places; how often a queue of 16 fills (the plan found no such refusal in the logs it searched); which
  real client sends an assistant or tool message without content.

## Entries for shared files

`CHANGELOG.md`, under Unreleased:

> **A tool call is no longer lost to what surrounds it (dev89).** In both native servers, an answer with whole tool
> calls followed by anything else (text, an unfinished call, more than 16 calls) went to the client as text with
> `finish_reason` `stop`. The whole calls are now sent, the rest as content; a call is not sent when `max_tokens` cut
> what follows it. A lone `</tool_call>` or `</parameter>` inside a value no longer ends the call or the value
> (`docs/REDLITE_DEV89_CLIENTS.md`). Tested without a model. A value that quotes a whole call still ends the call
> there, and the cut call and the quoted ones are now sent: to be corrected before this is released.

> **A request id on every answer, and advice on retrying (dev89).** Both native servers send `request-id` and
> `x-request-id` (`req_N`, the number in the log), Anthropic errors have `request_id`, and a refusal's log line ends
> with the number. A full queue answers with `Retry-After: 5`; a model that cannot be loaded and a failed generation
> with `x-should-retry: false` when the answer has not started yet (a stream that is already open gets the error event
> only). Tested without a model.

> **A `<tool_call>` named in prose no longer stops the stream (dev89).** In both native servers a marker starts a tool
> call only when `{` or `<function=` follows it; otherwise it is streamed as text. A whole call quoted after such a
> mention is now run; it was text before. Tested without a model.

> **A message without content no longer ends a conversation (dev89).** In both native servers, an assistant or tool
> message with a missing or null `content` is empty text on `/v1/chat/completions`; it was a 400 for a tool message,
> and for an assistant message with neither content nor calls. Tested without a model.

> **Times in the server's log (dev89).** In both native servers the line of a request ends with `queued_ms`,
> `prefill_ms`, `decode_ms` and, with speculation, `drafts=` and `kept=`; `scripts/dev/agent_eval.py` reads them and
> records `queued_s` too. Tested without a model.

`CLAUDE.md`, item 5 of *Architecture*, after the tool arguments of the two XML formats:

> Tool calls in the output (dev89): `parse_tool_calls` returns the whole calls the captured answer begins with and where
> they end; the rest is content, and `max_tokens` with a rest sends no call. `call_end` and `value_end` decide where a
> call and an XML value end: a lone closing tag inside a value does not, and an XML call never runs past a `<function=`
> that follows its first `</tool_call>`.
> `value_end` has a budget per call (`VALUE_MAX_LOOKS`).
> `sink_emit` captures from a marker only when `call_follows` sees `{` or `<function=` after it; an undecided marker
> waits in `pending`, and `scan_from` skips the markers that were text.

`CLAUDE.md`, item 5 of *Architecture*, after the threads:

> Request ids (dev89): `answering`, thread-local, holds the number of the request the thread writes for
> (`handle_connection`, the worker, `ping_queued`, `turn_away`); a new thread that writes an answer must set it.
> `send_response` and `sse_headers` send it as `request-id` and `x-request-id`.

`CLAUDE.md`, item 5 of *Architecture*, after the request ids:

> Log line (dev89): a request's line ends with ` queued_ms= prefill_ms= decode_ms=[ drafts=a,b kept=c,d]`, from
> `rl_server_result` (a backend that does not know leaves 0); `QN_CORE` of `scripts/dev/agent_eval.py` reads exactly that
> line, so a change of its words must change the pattern. New words go at its end (`REQ` stops at `finish=`).

`docs/README.md`, in the table:

> | [REDLITE_DEV89_CLIENTS.md](REDLITE_DEV89_CLIENTS.md) | What agent clients get from the native servers (dev89): tool calls kept when text or an unfinished call follows them, closing tags inside a value, a marker in prose, request ids and retry advice, messages without content, times in the log |

`docs/ROADMAP.md` and `docs/WHAT_DID_NOT_WORK.md`: nothing.
