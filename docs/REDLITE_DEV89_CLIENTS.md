# dev89: what agent clients get from the native servers

Track K of [the dev89 plan](REDLITE_DEV89_PLAN_K_CLIENTS.md). One section per work package, then the scope boundary
and the entries for the shared files. Typed tool arguments (K1) are in
[REDLITE_DEV89_FIRST_FIXES.md](REDLITE_DEV89_FIRST_FIXES.md), section 2.

## K2: one bad byte no longer loses the good tool calls of a turn

The server core accepted a captured answer as tool calls only when all of it was whole calls. Anything else went to
the client as text with `finish_reason` `stop`, which an agent takes for the end of its task. Each case below was
written by the echo backend and failed before the change. No run with a model in the kept logs shows one: possible,
not observed. Release 0.11.0 has the parser of before the change (read in its source, not run).

| The model writes | What the client gets now | Test (`tests/test_native_server_tools.py`) |
| --- | --- | --- |
| a call, then `Done.` | the call, `tool_calls`, and the text as content | `test_text_after_a_call_keeps_the_call` |
| `</tool_call>` inside a value | the call, with the whole value | `test_markers_inside_a_value` |
| `</parameter>` on a line of its own inside a value, or before HTML (XML) | the call, with the whole value | the same |
| 17 calls | the first 16, and the 17th as content | `test_seventeen_calls_send_sixteen` |

### What the first implementation did, and what replaced it

The first implementation followed the plan: it kept the whole calls an answer begins with, sent them, and sent
whatever came after them as content. Its reviews found calls that must not be sent. Two of them were defects of the
plan's decisions, seen on the echo backend (XML):

| The model writes | Before K2 | First implementation | Now |
| --- | --- | --- | --- |
| a `write` whose content is `Example:`, a whole `bash` call with `ls`, then `The end.` | all of it as text | `write` with the content cut inside the quoted call; with a second quoted call, `rm x`, that one as a call of its own | all of it as text |
| a call that lost `</function>` and `</tool_call>`, then a whole call | the first with its right argument and a second, invented argument `tool_call` made of the next call | the first with the whole next call inside its argument | all of it as text |

So a file could have been written half, and a command the model only quoted could have been run. Nothing in this
output format escapes a marker inside a value, so what is broken after a call is the only sign that the call may have
been cut. The correction of 2026-12-28 replaces the plan's decision 2, and decision 5 where they differ:

- **The text after the last whole call decides.** When it holds `<tool_call>`, `</tool_call>`, `<function=`,
  `</function>`, `<parameter=` or `</parameter>`, anywhere and in exactly these bytes, no call of the turn is sent.
  All of it is text, on the path of an answer without a whole call: the same log line (`unparsed tool call`), and the
  finish reason of a turn without calls. The rule is the same for the three tool formats. Calls beyond the 16th are
  read too, to find where the last one ends. The text is judged as the model wrote it, before a stop sequence cuts it.
- **Without a marker there**, the calls are sent, 16 at most, and what follows the last one sent is content, as
  written, its leading newline included; white space alone is dropped. The log says how much: `request N: B bytes
  after C tool call(s) sent as text: ...`. The request's stop sequences, which are not looked at while a call is
  captured, cut that text. The finish reason stays the one of the calls.
- **A `</parameter>` that `<tool_call>` follows**, white space aside, ends the value (XML formats), and a
  `<tool_call>` where a parameter should begin makes the call not whole.
- **A value never runs from its first `</parameter>` past a `<function=`** to a later one (XML formats): it ends at
  the first, as before K2. So a call that lost `</function>` and `</tool_call>` is not whole either when prose stands
  before the next call, or when the next call has no `<tool_call>` of its own. The last review of this correction
  found both: they were text before K2, and the branch sent them with the next call inside the argument.

Two earlier reviews had found that a call that lost one closing tag was run with the whole next call inside its
argument. Those answers were text before K2 and are text now, also after a whole call
(`test_a_call_that_lost_a_tag_does_not_run_into_the_next`).

### The other rules

They hold for both routes, with and without a stream:

- When `max_tokens` cut the answer and text is left after the calls (after the stop sequences), no call is sent: all
  of it is text and the finish reason is `length`. An agent must not run the first of two calls when the second was
  cut (`test_a_cut_after_a_call_runs_no_call`).
- An XML call ends at the first `</tool_call>` that `</function>` stands before. It never runs past a `<function=`
  that follows its first `</tool_call>`: a call that lost `</function>`, or `</parameter>` and `</function>`, before
  another call is not whole. This goes beyond the plan's decision 7.
- An XML value ends at the first `</parameter>` followed by `<parameter=`, `</function>`, `<tool_call>` or `<KEY>`,
  KEY a property of the tool's schema; at its very first `</parameter>` when `<function=` stands between the two.
- That search has one budget for all the calls of an answer (`VALUE_MAX_LOOKS`, 16,777,216). It pays for every byte
  walked from the start of a value to its first `</parameter>`, from there to the next one and so on, or to the end of
  the call when there is no other, and for every property name compared: one, and one for each byte that matches. When
  it is spent, a value ends at its first `</parameter>`, as before K2. What it does not stop: the way to that first
  `</parameter>`, walked once for each value as before K2, and the look for `</KEY>` of a short form, which is not
  counted and goes no further than that. The look for `<function=` is not counted either: it is made once for a value,
  over bytes already paid for. An answer with very many short parameters closed by `</KEY>` and a far
  `</parameter>` therefore still costs the square of its length.
- A JSON call ends after its JSON value.
- Where none of these is found, the first closing tag counts, as before.

With the first fix's budget, an answer of about 90 KB with 4000 short-form parameters and 4000 closing tags, on a tool
with 200 properties, took 0.03 s, and 1.8 s with the budget taken out (echo backend built with `-O2`, M4 Max 48 GiB,
2026-12-27). The budget was one for each call then, and did not count the way from the last `</parameter>` to the end
of the call.

### Accepted

- Text after a call that names one of the six markers (`Done, see </parameter>.`) turns the turn into text, and so
  does a second call that is not finished. Both were so before K2. The plan's second example of what was wrong, a call
  followed by an unfinished one, therefore stays as it was (`test_a_marker_named_after_a_call_sends_no_call`,
  `test_an_unfinished_second_call_sends_no_call`).
- A value that really holds `</parameter>` and then `<tool_call>` turns its turn into text. Before K2 every
  `</parameter>` ended a value.
- A value that really holds `</parameter>` and then `<function=`, with no `</parameter>` between them that ends the
  value by the rule above, ends at its first `</parameter>`, as before K2, and the turn is text unless what follows
  reads as another parameter.
- A value that holds a whole `</function>`, a newline and `</tool_call>` still ends the call there; its own closing
  tags then follow, so the turn is text. A value that holds `</tool_call>` and, anywhere after it, `<function=`,
  without `</function>` before the first `</tool_call>`, makes the call not whole.
- The text after the calls reaches the client before them, on both routes. The replayed turn is then not what the
  model wrote, and the next request cannot extend the state: by the code, both real servers go back to the mark they
  leave after a prompt (Qwen3-Next only with one slot). Not measured.
- **A function the request did not declare** still goes to the client as a call, as before. A client answers it with
  an error result and the model corrects itself; as text it would end an agent's turn.
- A change for the short form (`<KEY>`) of a parameter the tool does not declare: it no longer ends a value before it
  that is closed by `</parameter>`. Seen on the echo backend, before and after:
  - closed by `</parameter>`, it is now part of the value before it; before, it was an argument of its own;
  - closed by `</KEY>`, it is read as before when it is the last parameter. When a `<parameter=...>` closed by
    `</parameter>` follows it, the value before now runs on to that one, and both parameters are inside it: an
    argument the tool declares can be lost.

  A tool the request does not declare has no declared parameter, so `<q>1</parameter><r>2</parameter>` was two
  arguments and is now one. Whether to take any `<KEY>` when the tool or its properties are not declared would change
  the plan's decision 8: left to the plan's owner.

### Known limits

- **A whole call that the model only quotes at the top level of its answer**, not inside a value, with no marker after
  it, is sent as a call. Two examples, each with a whole `bash` call with `ls` where `CALL` stands:
  - `For example:`, `CALL`, `That is all.`: text before K2, because something followed the call. With nothing after
    it, it was sent before K2 too.
  - ``The `<tool_call>` tag wraps a call. Example:``, `CALL`: text before K3, because a marker stood in the prose
    before it.

  No parser of this format can tell a quoted call from a call. The two earlier behaviours protected by accident and
  only in part, and losing a real call that follows a remark is what K2 and K3 were made to end
  (`test_a_quoted_whole_call_at_top_level_is_a_call`).
- **A call that lost its closing tags in another way than above still takes the next call into an argument and is
  sent**, seen on the echo backend, the same before K2 and now but for the last case:
  - without `</parameter>`, `</function>` and `</tool_call>`: the value runs on to the one of the next call;
  - without `</function>` and `</tool_call>`, when a tag such as `<b>` that is not closed follows its `</parameter>`:
    the tag is read as the short form of a parameter, and that invented argument takes the next call;
  - without `</parameter>` and `</tool_call>`, with `</function>` still there;
  - without `</function>`, when the next call lost its `<function=NAME>` line: all of it was text before K2. The last
    review found these two by taking every set of one or two tags out of two adjacent calls; no test pins them.

  Nothing is broken after such a call, and a value may hold `<function=`. Open, for the plan's owner
  (`test_a_call_that_lost_its_tags_another_way_takes_the_next_one`).
- **A value that quotes parameters can be cut, and its call is still sent** (XML formats). A quoted `</parameter>`
  with `<parameter=` or a declared `<KEY>` after it ends the value, as the plan's decision 8 says. The rest of the
  value then goes into an argument the model did not write, or replaces one when a key comes twice. When a later
  quoted `</parameter>` has plain text after it, that argument runs on to the value's own closing tag: nothing is
  broken after the call, and the call is sent. A `write` with the path `a.txt` and this content
  (seen on the echo backend):

  ```
  Use:
  <parameter=x>
  1
  </parameter>
  <parameter=y>
  2
  </parameter>
  The end.
  ```

  is sent with the content `Use:`, `<parameter=x>`, `1`, and an invented argument `y` that holds `2`, `</parameter>`,
  `The end.`: a file with half its content. Before K2 this answer was text, so here K2 is worse than what it replaced.
  Open, for the plan's owner (`test_a_value_that_quotes_parameters_is_cut_and_sent`).

### Tests

New on 2026-12-28, besides those named above: a value cut at an example call, with one and with two quoted calls; a
call that lost both closing tags, directly before a whole call, with prose between them, before a call without its
`<tool_call>`, and after a whole one; the three known limits; text without a marker cut by `max_tokens`; a marker
behind a stop sequence; a marker after 16, 17 and 19 whole calls; the budget, by what is compared, by what is
scanned, and as one for two calls. The first two run
on both XML formats (Qwen3-Coder and Qwen4). The fuzz's live stage has thirteen more scripted outputs than before K2:
text after a call and an unfinished second call in both formats, `</tool_call>` inside a value in both, `</parameter>`
inside a value (XML), a call that lost a tag before a good one, with and without prose between them (XML), a value cut
at an example call and a call that lost both closing tags, with and without prose after it (XML), and a marker after
17 calls (JSON).

Run on 2026-12-28 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: see "Runs of the whole branch".

## K3: a literal `<tool_call>` in prose does not stop the stream

With tools in the request, the server core captured everything from the first `<tool_call>` on. A model that only
named the marker was silent from there to the end of its answer, and one newline before the marker was lost.

A probe on the echo backend (XML format, 10 ms per 3-byte token, `The tag`, a newline, `<tool_call> opens a call. `
and 900 more bytes, with a stream; the script and its output are kept outside git, in `.deps/dev89/K3/`), on
2026-12-27 on the Apple M4 Max 48 GiB:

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
- A stop sequence that begins at or inside the marker and ends with it does not count before the marker is known to be
  text; one that begins before the marker still wins, as before. The plan says the stop scan looks at the bytes up to
  the end of the marker; it leaves out the marker's last byte. With that byte in,
  `test_stop_that_ends_where_the_opening_of_a_tool_call_ends` fails (two subtests: the answer ended at the stop
  sequence and the call was lost).
- An answer that ends undecided is sent as text, its newline included, with no log line. A stop sequence inside those
  last bytes is not applied: `a <tool_call>` with the stop sequence `<tool_call>` arrives whole, as the unparsed text
  did before.
- Requests without tools are not looked at.

Every answer that gave calls before gives the same calls now. What changes beyond prose:

- **A quoted call after a mention of the marker is now run.** Seen on the echo backend (XML): ``The `<tool_call>` tag
  wraps a call. Example:`` and then a whole `bash` call with `ls` was all text before, and is now that call. A quoted
  call with no mention before it was already run before. This follows the plan's decisions 1 and 4 and is accepted:
  see the known limits under K2.
- A doubled `<tool_call>` before a call: the first is content and the call is sent. Before, all of it was text.
- A marker that `{` or `<function=` does follow is captured as before, also in prose: the stream is silent from there.

Tests in `tests/test_native_server_tools.py`: a marker in prose is streamed; a call after it is a call; a call cut at
every byte still parses; an answer that ends after a marker is text; stop sequences around an undecided marker. The
pings while a marker is undecided are in `tests/test_native_server_clients.py`.
`test_client_and_model_text_is_escaped_in_the_log` wrote a marker followed by an escape byte, which is text now: its
output has `<function=` after the marker, so that the log line it checks is still written. The fuzz has one more
scripted output, a marker in prose.

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 196 tests, 15 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check
redlite tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests,
the fuzz, and its live stage with seeds 1, 2 and 3).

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
- The full queue's 503 has `Retry-After: 5`: by the plan's reading of their source, the two retries of the SDKs then
  take about 10 s. The 503 of a server with no free reader keeps `Retry-After: 1`.
- A model that could not be loaded and a generation that failed with 500 have `x-should-retry: false`, also when the
  backend failed because it ran out of memory. No other answer has it: the server core's own out-of-memory 500s (while
  it reads or queues a request, or builds an answer that is not streamed) and those of `count_tokens` do not.
- A stream that was pinged while it waited has its 200 already: it gets the `error` event, with the id headers that
  went out with the first ping and with neither `Retry-After` nor `x-should-retry`.
- Two kinds of request that the worker does not run (a failed load, a request still queued at shutdown) now have a log
  line with their number: `request N: the model could not be loaded` (the reason is on the `model load failed` line
  before it) and `request N: not answered, the server is shutting down`. The plan does not ask for these lines; the
  message of the failed load's 500 sends the user to the log.

Status codes, messages and the existing fields of every body are unchanged.

Tests: `test_every_answer_has_a_request_id`, `test_each_request_in_flight_has_its_own_id` (a stream pinged while it
waits, `/health` and the request ahead of them, on both routes) and `test_retry_advice`
(`tests/test_native_server_clients2.py`), the failed load in `tests/test_native_server_idle.py`, the full readers, and
for each SDK `test_a_model_that_cannot_be_loaded_is_not_retried` (`tests/test_native_server_sdk.py`). Three older
tests were changed: the one that compares two raw streams leaves the id out, the one on dropped log lines expects the
request number, and the one on an answer cut by a shutdown also checks that its 503 has no `x-should-retry`.

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 201 tests, 17 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check
redlite tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests,
the fuzz, and its live stage with seeds 1, 2 and 3). The two SDK tests were not run that day. On 2026-12-28 the suite
ran with the pinned SDKs (see "Runs of the whole branch"); with the `x-should-retry` header taken out of the server,
both tests failed with three loads for one `create()` (`3 != 1`).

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
  400 for every role but assistant, and a string followed by `null` (assistant) or by `[]` (any role) stayed. So
  `null` followed by a string on a user, system, developer or tool message was a 400 and is now accepted.

Tests: `test_an_empty_assistant_or_tool_message_is_accepted` (`tests/test_native_server_tools.py`): four histories on
the three tool formats (JSON, XML, Qwen4), and one `/v1/messages` case. Before the change nine of the twelve failed
with `400 != 200`; the assistant message with `content: null` and no calls was already accepted.
`test_the_other_roles_need_content_and_a_repeated_key_counts_last` pins the refusal and its words for user, system and
developer, and the last value of a repeated key. The server's selftest row for a user message with null now looks for
`content`, and the fuzz has one more seed with these forms.

Run on 2026-12-28 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 203 tests, 17 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage live`, `ruff check
redlite tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz (all server tests,
the fuzz and the echo server's selftest).

The rest of the study's item (`seed: -1`, `top_k: -1`, `max_tokens: -1`, `top_p: 0`, more than four stop sequences, a
top-level `enable_thinking`) is not built: no client was shown to send those forms.

## K6: a fuzz stage that storms the queue, the readers and the unload

`redlite-server-fuzz --stage storm`, also last in the default run: each round is one server with a queue of 2, 3
readers, pings every 20 ms and `--idle-unload 1`, and 12 client threads that complete, leave, send halves and pieces,
count tokens, ask `/health` and sleep. Its backend fails one generation in 16 and one load in 8. What it checks, and
what a run does not show, is in [the fuzz page](REDLITE_DEV88_FUZZ.md), "The storm". No defect of the server core was
found, and K6 changed nothing in it.

Where the code differs from the plan's words:

- **All clients pause together** once in a round, for 1.2 s. The plan gave this for the case that the model never
  unloads: without the pause, 200 rounds had 0 unloads and 0 failed loads. The stop flag is set 100 to 500 ms after
  the pause, and in a quarter of the rounds during it, not at 500 to 2500 ms.
- **T2 excuses more than the plan's two cases**: a request the server had not read when the stop flag was set is
  closed without an answer (the core does that on purpose), and a reset may follow the two answers the server gives
  before it has the request (the 503 of a busy server and, for a request sent in pieces, the 408).
- **T1 also checks** that no backend call is still running when `rl_server_run` returns: this is what names the first
  planted defect, where the sanitizers only report a crash, and not every time.

## K7: a named tool is really called (Qwen4)

`tool_choice` with the name of a tool (OpenAI: `{"type":"function","function":{"name":NAME}}`; Anthropic:
`{"type":"tool","name":NAME}`) acted as `auto`: a model that answered in prose gave `stop` and no call. On Qwen4 the
generation prompt of such a request now ends in the opening of the call:

```
<|im_start|>assistant
<think></think><tool_call>
<function=NAME>
```

The answer is that one call. The rules:

- A name that is not in `tools`, or no `tools`, is a 400: `tool_choice names "NAME", which is not in tools`. An object
  of that type without a name is a 400: `tool_choice needs the name of a tool`. Every other object stays `auto`.
- A server-side tool of the Anthropic API (no `input_schema`) is skipped, as before, so a `tool_choice` that names one
  stays `auto`. Claude Code's web search sends that. The model may then answer without having searched.
- Flat OpenAI tools (`{"type":"function","name":NAME}`) take a flat `tool_choice`. Of two `tool_choice` members the
  last one counts.
- With the Qwen3 formats the name is checked, then the request is `auto`. `required` and `any` stay `auto` everywhere.
- The effort line of the system prompt keeps the request's effort, so the prompt's first line does not change. The
  sampling is the non-thinking preset, because the answer has no thinking.
- A forced answer is checked as any other (K2 above): when a marker of the call syntax stands after the last whole
  call, or `max_tokens` cut an answer with text after its last call, no call is sent and all of it is text. A value
  that quotes `</parameter></function></tool_call>` and goes on would otherwise arrive cut, as a good call.
- Of an answer that passes, only the first call is sent. A second call and text are not sent and are named in the log:
  `request N: K more tool call(s) and M bytes after the forced call not sent: ...`.
- This differs from decision 6 of the plan, which sent the first call whatever followed it. The first version did
  (commit `9531680`) and sent the cut value of the example above.
- Without a call to send the client gets what the model wrote, without the prefix, and the log line shows the whole
  capture. Stop sequences do not cut that text, as they do not cut a call that could not be parsed.
- `count_tokens` counts the prefix: it uses the same renderer.

### The ids of the prefix

Checked before the server change (CPU tokenizer of ISTA IQ3_S, Apple M4 Max 48 GiB, 2026-12-28): the ids of the
prefix, tokenized alone, are found once in the ids of the next turn's history, for seven tool names, with arguments
and without. So the next turn extends what the state holds.

### Tests

`tests/test_native_server_qwen4.py`: `test_a_named_tool_is_forced` (the end of the prompt, the unchanged effort line,
both routes with and without a stream, a second call, text after the call, prose, the four 400s, `count_tokens`, the
Qwen3 formats) and `test_a_forced_request_takes_the_non_thinking_preset`. Both failed before the change: the prompt
ended in `<think>`. `test_a_forced_call_cut_at_a_quoted_closing_tag_is_not_sent` (a quoted closing sequence, a cut
second call, `max_tokens`) failed with 20 of its cases on the first version. The server fuzz sends a quoted closing
sequence to a forced request in every run of `live`; on the first version it fails.
An independent review (2026-12-28) found four defects before the merge: the 400 on Claude Code's web search, a good
first call lost when `max_tokens` fell right after a whole second one, `"none"` followed by a name that forced a call
without tools, and the refused flat form. Three tests hold them; each failed before its fix.
`tests/test_native_server_sdk.py` has one test per SDK with a named tool. They were not run on this Mac, where the
SDKs are not installed now; they pass in the hosted Linux job (run 52372691338, 2026-12-28).

### On the model

`scripts/dev/qwen4_server_check.py --mtp` on ISTA IQ3_S, Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, on the build
with the cut-call rule (MTP depth 1, context 8192, 37 s): `QWEN4 SERVER CHECK: YES`. The forced `get_weather` request
finished `tool_calls` with `{"city": "Rome"}` (206 prompt tokens, 18 completion), and the next turn reused 225 of its
251 prompt tokens.

### What was not checked

- How good the arguments of a forced call are without thinking: one request on the model, not an evaluation.
- A value that quotes the closing tags, goes on, and ends without any further marker of the call syntax and without
  reaching `max_tokens` is still sent cut, forced or not: nothing in the output tells it from a call followed by text.
  So is one that `max_tokens` ends exactly at the quoted `</tool_call>`, or in white space after it.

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
- `prefill_ms`, `decode_ms`: the backend's two times, 0 where it does not know. Both real servers give the values
  their own lines print.
- `drafts=first,second kept=first,second`: only when at least one draft was verified. A draft that the gate of
  `--mtp-pmin1` stops is not counted; it stays in that server's own MTP line as a single step (gated).
  `redlite-qwen4-server`: its passes, its three-token passes and the drafts kept. `redlite-server`: its one-draft
  speculation's cycles and accepted drafts, with 0 for the second.
- The new words come after `finish=...` and the words in brackets, so the older pattern `REQ` of `agent_eval.py` still
  matches. `usage` is unchanged, and there is no `timings` object and no `/metrics` route.

`agent_eval.py` reads the log in `native_times`. With at least one such line, `prompt_s`, `completion_s`,
`draft_tokens` (first and second), `draft_accepted` and the new `queued_s` come from these lines, each a sum over the
task's requests; otherwise from the old patterns, so old logs read as before. A run against `redlite-server` gets
these numbers too now; before, that server's lines matched no pattern. The pattern wants the whole start of the line,
because other lines of the log quote the model. The server's `/metrics` numbers still come first where there are any
(llama-server).

Tests: `test_the_log_line_has_the_times` (`tests/test_native_server_clients2.py`) and
`test_times_and_drafts_come_from_the_cores_line_or_from_the_old_lines` (`tests/test_agent_eval.py`); both failed
before the change, the first because no line matched, the second with `has no attribute 'native_times'`. The echo
backend times its two loops with its own clock. It also has a new special content, `__drafts__`, which the plan does
not name: it reports fixed draft counts, so that the core's `drafts=... kept=...` words are tested against what a
backend sets.

Run on 2026-12-28 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 204 tests, 17 skipped), `test_agent_eval.py` (24 tests), `scripts/build_server.sh` with its
selftest and fuzz, `scripts/build_qwen4_server.sh`, `redlite-server-fuzz` at its default iterations and `--stage
live`, `ruff check redlite tests --select E9,F63,F7,F82`, and an ASan and UBSan build of the echo server and the fuzz
(all server tests, the fuzz and the echo server's selftest).

Since 2026-12-28 the first test also checks that the three times are not exchanged, and reads the echo server's log
with `native_times` itself, so a changed word fails it;
`test_the_record_has_the_times_the_server_logged_during_the_task` covers the call in a suite run.

**With a model** (Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-28, the native sources of `c35ccde`):
`scripts/dev/server_check.py` on Qwen3-Next IQ2_XXS and `scripts/dev/qwen4_server_check.py --mtp --mtp-depth 2` on
Qwen4 ISTA IQ3_S pass. In their logs the core's line has the times and the drafts of the server's own line of the same
request (Qwen4's first: 376 and 336 ms, `drafts=14,6 kept=10,5`). The plan asks that the first agent run after the
merge show `prompt_s` above 0: not run yet.

## Runs of the whole branch

On the Apple M4 Max 48 GiB (macOS 27.3.1), on 2026-12-28, without a model:

- **At commit `c35ccde`**, one sequence through the GPU job lock: `scripts/build_server.sh` and
  `scripts/build_qwen4_server.sh`; `redlite-server-fuzz` at its default iterations and `--stage live`; the SDK suite,
  17 tests, none skipped; `scripts/dev/local_ci.sh`, which ended with `LOCAL CI: PASS` (`make test`: 666 tests, 17
  skipped; `make sanitize`: the server tests under ASan and UBSan, 215, 17 skipped). The commits after it change only
  pages. The same sequence had passed at `63fe37f` and at `4c0d738`; the server core is the one of `4c0d738`.
- **A first run of that sequence, at `de7c85e`, failed** in `make sanitize`: two new tests with answers of about 1 MB
  ran past the test client's 10 s, and two more timed out behind them. The echo backend copied its whole state for
  every token under ASan. It now grows its buffer by doubling, and one of the two tests has a shorter answer; the
  server core did not change.
- **The SDK suite** ran with Python 3.12.3, openai 3.76.1 and anthropic 2.25.0: at `d4b8b26` (the tip of K4), after
  the merge of `main` (`5e19310`), at `63fe37f`, `4c0d738` and `c35ccde`; 17 tests each time, `OK`, none skipped. This
  closes K4's acceptance: one load for one `create()` with the SDKs' default retries.

## Scope boundary

- **Implemented:** the rules above, in the server core that both native servers share. For K9 also the two times and
  the draft counts in the two real servers, and the reading of them in `scripts/dev/agent_eval.py`.
- **Tested without a model:** with the echo backend, the server fuzz and, for K4, the two pinned Python SDKs; K9's
  reading of the log with the echo server's log and made-up log text.
- **Run with a model:** the two servers' own checks (the K9 section above), with one tool call and its answer on Qwen4.
- **Not run:** an agent, and so none of the rules on broken or quoted calls on what a model writes.
- **The SDK suite** (`tests/test_native_server_sdk.py`) is skipped by `make test`, `make sanitize` and
  `scripts/dev/local_ci.sh`, which run without the SDKs. The hosted Linux job runs it since pull request 133
  (2026-12-28).
- **Not known:** how often a model writes any of these, or the marker in prose; whether llama.cpp's parser ends a
  value at the same places; how often a queue of 16 fills (the plan found no such refusal in the logs it searched);
  which real client sends an assistant or tool message without content.

## Entries for shared files

Applied with this branch: `CHANGELOG.md`, `CLAUDE.md`, `docs/README.md` and `docs/WHAT_DID_NOT_WORK.md`, which hold
the final text, and the states of K2, K3, K4, K5 and K9 in `docs/REDLITE_DEV89_PLAN.md`.
`docs/REDLITE_DEV87_SERVER.md`, `docs/FINDINGS.md` and `docs/ROADMAP.md`: nothing.
