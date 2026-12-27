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

The rules, for both routes, with and without a stream:

- The calls are the whole ones the captured answer begins with, 16 at most. What follows the last of them is content,
  as written, its leading newline included; white space alone is dropped. The log says how much:
  `request N: B bytes after C tool call(s) sent as text: ...`.
- The request's stop sequences, which are not looked at while a call is captured, cut that text. The finish reason
  stays the one of the calls.
- When `max_tokens` cut the answer and text is left after the calls (after the stop sequences), no call is sent: all of
  it is text and the finish reason is `length`. An agent must not run the first of two calls when the second was cut
  (`test_a_cut_after_a_call_runs_no_call`).
- An XML call ends at the first `</tool_call>` that `</function>` stands before. An XML value ends at the first
  `</parameter>` followed by `<parameter=`, `</function>` or `<KEY>`, KEY a property of the tool's schema. A JSON call
  ends after its JSON value. Where none of these is found, the first closing tag counts, as before.

What this accepts:

- The text after the calls reaches the client before them, on both routes. The replayed turn is then not what the model
  wrote, and the next request cannot extend the state: by the code, both real servers go back to the mark they leave
  after a prompt (Qwen3-Next only with one slot). Not measured.
- A value that holds a whole `</function>`, a newline and `</tool_call>` still ends the call there.
- A change for one form: a parameter the tool does not declare, written in the short form (`<KEY>`) and closed by
  `</parameter>`, after another parameter. It is now part of the value before it; before, it was an argument of its own
  (both seen on the echo backend). The same parameter closed by `</KEY>` is read as before.

The fuzz's live stage has seven more scripted outputs: text after a call and an unfinished second call in both formats,
`</tool_call>` inside a value in both, and `</parameter>` inside a value (XML).

Run on 2026-12-27 on the Apple M4 Max 48 GiB (macOS 27.3.1), without a model: all server tests
(`test_native_server*.py`, 188 tests, 15 skipped), `scripts/build_server.sh` with its selftest and fuzz,
`scripts/build_qwen4_server.sh`, `redlite-server-fuzz --stage live`, and an ASan and UBSan build of the echo server and
the fuzz (the tool tests, the fuzz, and its live stage with three more seeds).

## Scope boundary

- **Implemented:** the rules above, in the server core that both native servers share.
- **Tested without a model:** with the echo backend and the server fuzz only.
- **Not run:** no model and nothing on the GPU; `scripts/dev/local_ci.sh`, `make test`, `make native` and
  `make sanitize` (left to the end of the chain); the OpenAI and Anthropic SDK suite (its environment downloads from
  PyPI; the hosted CI runs it).
- **Not known:** how often a model writes any of these; whether llama.cpp's parser ends a value at the same places.

## Entries for shared files

`CHANGELOG.md`, under Unreleased:

> **A tool call is no longer lost to what surrounds it (dev89).** In both native servers, an answer with whole tool
> calls followed by anything else (text, an unfinished call, more than 16 calls) went to the client as text with
> `finish_reason` `stop`. The whole calls are now sent, the rest as content; a call is not sent when `max_tokens` cut
> what follows it. `</tool_call>` or `</parameter>` inside a value no longer ends the call or the value
> (`docs/REDLITE_DEV89_CLIENTS.md`). Tested without a model.

`CLAUDE.md`, item 5 of *Architecture*, after the tool arguments of the two XML formats:

> Tool calls in the output (dev89): `parse_tool_calls` returns the whole calls the captured answer begins with and where
> they end; the rest is content, and `max_tokens` with a rest sends no call. `call_end` and `value_end` decide where a
> call and an XML value end: a closing tag inside a value does not.

`docs/README.md`, in the table:

> | [REDLITE_DEV89_CLIENTS.md](REDLITE_DEV89_CLIENTS.md) | What agent clients get from the native servers (dev89): tool calls kept when text or an unfinished call follows them, closing tags inside a value |

`docs/ROADMAP.md` and `docs/WHAT_DID_NOT_WORK.md`: nothing.
