"""dev59: OpenAI tool calling in the native server core, against the fake backend.

- Prompt rendering: the C renderer must give exactly what the models' own Jinja chat templates give
  (tests/fixtures/chat_template_*.jinja, copied from the GGUFs), for the Qwen3-Next JSON format and the
  Qwen3-Coder XML format. Skipped without jinja2.
- Output: tool calls the "model" writes (the fake's __emit__: mode) come back as OpenAI tool_calls.
- Round trip: the next turn, rendered from the returned tool_calls, extends the previous state exactly.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from test_native_server import FakeServer, NATIVE, _compiler, parse_sse
from test_native_server_anthropic import parse_events

FIXTURES = Path(__file__).resolve().parent / "fixtures"

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

WEATHER = {"type": "function", "function": {
    "name": "get_weather", "description": "  Current weather for a city.\n",
    "parameters": {"type": "object", "properties": {
        "city": {"type": "string", "description": "City name"},
        "days": {"type": "integer", "description": "Forecast days", "minimum": 1},
        "units": {"type": "string", "enum": ["metric", "imperial"]}},
        "required": ["city"]}}}
SEARCH = {"type": "function", "function": {"name": "search", "parameters": {
    "type": "object", "properties": {"query": {"type": "string"}}}}}


def render_jinja(template: str, messages: list, tools: list | None) -> str:
    env = jinja2.Environment(trim_blocks=True, lstrip_blocks=True)
    env.filters["tojson"] = lambda x, **_: json.dumps(x, ensure_ascii=False)
    return env.from_string(template).render(messages=messages, tools=tools, add_generation_prompt=True)


def as_template_messages(messages: list, xml: bool) -> list:
    """What the template sees: OpenAI messages, with arguments as objects for the XML template (it iterates them)."""
    out = []
    for m in messages:
        m = json.loads(json.dumps(m))
        if m.get("content") is None:
            m["content"] = ""
        for c in m.get("tool_calls", []):
            if xml and isinstance(c["function"]["arguments"], str):
                c["function"]["arguments"] = json.loads(c["function"]["arguments"])
        out.append(m)
    return out


CONVERSATIONS = [
    ([{"role": "user", "content": "Hi"}], None),
    ([{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Weather in Rome?"}], [WEATHER, SEARCH]),
    ([{"role": "user", "content": "Weather in Rome?"}], [WEATHER]),
    ([{"role": "system", "content": "Be brief."},
      {"role": "user", "content": "Weather in Rome and Oslo?"},
      {"role": "assistant", "content": "Checking.", "tool_calls": [
          {"id": "c1", "type": "function", "function": {"name": "get_weather", "arguments": "{\"city\": \"Rome\", \"days\": 2}"}},
          {"id": "c2", "type": "function", "function": {"name": "get_weather", "arguments": "{\"city\": \"Oslo\"}"}}]},
      {"role": "tool", "tool_call_id": "c1", "content": "18 C, sunny"},
      {"role": "tool", "tool_call_id": "c2", "content": "4 C, rain"},
      {"role": "user", "content": "Thanks — and in °F?"}], [WEATHER]),
    ([{"role": "user", "content": "Search it"},
      {"role": "assistant", "content": None, "tool_calls": [
          {"id": "c1", "type": "function", "function": {"name": "search", "arguments": "{\"query\": \"a \\\"quoted\\\" thing\"}"}}]},
      {"role": "tool", "content": "nothing found"}], [SEARCH]),
]


@unittest.skipUnless(_compiler(), "no C compiler available")
class ToolCallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        prebuilt = os.environ.get("REDLITE_SERVER_FAKE_BIN")   # the sanitizer build (scripts/sanitize_offline.sh)
        binary = Path(prebuilt) if prebuilt else Path(cls.tmp.name) / "redlite-server-fake"
        cls.binary = binary
        if not prebuilt:
            subprocess.run(
                [_compiler(), "-O1", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
                 f"-I{NATIVE}", str(NATIVE / "redlite_native_server.c"), str(NATIVE / "redlite_native_server_fake.c"),
                 "-lm", "-pthread", "-o", str(binary)],
                check=True, capture_output=True,
            )
        cls.json_srv = FakeServer(binary, "--tool-format", "json")
        cls.addClassCleanup(cls.json_srv.stop)
        cls.xml_srv = FakeServer(binary, "--tool-format", "xml")
        cls.addClassCleanup(cls.xml_srv.stop)
        cls.qwen4_srv = FakeServer(binary, "--tool-format", "qwen4")
        cls.addClassCleanup(cls.qwen4_srv.stop)

    def chat(self, srv, messages, tools=None, **extra):
        body = {"model": "redlite", "messages": messages, **extra}
        if tools is not None:
            body["tools"] = tools
        resp, data = srv.request("POST", "/v1/chat/completions", body)
        return resp.status, json.loads(data)

    def rendered(self, srv, messages, tools):
        status, out = self.chat(srv, messages + [{"role": "user", "content": "__prompt__"}], tools, max_tokens=100000)
        self.assertEqual(status, 200, out)
        msg = out["choices"][0]["message"]   # Qwen4 with thinking on returns it all as reasoning_content
        return bytes.fromhex(msg["content"] or msg.get("reasoning_content", "")).decode("utf-8")

    @unittest.skipUnless(jinja2, "jinja2 not installed")
    def test_prompt_matches_the_jinja_templates(self):
        for name, srv, xml in (("chat_template_qwen3_next_instruct.jinja", self.json_srv, False),
                               ("chat_template_qwen3_coder_next.jinja", self.xml_srv, True)):
            template = (FIXTURES / name).read_text()
            for messages, tools in CONVERSATIONS:
                with self.subTest(template=name, messages=len(messages), tools=bool(tools)):
                    full = messages + [{"role": "user", "content": "__prompt__"}]
                    expected = render_jinja(template, as_template_messages(full, xml), tools)
                    self.assertEqual(self.rendered(srv, messages, tools), expected)

    def test_tool_choice_none_drops_the_tools(self):
        with_tools = self.rendered(self.json_srv, [{"role": "user", "content": "Hi"}], [WEATHER])
        self.assertIn("<tools>", with_tools)
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "Hi"}, {"role": "user", "content": "__prompt__"}],
                                [WEATHER], tool_choice="none", max_tokens=100000)
        self.assertNotIn("<tools>", bytes.fromhex(out["choices"][0]["message"]["content"]).decode())

    def test_json_call_is_returned_as_tool_calls(self):
        emitted = 'Let me check.\n<tool_call>\n{"name": "get_weather", "arguments": {"city": "Rome", "days": 2}}\n</tool_call>'
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" + emitted}], [WEATHER])
        self.assertEqual(status, 200, out)
        choice = out["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        self.assertEqual(choice["message"]["content"], "Let me check.")
        [call] = choice["message"]["tool_calls"]
        self.assertEqual(call["type"], "function")
        self.assertEqual(call["function"]["name"], "get_weather")
        self.assertEqual(call["function"]["arguments"], '{"city": "Rome", "days": 2}')
        self.assertTrue(call["id"].startswith("call_"))

    def test_two_calls_and_no_content(self):
        emitted = ('<tool_call>\n{"name": "search", "arguments": {"query": "a"}}\n</tool_call>\n'
                   '<tool_call>\n{"name": "search", "arguments": {"query": "b"}}\n</tool_call>')
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" + emitted}], [SEARCH])
        msg = out["choices"][0]["message"]
        self.assertIsNone(msg["content"])
        self.assertEqual([json.loads(c["function"]["arguments"])["query"] for c in msg["tool_calls"]], ["a", "b"])
        self.assertEqual(len({c["id"] for c in msg["tool_calls"]}), 2)

    def test_streaming_sends_content_then_tool_calls(self):
        emitted = 'Sure.\n<tool_call>\n{"name": "search", "arguments": {"query": "x"}}\n</tool_call>'
        resp, data = self.json_srv.request("POST", "/v1/chat/completions", {
            "messages": [{"role": "user", "content": "__emit__:" + emitted}], "tools": [SEARCH], "stream": True})
        events, done = parse_sse(data)
        self.assertTrue(done)
        deltas = [e["choices"][0]["delta"] for e in events]
        self.assertEqual("".join(d.get("content", "") for d in deltas), "Sure.")
        calls = [c for d in deltas for c in d.get("tool_calls", [])]
        self.assertEqual([(c["index"], c["function"]["name"], c["function"]["arguments"]) for c in calls],
                         [(0, "search", '{"query": "x"}')])
        self.assertEqual(events[-1]["choices"][0]["finish_reason"], "tool_calls")

    def test_xml_call_uses_the_schema_types(self):
        emitted = ('<tool_call>\n<function=get_weather>\n<parameter=city>\nNew York\n</parameter>\n'
                   '<parameter=days>\n3\n</parameter>\n<parameter=units>\n12\n</parameter>\n</function>\n</tool_call>')
        status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:" + emitted}], [WEATHER])
        [call] = out["choices"][0]["message"]["tool_calls"]
        self.assertEqual(call["function"]["name"], "get_weather")
        # days is an integer in the schema; units is a string even though "12" parses as a number
        self.assertEqual(json.loads(call["function"]["arguments"]), {"city": "New York", "days": 3, "units": "12"})

    def test_wrong_closing_brackets_are_repaired(self):
        """dev60: the 2-bit model writes the right arguments but closes them wrong ('}}]}', '}}}}', or not at all)."""
        good = {"path": "stats.py", "edits": [{"oldText": "a]}", "newText": 'b{"x"'}]}
        body = json.dumps({"name": "edit", "arguments": good})
        assert body.endswith('"}]}}')
        for tail in ('"}}]}', '"}}}}', '"}]}}}', '"}]', '"}]}}\n'):
            emitted = "<tool_call>\n" + body[:-len('"}]}}')] + tail + "\n</tool_call>"
            with self.subTest(tail=tail):
                status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" + emitted}], [SEARCH])
                choice = out["choices"][0]
                self.assertEqual(choice["finish_reason"], "tool_calls", choice)
                self.assertEqual(json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]), good)
        # an error that is not only in the closers is not guessed at
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" +
                                '<tool_call>\n{"name": "edit", "arguments": {"path" "x"}}\n</tool_call>'}], [SEARCH])
        self.assertEqual(out["choices"][0]["finish_reason"], "stop")

    def test_xml_short_parameter_tags_are_accepted(self):
        """dev62: the 2-bit Qwen3-Coder wrote '<command>' for '<parameter=command>' (seen in an agent run)."""
        bash = {"type": "function", "function": {"name": "bash", "parameters": {
            "type": "object", "properties": {"command": {"type": "string"}, "timeout": {"type": "integer"}}}}}
        for emitted, args in (
            ('<tool_call>\n<function=bash>\n<command>\npython3 -m unittest discover -s tests\n</parameter>\n</function>\n</tool_call>',
             {"command": "python3 -m unittest discover -s tests"}),
            ('<tool_call>\n<function=bash>\n<command>\nls\n</command>\n<parameter=timeout>\n5\n</parameter>\n</function>\n</tool_call>',
             {"command": "ls", "timeout": 5})):
            with self.subTest(emitted=emitted[:40]):
                status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:" + emitted}], [bash])
                choice = out["choices"][0]
                self.assertEqual(choice["finish_reason"], "tool_calls", choice)
                self.assertEqual(json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]), args)

    def test_malformed_call_comes_back_as_text(self):
        emitted = 'Trying.\n<tool_call>\n{"name": "search", "arguments": {"query": '
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" + emitted}], [SEARCH])
        choice = out["choices"][0]
        self.assertEqual(choice["finish_reason"], "stop")
        self.assertNotIn("tool_calls", choice["message"])
        self.assertEqual(choice["message"]["content"], 'Trying.<tool_call>\n{"name": "search", "arguments": {"query": ')

    def answer(self, fmt, anthropic, stream, emitted, stop=None, **extra):
        """dev89: (finish reason, content, [(name, arguments)]) of an answer the model writes as emitted, on either route."""
        srv = {"json": self.json_srv, "xml": self.xml_srv, "qwen4": self.qwen4_srv}[fmt]
        if fmt == "qwen4":   # its answers begin inside a thinking section otherwise
            extra = {**extra, **({"thinking": {"type": "disabled"}} if anthropic else {"reasoning_effort": "none"})}
        body = {"messages": [{"role": "user", "content": "__emit__:" + emitted}], "max_tokens": 4000, "stream": stream, **extra}
        if stop:
            body["stop_sequences" if anthropic else "stop"] = stop
        if not anthropic:
            resp, data = srv.request("POST", "/v1/chat/completions", {**body, "tools": [SEARCH]})
            self.assertEqual(resp.status, 200, data)
            if not stream:
                choice = json.loads(data)["choices"][0]
                content = choice["message"]["content"] or ""
                calls = choice["message"].get("tool_calls", [])
            else:
                events, done = parse_sse(data)
                self.assertTrue(done)
                choice = events[-1]["choices"][0]
                deltas = [e["choices"][0]["delta"] for e in events]
                content = "".join(d.get("content", "") for d in deltas)
                calls = [c for d in deltas for c in d.get("tool_calls", [])]
            return (choice["finish_reason"], content,
                    [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in calls])
        tool = {"name": "search", "input_schema": SEARCH["function"]["parameters"]}
        resp, data = srv.request("POST", "/v1/messages", {**body, "tools": [tool]})
        self.assertEqual(resp.status, 200, data)
        if not stream:
            out = json.loads(data)
            return (out["stop_reason"], "".join(b["text"] for b in out["content"] if b["type"] == "text"),
                    [(b["name"], b["input"]) for b in out["content"] if b["type"] == "tool_use"])
        events = [e for _, e in parse_events(data)]
        deltas = [e["delta"] for e in events if e["type"] == "content_block_delta"]
        names = [e["content_block"]["name"] for e in events
                 if e["type"] == "content_block_start" and e["content_block"]["type"] == "tool_use"]
        inputs = [json.loads(d["partial_json"]) for d in deltas if d["type"] == "input_json_delta"]
        [stop] = [e["delta"]["stop_reason"] for e in events if e["type"] == "message_delta"]
        return stop, "".join(d.get("text", "") for d in deltas), list(zip(names, inputs))

    def every_answer(self, emitted, wanted_content, wanted_calls, **extra):
        """dev89: the calls and the content of every format (emitted and wanted_content are by format), route and streaming."""
        for fmt, text in emitted.items():
            for anthropic in (False, True):
                for stream in (False, True):
                    with self.subTest(fmt=fmt, anthropic=anthropic, stream=stream, emitted=text[:200]):
                        finish, content, calls = self.answer(fmt, anthropic, stream, text, **extra)
                        self.assertEqual(finish, "tool_use" if anthropic else "tool_calls")
                        self.assertEqual(calls, wanted_calls)
                        self.assertEqual(content, wanted_content[fmt])

    def no_answer_has_a_call(self, emitted, **extra):
        """dev89: every format's answer (emitted is by format, and begins with a call) is text, on every route."""
        for fmt, text in emitted.items():
            srv = {"json": self.json_srv, "xml": self.xml_srv, "qwen4": self.qwen4_srv}[fmt]
            line = f"unparsed tool call ({len(text.encode())} bytes, sent as text): <tool_call>"
            for anthropic in (False, True):
                for stream in (False, True):
                    with self.subTest(fmt=fmt, anthropic=anthropic, stream=stream, emitted=text[:200]):
                        before = srv.err().count(line)
                        self.assertEqual(self.answer(fmt, anthropic, stream, text, **extra),
                                         ("end_turn" if anthropic else "stop", text, []))
                        srv.wait_for(line, before + 1)

    @staticmethod
    def search_call(fmt, query):
        if fmt == "json":
            return '<tool_call>\n' + json.dumps({"name": "search", "arguments": {"query": query}}) + '\n</tool_call>'
        return f'<tool_call>\n<function=search>\n<parameter=query>\n{query}\n</parameter>\n</function>\n</tool_call>'

    def test_text_after_a_call_keeps_the_call(self):
        emitted = {fmt: self.search_call(fmt, "a") + "\nDone." for fmt in ("json", "xml")}
        self.every_answer(emitted, {"json": "\nDone.", "xml": "\nDone."}, [("search", {"query": "a"})])
        self.json_srv.wait_for("6 bytes after 1 tool call(s) sent as text: \\nDone.")

    def test_an_unfinished_second_call_sends_no_call(self):
        """dev89: broken framing after a call is the one sign that the call before it may have been cut."""
        unfinished = {"json": '\n<tool_call>\n{"name": "search", "arguments": {"query": ',
                      "xml": '\n<tool_call>\n<function=search>\n<parameter=query>\nb'}
        self.no_answer_has_a_call({fmt: self.search_call(fmt, "a") + tail for fmt, tail in unfinished.items()})

    def test_a_value_cut_at_an_example_call_sends_no_call(self):
        """dev89: nothing escapes a marker inside a value, so a whole call quoted in one ends the value and the call: the
        cut call must not run, nor a second quoted call."""
        for example in (self.search_call("xml", "ls"), self.search_call("xml", "ls") + "\nor\n" + self.search_call("xml", "rm x"),
                        self.search_call("xml", "ls") + "\n" + self.search_call("xml", "rm x")):
            text = self.search_call("xml", "Example:\n" + example + "\nThe end.")
            self.no_answer_has_a_call({"xml": text, "qwen4": text})

    def test_a_marker_named_after_a_call_sends_no_call(self):
        """dev89: any of the six markers in the text after the last whole call, first and last byte included."""
        for marker in ("<tool_call>", "</tool_call>", "<function=", "</function>", "<parameter=", "</parameter>"):
            for tail in (f"\nDone, see {marker}.", marker, "\nDone." + marker):
                self.no_answer_has_a_call({fmt: self.search_call(fmt, "a") + tail for fmt in ("json", "xml", "qwen4")})
        for tail in ("\nDone, see </Parameter>, <tool_calls>, <function>.",):   # not markers
            self.every_answer({fmt: self.search_call(fmt, "a") + tail for fmt in ("json", "xml", "qwen4")},
                              {fmt: tail for fmt in ("json", "xml", "qwen4")}, [("search", {"query": "a"})])

    def test_a_marker_behind_a_stop_sequence_still_sends_no_call(self):
        """dev89: the text after the calls is judged as the model wrote it, before a stop sequence cuts it."""
        self.no_answer_has_a_call({fmt: self.search_call(fmt, "a") + "\nDone END </parameter>" for fmt in ("json", "xml")},
                                  stop=["END"])

    def test_a_call_that_lost_both_closing_tags_sends_no_call(self):
        """dev89: </function> and </tool_call> are missing: the next call must not become part of the argument, nor an
        argument of its own."""
        good, lost = self.search_call("xml", "y"), "<tool_call>\n<function=search>\n<parameter=query>\nx\n</parameter>\n"
        for text in (lost + good, good + "\n" + lost + good, lost.rstrip() + good, lost + "\n \n" + good,
                     "<tool_call>\n<function=search>\n" + good,   # this one lost its parameter too
                     lost + "Now the next one.\n" + good, good + "\n" + lost + "Now the next one.\n" + good,
                     lost + good.removeprefix("<tool_call>\n"),   # the next one lost its <tool_call>
                     lost + good + "\n" + good, lost + "Next.\n" + lost + good,
                     # a declared <KEY> after the next call's first </parameter> does not end the value either
                     lost + "Next.\n" + good.replace("<parameter=query>", "<parameter=zz>\n1\n</parameter>\n<query>"),
                     self.search_call("xml", "a </parameter> <tool_call> b")):   # accepted: a value that holds both
            self.no_answer_has_a_call({"xml": text, "qwen4": text})

    def test_a_call_that_lost_its_tags_another_way_takes_the_next_one(self):
        """dev89, a known limit, as before K2: no broken framing is left after these."""
        good, head = self.search_call("xml", "y"), "<tool_call>\n<function=search>\n<parameter=query>\nx\n"
        inner = "<tool_call>\n<function=search>\n<parameter=query>\ny"
        for text, wanted in ((head + good, {"query": "x\n" + inner}),   # </parameter> is missing too
                             (head + "</parameter>\n<b>Next\n" + good, {"query": "x", "b": "Next\n" + inner})):
            self.every_answer({"xml": text, "qwen4": text}, {"xml": "", "qwen4": ""}, [("search", wanted)])

    def test_a_value_that_quotes_parameters_is_cut_and_sent(self):
        """dev89, a known limit: a quoted </parameter> with a <parameter= or a declared <KEY> after it ends the value, and
        the rest of the value becomes an argument, or is lost when a key comes twice. Text before K2."""
        for quoted, wanted in (
                ("Use:\n<parameter=x>\n1\n</parameter>\n<parameter=y>\n2\n</parameter>\nThe end.",
                 {"query": "Use:\n<parameter=x>\n1", "y": "2\n</parameter>\nThe end."}),
                ("Use:\n<query>\n1\n</parameter>\n<query>\n2\n</parameter>\nThe end.",
                 {"query": "2\n</parameter>\nThe end."})):   # the key came twice: a reader keeps the last
            text = self.search_call("xml", quoted)
            self.every_answer({"xml": text, "qwen4": text}, {"xml": "", "qwen4": ""}, [("search", wanted)])

    def test_a_quoted_whole_call_at_top_level_is_a_call(self):
        """dev89, a known limit: nothing tells a call the model only quotes, whole and outside a value, from a call."""
        prose = "The `<tool_call>` tag wraps a call. Example:"
        for tail in ("", "\nThat is all."):
            self.every_answer({fmt: prose + "\n" + self.search_call(fmt, "ls") + tail for fmt in ("json", "xml", "qwen4")},
                              {fmt: prose + tail for fmt in ("json", "xml", "qwen4")}, [("search", {"query": "ls"})])

    def test_a_call_that_lost_a_tag_does_not_run_into_the_next(self):
        """dev89: an XML call without </parameter> or </function> before a good one: no call may swallow the other."""
        good = self.search_call("xml", "y")
        broken = {"no </function>": "<tool_call>\n<function=search>\n<parameter=query>\nx\n</parameter>\n</tool_call>",
                  "no </parameter>": "<tool_call>\n<function=search>\n<parameter=query>\nx\n</function>\n</tool_call>",
                  "neither": "<tool_call>\n<function=search>\n<parameter=query>\nx\n</tool_call>"}
        followers = {"next line": "\n" + good, "prose between": "\nNow the next one.\n" + good,
                     "doubled <tool_call>": "\n<tool_call>\n" + good,
                     "next without <tool_call>": "\n" + good.removeprefix("<tool_call>\n")}
        for name, text in broken.items():
            for follower, tail in followers.items():
                emitted = text + tail
                for anthropic in (False, True):
                    for stream in (False, True):
                        with self.subTest(name, follower=follower, anthropic=anthropic, stream=stream):
                            self.assertEqual(self.answer("xml", anthropic, stream, emitted),
                                             ("end_turn" if anthropic else "stop", emitted, []))
                with self.subTest(name, follower=follower, after="a good call"):
                    self.assertEqual(self.answer("xml", False, False, good + "\n" + emitted),
                                     ("stop", good + "\n" + emitted, []))

    def test_a_short_form_parameter_the_tool_does_not_declare(self):
        """dev89: only a declared <KEY> ends the value before it."""
        head = "<tool_call>\n<function=search>\n<parameter=query>\n1\n</parameter>\n<zz>\n2\n"
        tail = "\n</function>\n</tool_call>"
        for text, wanted in (
                (head + "</zz>" + tail, {"query": "1", "zz": "2"}),   # the last one: none is followed so, the first
                (head + "</zz>\n<parameter=r>\n3\n</parameter>" + tail,
                 {"query": "1\n</parameter>\n<zz>\n2\n</zz>\n<parameter=r>\n3"}),
                (head + "</parameter>" + tail, {"query": "1\n</parameter>\n<zz>\n2"})):
            with self.subTest(text=text):
                self.assertEqual(self.answer("xml", False, False, text), ("tool_calls", "", [("search", wanted)]))

    def test_many_closing_tags_are_parsed_in_time(self):
        """dev89: the search for a value's end has a budget, which counts every property compared and costs no more for a
        long name."""
        many = {f"p{i}": {"type": "string"} for i in range(20000)}
        emitted = ("<tool_call>\n<function=many>\n" + "<k>1</k>\n" * 4000 + "</parameter><x" * 4000
                   + "\n</function>\n</tool_call>")
        # no </k> anywhere: looked for only up to the </parameter> that ends the value
        short = "<tool_call>\n<function=many>\n" + "<k>1</parameter>\n" * 60000 + "x\n</function>\n</tool_call>"
        for name, properties, emitted in (("20000 properties", many, emitted), ("no properties", {}, short),
                                          ("a name of 1 MB", {"n" * 1_000_000: {"type": "string"}}, emitted)):
            tool = {"type": "function", "function": {"name": "many", "parameters": {"type": "object", "properties": properties}}}
            with self.subTest(name):
                start = time.monotonic()
                status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:" + emitted}], [tool], max_tokens=1000000)
                self.assertEqual(status, 200)
                self.assertEqual(out["choices"][0]["message"]["content"], emitted)
                self.assertLess(time.monotonic() - start, 5.0)

    def test_the_search_for_a_value_end_is_bounded(self):
        """dev89: within the budget (VALUE_MAX_LOOKS) the value is whole; past it, it ends at its first </parameter>."""
        tool = {"type": "function", "function": {"name": "search", "parameters": {
            "type": "object", "properties": {f"p{i}": {"type": "string"} for i in range(2000)}}}}
        for n in (400, 600, 9000):   # 2000 names compared per closing tag: 0.8, 1.2 and 18 million
            value = "a" + "</parameter><zz>b" * n
            with self.subTest(n=n):
                status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:" + self.search_call("xml", value)}],
                                        [tool], max_tokens=100000)
                [call] = out["choices"][0]["message"]["tool_calls"]
                self.assertEqual(json.loads(call["function"]["arguments"]),
                                 {"query": value} if n < 9000 else {"query": "a", "zz": "b"})

    def test_the_budget_counts_what_is_scanned_and_is_one_for_all_calls(self):
        """dev89: a first call whose values each look through a long text for another closing tag, on a tool without
        declared parameters, leaves nothing for a second one: 1000 values of 20 to 37 KB are over the budget, 100 are not."""
        def answer(values, second="one\n</parameter>\ntwo"):
            first = ("<tool_call>\n<function=other>\n" + "<k>1</parameter>\n" * values + "<big>" + "b" * 20_000
                     + "</big>\n</function>\n</tool_call>\n")
            text = first + self.search_call("xml", second)
            status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:" + text}], [SEARCH], max_tokens=100000)
            return [json.loads(c["function"]["arguments"]).get("query") for c in out["choices"][0]["message"].get("tool_calls", [])]
        self.assertEqual(answer(100), [None, "one\n</parameter>\ntwo"])
        self.assertEqual(answer(1000, "one"), [None, "one"])   # a value that needs no search is read as ever
        self.assertEqual(answer(1000), [])   # cut at its first </parameter>, the second call is not whole

    def test_a_cut_after_a_call_runs_no_call(self):
        """dev89: max_tokens inside a second call: an agent must not run the first of two. The fake's token is 3 bytes."""
        for fmt in ("json", "xml"):
            first = self.search_call(fmt, "a")
            two = first + "\n" + self.search_call(fmt, "b")
            n = len(first) // 3 + 10
            for anthropic in (False, True):
                for stream in (False, True):
                    with self.subTest(fmt=fmt, anthropic=anthropic, stream=stream):
                        self.assertEqual(self.answer(fmt, anthropic, stream, two, max_tokens=n),
                                         ("max_tokens" if anthropic else "length", two[:3 * n], []))
                    with self.subTest(fmt=fmt, anthropic=anthropic, stream=stream, cut_in="prose"):
                        # no marker after the call: only the cut says that the turn is not whole
                        prose = first + "\nDone, and more prose than the limit lets through."
                        self.assertEqual(self.answer(fmt, anthropic, stream, prose, max_tokens=n),
                                         ("max_tokens" if anthropic else "length", prose[:3 * n], []))
                    with self.subTest(fmt=fmt, anthropic=anthropic, stream=stream, cut_in="white space"):
                        # whole calls only, at the limit
                        self.assertEqual(self.answer(fmt, anthropic, stream, first + "\n" * 12, max_tokens=len(first) // 3 + 2),
                                         ("tool_use" if anthropic else "tool_calls", "", [("search", {"query": "a"})]))

    def test_markers_inside_a_value(self):
        values = {"json": ["a </tool_call> b"],
                  "xml": ["a </tool_call> b", "a </tool_call> <tool_call> b", "one\n</parameter>\ntwo", "x</parameter>\n<div>y</div>",
                          "x</parameter>\n<queryx>y"]}   # <queryx> is not the declared <query>
        for fmt, texts in values.items():
            for value in texts:
                self.every_answer({fmt: self.search_call(fmt, value)}, {fmt: ""}, [("search", {"query": value})])
        # the short form of a declared parameter still ends the value before it
        status, out = self.chat(self.xml_srv, [{"role": "user", "content": "__emit__:<tool_call>\n<function=get_weather>\n"
                                "<parameter=city>\nRome\n</parameter>\n<days>\n2\n</parameter>\n</function>\n</tool_call>"}], [WEATHER])
        [call] = out["choices"][0]["message"]["tool_calls"]
        self.assertEqual(json.loads(call["function"]["arguments"]), {"city": "Rome", "days": 2})

    def test_seventeen_calls_send_sixteen(self):
        emitted = {fmt: "\n".join(self.search_call(fmt, str(i)) for i in range(17)) for fmt in ("json", "xml")}
        self.every_answer(emitted, {fmt: "\n" + self.search_call(fmt, "16") for fmt in ("json", "xml")},
                          [("search", {"query": str(i)}) for i in range(16)])

    def test_a_broken_call_after_the_sixteenth_sends_no_call(self):
        """dev89: the calls beyond the limit are read too, and the text after the last of them decides."""
        for more, tail in ((1, '\n<tool_call>\n'), (3, "\n</parameter>"), (0, "\n</tool_call>")):
            self.no_answer_has_a_call({fmt: "\n".join(self.search_call(fmt, str(i)) for i in range(16 + more)) + tail
                                       for fmt in ("json", "xml")})
        many = {fmt: [self.search_call(fmt, str(i)) for i in range(18)] for fmt in ("json", "xml")}
        self.every_answer({fmt: "\n".join(c) + "\nDone." for fmt, c in many.items()},
                          {fmt: "\n" + "\n".join(c[16:]) + "\nDone." for fmt, c in many.items()},
                          [("search", {"query": str(i)}) for i in range(16)])

    def test_a_stop_sequence_in_the_text_after_a_call(self):
        emitted = {fmt: self.search_call(fmt, "a") + "\nDone END more" for fmt in ("json", "xml")}
        self.every_answer(emitted, {"json": "\nDone ", "xml": "\nDone "}, [("search", {"query": "a"})], stop=["END"])

    PROSE = "The tag\n<tool_call> opens a call. " + "It is only named here, so this is prose. " * 8

    def test_a_marker_in_prose_does_not_stop_the_stream(self):
        """dev89: <tool_call> not followed by a call is text, and is streamed as it comes."""
        for fmt, srv in (("json", self.json_srv), ("xml", self.xml_srv)):
            with self.subTest(fmt=fmt):
                resp, data = srv.request("POST", "/v1/chat/completions", {
                    "messages": [{"role": "user", "content": "__emit__:" + self.PROSE}], "tools": [SEARCH],
                    "max_tokens": 4000, "stream": True})
                events, done = parse_sse(data)
                self.assertTrue(done)
                contents = [e["choices"][0]["delta"].get("content") for e in events]
                contents = [c for c in contents if c]
                self.assertGreater(len(contents), 20)
                self.assertEqual("".join(contents), self.PROSE)
                self.assertEqual(events[-1]["choices"][0]["finish_reason"], "stop")

    def test_a_call_after_a_marker_in_prose_is_a_call(self):
        prose = "The <tool_call> tag opens a call."
        emitted = {fmt: prose + "\n" + self.search_call(fmt, "a") for fmt in ("json", "xml")}
        self.every_answer(emitted, {"json": prose, "xml": prose}, [("search", {"query": "a"})])

    def test_a_call_split_at_every_byte_still_parses(self):
        """dev89: the fake's token is 3 bytes, so three paddings cut the marker and what follows it at every byte."""
        for fmt in ("json", "xml"):
            for pad in ("x", "xx", "xxx"):
                self.every_answer({fmt: pad + self.search_call(fmt, "a")}, {fmt: pad}, [("search", {"query": "a"})])

    def test_an_answer_that_ends_after_a_marker_is_text(self):
        """dev89: nothing but white space, or the start of <function=, follows: the answer is text, newline and all."""
        for fmt, tails in (("json", ("", "\n \n")), ("xml", ("", "\n \n", "\n<func"))):
            for tail in tails:
                for anthropic in (False, True):
                    for stream in (False, True):
                        emitted = "Use this:\n<tool_call>" + tail
                        with self.subTest(fmt=fmt, tail=tail, anthropic=anthropic, stream=stream):
                            self.assertEqual(self.answer(fmt, anthropic, stream, emitted),
                                             ("end_turn" if anthropic else "stop", emitted, []))

    def test_a_stop_sequence_and_an_undecided_marker(self):
        """dev89: a stop sequence behind a marker counts once the marker is known to be text, not before."""
        for fmt in ("json", "xml"):
            spaced = self.search_call(fmt, "a").replace("<tool_call>\n", "<tool_call>\n\n\n\n")
            self.every_answer({fmt: spaced}, {fmt: ""}, [("search", {"query": "a"})], stop=["\n\n"])
            for emitted, stop, content in (("a <tool_call>\n\nb", "\n\n", "a <tool_call>"),
                                           ("a <tool_call> b END c", "END", "a <tool_call> b "),
                                           ("a <tool_call> b", "<tool_call>", "a ")):
                for stream in (False, True):
                    with self.subTest(fmt=fmt, emitted=emitted, stream=stream):
                        self.assertEqual(self.answer(fmt, False, stream, emitted, stop=[stop]), ("stop", content, []))

    def test_without_tools_the_text_is_untouched(self):
        emitted = 'a <tool_call> b'
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "__emit__:" + emitted}])
        self.assertEqual(out["choices"][0]["message"]["content"], emitted)

    def test_request_validation(self):
        status, out = self.chat(self.json_srv, [{"role": "user", "content": None}])
        self.assertEqual(status, 400)
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "x"}], [{"type": "function", "function": {}}])
        self.assertEqual(status, 400)
        status, out = self.chat(self.json_srv, [{"role": "user", "content": "x"}], functions=[{"name": "f"}])
        self.assertEqual(status, 400)

    def test_an_empty_assistant_or_tool_message_is_accepted(self):
        """dev89: the client sends the message again with every later request, so a 400 would end the conversation."""
        qwen4 = FakeServer(self.binary, "--tool-format", "qwen4")
        self.addCleanup(qwen4.stop)
        go = {"role": "user", "content": "go"}
        call = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "search", "arguments": '{"query": "x"}'}}]}
        histories = [
            [go, {"role": "assistant", "reasoning_content": "Hm."}],
            [go, {"role": "assistant", "content": None}],
            [go, call, {"role": "tool", "tool_call_id": "c", "content": None}],
            [go, call, {"role": "tool", "tool_call_id": "c"}],
        ]
        for srv in (self.json_srv, self.xml_srv, qwen4):
            for history in histories:
                with self.subTest(last=history[-1]):
                    empty = history[:-1] + [{**history[-1], "content": ""}]
                    prompt = self.rendered(srv, history, [SEARCH])
                    self.assertIn("__prompt__", prompt)
                    self.assertEqual(prompt, self.rendered(srv, empty, [SEARCH]))
        # /v1/messages took a tool result without content already
        resp, data = self.json_srv.request("POST", "/v1/messages", {"model": "redlite", "max_tokens": 4, "messages": [
            go, {"role": "assistant", "content": [{"type": "tool_use", "id": "c", "name": "search", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c"}]}]})
        self.assertEqual(resp.status, 200, data)

    def test_the_other_roles_need_content_and_a_repeated_key_counts_last(self):
        """dev89"""
        refusal = 'every message needs "content" (only an assistant or tool message may leave it out)'
        for role in ("user", "system", "developer"):
            for message in ({"role": role}, {"role": role, "content": None}):
                with self.subTest(message=message):
                    status, out = self.chat(self.json_srv, [message])
                    self.assertEqual((status, out["error"]["message"]), (400, refusal))
        resp, data = self.json_srv.request("POST", "/v1/chat/completions", raw=(
            b'{"max_tokens":100000,"messages":[{"role":"assistant","content":"abc","content":null},'
            b'{"role":"assistant","content":"def","content":[]},{"role":"user","content":"ghi","content":[]},'
            b'{"role":"user","content":null,"content":"__prompt__"}]}'))
        self.assertEqual(resp.status, 200, data)
        prompt = bytes.fromhex(json.loads(data)["choices"][0]["message"]["content"]).decode()
        self.assertIn("__prompt__", prompt)
        for replaced in ("abc", "def", "ghi"):
            self.assertNotIn(replaced, prompt)

    def test_long_agent_sessions_are_accepted(self):
        """dev62: an agent session past 256 messages (two per tool call) was rejected with "too many messages"."""
        msgs = [{"role": "user", "content": "start"}]
        for i in range(400):
            msgs.append({"role": "assistant", "content": None, "tool_calls": [
                {"id": f"c{i}", "type": "function", "function": {"name": "search", "arguments": '{"query": "x"}'}}]})
            msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "nothing"})
        msgs.append({"role": "user", "content": "done?"})
        status, out = self.chat(self.json_srv, msgs, [SEARCH], max_tokens=4)
        self.assertEqual(status, 200, out)

    def test_mutated_tool_bodies_get_200_or_400_and_the_servers_stay_up(self):
        import random
        rng = random.Random(59)
        messages, tools = CONVERSATIONS[3]
        base = json.dumps({"messages": messages, "tools": tools, "max_tokens": 4}).encode()
        for srv in (self.json_srv, self.xml_srv):
            for _ in range(150):
                body = bytearray(base)
                for _ in range(rng.randint(1, 4)):
                    i = rng.randrange(len(body))
                    op = rng.random()
                    if op < 0.4:
                        body[i] = rng.randrange(256)
                    elif op < 0.7:
                        del body[i:i + rng.randint(1, 8)]
                    else:
                        body[i:i] = bytes(rng.choice(b'{}[]",:\\0123456789null') for _ in range(rng.randint(1, 4)))
                resp, _ = srv.request("POST", "/v1/chat/completions", raw=bytes(body))
                self.assertIn(resp.status, (200, 400))
            resp, _ = srv.request("GET", "/health")
            self.assertEqual(resp.status, 200)

    def test_blank_line_before_a_call_still_extends_the_state(self):
        """Qwen3-Next writes 'text.\\n\\n<tool_call>'; the template puts back one newline, so the content keeps one."""
        srv = FakeServer(self.binary, "--tool-format", "json")
        try:
            emitted = 'Reading it.\n\n<tool_call>\n{"name": "search", "arguments": {"query": "x"}}\n</tool_call>'
            first = [{"role": "user", "content": "__emit__:" + emitted}]
            body = {"messages": first, "tools": [SEARCH], "max_tokens": 1000}
            resp, data = srv.request("POST", "/v1/chat/completions", body)
            msg = json.loads(data)["choices"][0]["message"]
            self.assertEqual(msg["content"], "Reading it.\n")
            second = first + [msg, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "none"}]
            resp, data = srv.request("POST", "/v1/chat/completions", {**body, "messages": second})
            self.assertGreater(json.loads(data)["usage"]["prompt_tokens_details"]["cached_tokens"], 0)
        finally:
            srv.stop()

    def test_reserialized_arguments_still_extend_the_state(self):
        """Agents send back the arguments re-serialized ({"city":"Rome"}); the prompt uses json.dumps form anyway."""
        srv = FakeServer(self.binary, "--tool-format", "json")
        try:
            emitted = '<tool_call>\n{"name": "get_weather", "arguments": {"city": "Rome", "days": 2}}\n</tool_call>'
            first = [{"role": "user", "content": "__emit__:" + emitted}]
            body = {"messages": first, "tools": [WEATHER], "max_tokens": 1000}
            resp, data = srv.request("POST", "/v1/chat/completions", body)
            msg = json.loads(data)["choices"][0]["message"]
            for c in msg["tool_calls"]:
                c["function"]["arguments"] = json.dumps(json.loads(c["function"]["arguments"]), separators=(",", ":"))
            second = first + [msg, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "18 C"}]
            resp, data = srv.request("POST", "/v1/chat/completions", {**body, "messages": second})
            self.assertGreater(json.loads(data)["usage"]["prompt_tokens_details"]["cached_tokens"], 0)
        finally:
            srv.stop()

    def test_next_turn_extends_the_state_exactly(self):
        """The assistant turn rendered from the returned tool_calls equals what the model wrote, so the engine keeps
        its state (cached_tokens) instead of re-reading the whole prompt in an agent loop."""
        srv = FakeServer(self.binary, "--tool-format", "json")
        try:
            emitted = 'Checking.\n<tool_call>\n{"name": "get_weather", "arguments": {"city": "Rome"}}\n</tool_call>'
            first = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "__emit__:" + emitted}]
            body = {"messages": first, "tools": [WEATHER], "max_tokens": 1000}
            resp, data = srv.request("POST", "/v1/chat/completions", body)
            msg = json.loads(data)["choices"][0]["message"]
            second = first + [msg, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "18 C"}]
            resp, data = srv.request("POST", "/v1/chat/completions", {**body, "messages": second})
            usage = json.loads(data)["usage"]
            self.assertGreater(usage["prompt_tokens_details"]["cached_tokens"], 0)
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
