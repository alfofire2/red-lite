"""dev86: Qwen4-35B-A3B's chat format in the native server core (--tool-format qwen4 of the fake backend).

- Prompt rendering: the C renderer against the GGUF's own Jinja template (tests/fixtures/chat_template_qwen4.jinja),
  given the messages as llama.cpp at the Qwen4 pin hands them to it (tools as {type, function: {name, description,
  parameters}}, string arguments parsed to objects). The ids against llama-server itself: scripts/dev/qwen4_chat_check.py.
- Thinking: the output up to </think> comes back as reasoning_content, the rest as content and tool_calls.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from test_native_server import FakeServer, parse_sse
import test_native_server_tools as tools_tests
from test_native_server_tools import jinja2

FIXTURES = Path(__file__).resolve().parent / "fixtures"

READ = {"type": "function", "function": {"name": "read", "description": "Read a file.", "parameters": {
    "type": "object", "properties": {"path": {"type": "string", "description": "a \"path\" </x>"},
                                     "limit": {"type": "integer", "minimum": 1}}, "required": ["path"]}}}
BASH = {"type": "function", "function": {"name": "bash", "description": "Run a command.", "parameters": {
    "type": "object", "properties": {"command": {"type": "string"}}}}}


def call(cid, name, args):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


# (messages, tools, extra request fields): the eight-plus conversations of the stage A check
CONVERSATIONS = [
    ([{"role": "user", "content": "Hi"}], None, {}),
    ([{"role": "user", "content": "Hi"}], None, {"reasoning_effort": "off"}),
    ([{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Weather in Rome? é"}], None, {"reasoning_effort": "low"}),
    ([{"role": "user", "content": "a"}, {"role": "assistant", "content": " b \n", "reasoning_content": "\nthink\n"},
      {"role": "user", "content": "c"}], None, {"chat_template_kwargs": {"enable_thinking": False}}),
    ([{"role": "user", "content": "List the files"}], [READ, BASH], {}),
    ([{"role": "system", "content": "You are a coding agent."}, {"role": "user", "content": "Read a.py"},
      {"role": "assistant", "content": "Reading.", "reasoning_content": "I should read it.",
       "tool_calls": [call("c1", "read", {"path": "a.py", "limit": 20})]},
      {"role": "tool", "tool_call_id": "c1", "content": "print(1)\n"},
      {"role": "user", "content": "Now run it"}], [READ, BASH], {"reasoning_effort": "high"}),
    ([{"role": "user", "content": "Two at once"},
      {"role": "assistant", "content": None, "tool_calls": [call("c2", "bash", {"command": "ls"}),
                                                           call("c1", "read", {"path": "b", "limit": 2.5})]},
      {"role": "tool", "tool_call_id": "c1", "content": "B"}, {"role": "tool", "tool_call_id": "c2", "content": "A"}],
     [READ, BASH], {"reasoning_effort": "xhigh"}),
    ([{"role": "user", "content": "x"},
      {"role": "assistant", "content": "", "tool_calls": [call("c1", "bash", {"command": "pwd"})]},
      {"role": "tool", "tool_call_id": "zz", "content": "r1"}, {"role": "tool", "tool_call_id": "c1", "content": "r2"},
      {"role": "user", "content": [{"type": "text", "text": "p1"}, {"type": "text", "text": "p2"}]}],
     [BASH], {"reasoning_effort": "none"}),
    ([{"role": "developer", "content": "d"}, {"role": "user", "content": "q"},
      {"role": "assistant", "content": "a1", "reasoning_content": "r1"}, {"role": "user", "content": "q2"}], None, {}),
]


def render_jinja(template: str, messages: list, tools: list | None, extra: dict) -> str:
    from jinja2 import nodes
    from jinja2.ext import Extension
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    class Generation(Extension):
        tags = {"generation"}

        def parse(self, parser):
            lineno = next(parser.stream).lineno
            return nodes.Scope(parser.parse_statements(["name:endgeneration"], drop_needle=True), lineno=lineno)

    def raise_exception(message):
        raise ValueError(message)

    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=[Generation])
    env.globals["raise_exception"] = raise_exception
    env.filters["tojson"] = lambda x, **_: json.dumps(x, ensure_ascii=False)
    kwargs = dict(extra.get("chat_template_kwargs", {}))
    effort = extra.get("reasoning_effort")
    if effort in ("none", "off"):
        kwargs["enable_thinking"] = False
    elif effort:
        kwargs["reasoning_effort"] = effort
    return env.from_string(template).render(messages=messages, tools=tools, add_generation_prompt=True, **kwargs)


def as_llama_messages(messages: list) -> list:
    """What llama.cpp hands the template: null content as "", arguments as objects."""
    out = []
    for m in messages:
        m = json.loads(json.dumps(m))
        if m.get("content") is None:
            m["content"] = ""
        if isinstance(m["content"], list):
            m["content"] = "".join(p["text"] for p in m["content"])
        for c in m.get("tool_calls", []):
            c["function"]["arguments"] = json.loads(c["function"]["arguments"])
        out.append(m)
    return out

NULL, INT, STR = {"type": "null"}, {"type": "integer"}, {"type": "string"}
MODEL = {"type": "object", "properties": {"a": INT}}
DEFS = {"E": MODEL, "Hop": {"$ref": "#/$defs/E"}, "Loop": {"$ref": "#/$defs/Loop"}, "Name": STR,
        "Tree": {"anyOf": [INT, {"$ref": "#/$defs/Tree"}, {"$ref": "#/$defs/Tree"}, {"$ref": "#/$defs/Tree"}]},
        "OrText": {"anyOf": [INT, {"oneOf": [NULL, {"$ref": "#/$defs/Name"}]}]},
        "R17": INT, **{f"R{i}": {"$ref": f"#/$defs/R{i + 1}"} for i in range(1, 17)}}
# dev89: the schema of a parameter, the text the model writes, the value the client gets
TYPED = [
    (INT, "5", 5),
    ({"anyOf": [INT, NULL]}, "5", 5),
    ({"anyOf": [INT, NULL]}, "null", None),
    ({"type": ["integer", "null"]}, "5", 5),
    ({"anyOf": [{"type": "array", "items": STR}, NULL]}, '["a"]', ["a"]),
    ({"$ref": "#/$defs/E"}, '{"a": 1}', {"a": 1}),
    ({"$ref": "#/definitions/D"}, '{"a": 1}', {"a": 1}),
    ({"$ref": "#/$defs/Hop"}, '{"a": 1}', {"a": 1}),
    ({"anyOf": [{"$ref": "#/$defs/E"}, NULL]}, '{"a": 1}', {"a": 1}),
    ({"$ref": "#/$defs/R2"}, "5", 5),                      # 16 hops
    ({"enum": [1, 2]}, "1", 1),
    ({"const": 7}, "7", 7),
    ({"oneOf": [INT, {"type": "boolean"}]}, "true", True),
    ({"allOf": [{"$ref": "#/$defs/E"}], "description": "d"}, '{"a": 1}', {"a": 1}),
    ({"allOf": [{"description": "says nothing"}, INT]}, "5", 5),
    ({"allOf": [STR, INT]}, "5", 5),
    ({"properties": {"a": INT}}, '{"a": 1}', {"a": 1}),
    ({"items": INT}, "[1]", [1]),
    ({"required": ["a"]}, '{"a": 1}', {"a": 1}),
    ({"additionalProperties": INT}, '{"a": 1}', {"a": 1}),
    ({"type": "object", "anyOf": [{"description": "d"}]}, '{"a": 1}', {"a": 1}),   # the type decides
    ({"anyOf": [INT, NULL]}, "five", "five"),              # not JSON: the text
]
# ... and those whose value stays the text the model wrote
TEXT = [
    (STR, "5"), (STR, '{"a": 1}'), (STR, "true"), (STR, "None"),
    ({"type": ["integer", "string"]}, "5"),
    ({"anyOf": [INT, STR]}, "5"),
    ({"oneOf": [INT, STR]}, "5"),
    ({"allOf": [STR, {"description": "d"}]}, "5"),
    ({"const": "5"}, "5"), ({"enum": [1, "5"]}, "5"),
    ({"$ref": "#/$defs/Name"}, "5"), ({"$ref": "#/$defs/OrText"}, "5"),
    ({"$ref": "#/$defs/Loop"}, "5"), ({"$ref": "#/$defs/Tree"}, "5"),
    ({"$ref": "#/$defs/Missing"}, "5"), ({"$ref": "https://example.com/e.json"}, "5"), ({"$ref": 5}, "5"),
    ({"$ref": "#/$defs/R1"}, "5"),                         # 17 hops
    ({}, "5"), ({"description": "d"}, "5"), (True, "5"), ({"type": [], "enum": [], "anyOf": []}, "5"),
]


def xml_call(name, args):
    params = "".join(f"<parameter={k}>\n{v}\n</parameter>\n" for k, v in args)
    return f"<tool_call>\n<function={name}>\n{params}</function>\n</tool_call>"


class Qwen4FormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools_tests.ToolCallTests.setUpClass.__func__(cls)   # builds the fake (json_srv, xml_srv)
        cls.srv = FakeServer(cls.binary, "--tool-format", "qwen4")
        cls.addClassCleanup(cls.srv.stop)

    def chat(self, messages, tools=None, **extra):
        body = {"model": "redlite", "messages": messages, **extra}
        if tools is not None:
            body["tools"] = tools
        resp, data = self.srv.request("POST", "/v1/chat/completions", body)
        return resp.status, json.loads(data)

    def rendered(self, messages, tools, extra):
        """The fake's __prompt__ reply: hex, so with thinking on all of it comes back as reasoning_content."""
        status, out = self.chat(messages, tools, max_tokens=100000, **extra)
        self.assertEqual(status, 200, out)
        msg = out["choices"][0]["message"]
        return bytes.fromhex(msg["content"] or msg.get("reasoning_content", "")).decode()

    @unittest.skipUnless(jinja2, "jinja2 not installed")
    def test_prompt_matches_the_jinja_template(self):
        template = (FIXTURES / "chat_template_qwen4.jinja").read_text()
        for messages, tools, extra in CONVERSATIONS:
            with self.subTest(messages=len(messages), tools=bool(tools), extra=extra):
                full = messages + [{"role": "user", "content": "__prompt__"}]
                expected = render_jinja(template, as_llama_messages(full), tools, extra)
                self.assertEqual(self.rendered(full, tools, extra), expected)

    def test_tool_results_follow_the_calls_order(self):
        messages, tools, extra = CONVERSATIONS[6]
        prompt = self.rendered(messages + [{"role": "user", "content": "__prompt__"}], tools, extra)
        self.assertLess(prompt.index("tool\nA\n"), prompt.index("tool\nB\n"))

    def test_non_thinking_preset_applies_when_the_effort_is_off(self):
        """dev87: --qwen4-preset gives the fake the Qwen4 server's non-thinking sampling; only for effort off, only for unset fields."""
        srv = FakeServer(self.binary, "--tool-format", "qwen4", "--qwen4-preset")
        try:
            def params(**extra):
                _, data = srv.request("POST", "/v1/chat/completions",
                                      {"messages": [{"role": "user", "content": "__params__"}], "max_tokens": 200, **extra})
                return json.loads(data)["choices"][0]["message"]
            def line(m):   # thinking comes back as reasoning_content, off as content
                return m["content"] or m["reasoning_content"]
            self.assertIn("temperature=0.70 top_p=0.80 top_k=20", line(params(reasoning_effort="none")))
            self.assertIn("presence=1.50", line(params(reasoning_effort="none")))
            self.assertIn("temperature=0.00 top_p=0.80 top_k=20", line(params(reasoning_effort="none", temperature=0)))
            self.assertIn("presence=0.00", line(params(reasoning_effort="none", temperature=0)))
            self.assertIn("temperature=0.70 top_p=0.95 top_k=40", line(params()))   # thinking: the config defaults
            self.assertIn("presence=0.00", line(params()))
        finally:
            srv.stop()

    def test_a_named_tool_is_forced(self):
        """dev89: tool_choice with a name ends the prompt in the call's opening; the answer is that one call."""
        prefix = "<|im_start|>assistant\n<think></think><tool_call>\n<function=read>\n"
        ask = [{"role": "user", "content": "__prompt__"}]
        forced = {"tool_choice": {"type": "function", "function": {"name": "read"}}}
        def prompt(extra):   # the fake's __prompt__ comes back in hex: cut at nothing, it is prose to a forced request
            _, out = self.chat(ask, [READ], max_tokens=100000, **extra)
            msg = out["choices"][0]["message"]
            return bytes.fromhex(msg["content"] or msg.get("reasoning_content", "")).decode()
        got = prompt(forced)
        self.assertEqual(got[-len(prefix):], prefix)
        self.assertEqual(got.split("\n")[1], prompt({}).split("\n")[1])   # the effort line stays
        # choices that are not a named tool, and the other formats, render as before
        for choice in ("auto", "required", {"type": "auto"}, {"type": "other", "function": {"name": "nope"}}):
            with self.subTest(choice=choice):
                self.assertEqual(prompt({"tool_choice": choice}), prompt({}))

        text = "<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>"
        for stream in (False, True):
            for emitted in (text, text + "\n<tool_call>\n<function=read>\n</function>\n</tool_call>", text + " and more"):
                for api, got_calls in (("openai", self.forced_openai(emitted, stream)), ("anthropic", self.forced_anthropic(emitted, stream))):
                    with self.subTest(api=api, stream=stream, emitted=emitted):
                        self.assertEqual(got_calls, ("", [("read", {"path": "a.py"})], "tool_calls" if api == "openai" else "tool_use"))
            for api, answer in (("openai", self.forced_openai("No, I will not.", stream)), ("anthropic", self.forced_anthropic("No, I will not.", stream))):
                with self.subTest(api=api, stream=stream):
                    self.assertEqual(answer, ("No, I will not.", [], "stop" if api == "openai" else "end_turn"))
        self.assertIn(" bytes after the forced call not sent: ", self.srv.err())

        other = {"type": "function", "function": {"name": "nope"}}
        for body, tools, message in (
                ({"tool_choice": other}, [READ], 'tool_choice names "nope", which is not in tools'),
                ({"tool_choice": other}, None, 'tool_choice names "nope", which is not in tools'),
                ({"tool_choice": {"type": "function"}}, [READ], "tool_choice needs the name of a tool"),
                ({"tool_choice": {"type": "function", "function": {"name": ""}}}, [READ], "tool_choice needs the name of a tool")):
            with self.subTest(body=body, tools=bool(tools)):
                status, out = self.chat([{"role": "user", "content": "hi"}], tools, **body)
                self.assertEqual((status, out["error"]["message"]), (400, message))
        for choice, message in (({"type": "tool", "name": "nope"}, 'tool_choice names "nope", which is not in tools'),
                                ({"type": "tool"}, "tool_choice needs the name of a tool")):
            for path in ("/v1/messages", "/v1/messages/count_tokens"):
                with self.subTest(choice=choice, path=path):
                    resp, data = self.srv.request("POST", path, {"max_tokens": 9, "messages": [{"role": "user", "content": "hi"}],
                                                                  "tools": [{"name": "read", "input_schema": {"type": "object"}}], "tool_choice": choice})
                    self.assertEqual((resp.status, json.loads(data)["error"]["message"]), (400, message))
        # the other formats check the name and then act as auto
        for name, srv in (("json", self.json_srv), ("xml", self.xml_srv)):
            with self.subTest(format=name):
                body = {"messages": [{"role": "user", "content": "hi"}], "tools": [READ], "tool_choice": {"type": "function", "function": {"name": "read"}}}
                _, data = srv.request("POST", "/v1/chat/completions", body)
                self.assertEqual(json.loads(data)["choices"][0]["message"]["content"], "Echo: hi")
                resp, _ = srv.request("POST", "/v1/chat/completions", {**body, "tool_choice": other})
                self.assertEqual(resp.status, 400)

    def test_a_forced_call_cut_at_a_quoted_closing_tag_is_not_sent(self):
        """dev89: nothing escapes a marker inside a value, so a forced call fails closed as any other does."""
        quoted = "<parameter=path>\nExample: </parameter>\n</function>\n</tool_call>"
        first = "<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>"
        rows = [(quoted + "\nThe end.\n</parameter>\n</function>\n</tool_call>", None),   # the real closing tags follow the quote
                (quoted + "\n<tool_call>\n<function=read>\n</function>\n</tool_call>\n</parameter>\n</function>\n</tool_call>", None),
                (first + "\n<tool_call>\n<function=read>\n<parameter=path>\nb\n</parameter>", None),   # a second call, cut
                (first + "\n<tool_call>\n<funct", None),
                (quoted + "\nand the value goes on and on", len(quoted) // 3 + 4)]   # max_tokens cut it before its real end
        for emitted, max_tokens in rows:
            want = emitted if max_tokens is None else emitted[:3 * max_tokens]   # the fake's tokens are 3 bytes
            for stream in (False, True):
                for api, ask, reason in (("openai", self.forced_openai, "stop" if max_tokens is None else "length"),
                                         ("anthropic", self.forced_anthropic, "end_turn" if max_tokens is None else "max_tokens")):
                    with self.subTest(api=api, stream=stream, emitted=emitted):
                        self.assertEqual(ask(emitted, stream, max_tokens or 100000), (want, [], reason))

    def test_a_second_whole_call_does_not_cost_a_forced_one(self):
        """dev89: max_tokens right after the second whole call: nothing was cut, the first call is sent."""
        call = "<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>"
        both = call + "\n<tool_call>\n<function=read>\n</function>\n</tool_call>"
        both = both.replace("\n<tool_call>", "\n" * (1 + -len(both) % 3) + "<tool_call>", 1)   # the fake's tokens are 3 bytes
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.assertEqual(self.forced_openai(both + "\nmore", stream, len(both) // 3), ("", [("read", {"path": "a.py"})], "tool_calls"))
                self.assertEqual(self.forced_openai(both + "\nmore", stream, len(both) // 3 + 1)[1], [])   # text that was cut

    def test_a_tool_choice_that_cannot_be_forced(self):
        """dev89: Claude Code's web search names a server-side tool, which is skipped: auto, not a 400."""
        messages = [{"role": "user", "content": "hi"}]
        search = {"type": "web_search_20250305", "name": "web_search", "max_uses": 8}
        read = {"name": "read", "input_schema": {"type": "object"}}
        for srv in (self.srv, self.json_srv):
            for tools in ([search], [read, search]):
                for path in ("/v1/messages", "/v1/messages/count_tokens"):
                    with self.subTest(tools=len(tools), path=path):
                        resp, data = srv.request("POST", path, {"max_tokens": 50, "messages": messages, "tools": tools,
                                                                "tool_choice": {"type": "tool", "name": "web_search"}})
                        self.assertEqual(resp.status, 200, data)
                        if path == "/v1/messages":
                            self.assertEqual(json.loads(data)["stop_reason"], "end_turn")

    def test_the_flat_form_and_a_repeated_tool_choice(self):
        """dev89: flat tools take a flat choice; of two tool_choice members the last one counts."""
        call = "<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>"
        flat = {"type": "function", "name": "read", "parameters": {"type": "object"}}
        named = {"type": "function", "function": {"name": "read"}}
        def ask(tools, choices, text):   # a body with tool_choice more than once
            body = json.dumps({"messages": [{"role": "user", "content": text}], "tools": tools, "max_tokens": 100000})
            raw = body[:-1] + "".join(', "tool_choice": ' + json.dumps(c) for c in choices) + "}"
            resp, data = self.srv.request("POST", "/v1/chat/completions", raw=raw.encode())
            self.assertEqual(resp.status, 200, data)
            return json.loads(data)["choices"][0]
        with self.subTest("flat"):
            self.assertEqual(ask([flat], [{"type": "function", "name": "read"}], "__emit__:" + call)["finish_reason"], "tool_calls")
        with self.subTest("none, then a name"):
            prompt = bytes.fromhex(ask([READ], ["none", named], "__prompt__")["message"]["content"]).decode()
            self.assertIn("<tools>", prompt)
        self.assertEqual(ask([READ], [named, "none"], "__emit__:no")["finish_reason"], "stop")

    def forced_openai(self, emitted, stream, max_tokens=100000):
        """(content, calls, finish) of a request that forces "read" and whose model writes emitted."""
        body = {"messages": [{"role": "user", "content": "__emit__:" + emitted}], "tools": [READ], "stream": stream, "max_tokens": max_tokens,
                "tool_choice": {"type": "function", "function": {"name": "read"}}}
        _, data = self.srv.request("POST", "/v1/chat/completions", body)
        if not stream:
            choice = json.loads(data)["choices"][0]
            msg = choice["message"]
            self.assertNotIn("reasoning_content", msg)
            return msg["content"] or "", [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in msg.get("tool_calls", [])], choice["finish_reason"]
        events, _ = parse_sse(data)
        choices = [c for e in events for c in e["choices"]]
        calls = [t for c in choices for t in c["delta"].get("tool_calls", [])]
        return ("".join(c["delta"].get("content", "") for c in choices),
                [(t["function"]["name"], json.loads(t["function"]["arguments"])) for t in calls], choices[-1]["finish_reason"])

    def forced_anthropic(self, emitted, stream, max_tokens=100000):
        body = {"messages": [{"role": "user", "content": "__emit__:" + emitted}], "tools": [{"name": "read", "input_schema": {"type": "object"}}],
                "stream": stream, "max_tokens": max_tokens, "tool_choice": {"type": "tool", "name": "read"}}
        _, data = self.srv.request("POST", "/v1/messages", body)
        if not stream:
            out = json.loads(data)
            return ("".join(b["text"] for b in out["content"] if b["type"] == "text"),
                    [(b["name"], b["input"]) for b in out["content"] if b["type"] == "tool_use"], out["stop_reason"])
        events = [json.loads(x[6:]) for x in data.decode().splitlines() if x.startswith("data: {")]
        names = [e["content_block"]["name"] for e in events if e["type"] == "content_block_start" and e["content_block"]["type"] == "tool_use"]
        deltas = [e["delta"] for e in events if e["type"] == "content_block_delta"]
        inputs = "".join(d.get("partial_json", "") for d in deltas)
        return ("".join(d.get("text", "") for d in deltas), [(n, json.loads(inputs)) for n in names],
                next(e["delta"]["stop_reason"] for e in events if e["type"] == "message_delta"))

    def test_a_forced_request_takes_the_non_thinking_preset(self):
        """dev89: its answer has no thinking."""
        srv = FakeServer(self.binary, "--tool-format", "qwen4", "--qwen4-preset")
        try:
            _, data = srv.request("POST", "/v1/chat/completions", {
                "messages": [{"role": "user", "content": "__params__"}], "max_tokens": 200, "tools": [READ],
                "tool_choice": {"type": "function", "function": {"name": "read"}}})
            self.assertIn("temperature=0.70 top_p=0.80 top_k=20", json.loads(data)["choices"][0]["message"]["content"])
        finally:
            srv.stop()

    def test_unknown_effort_is_a_400(self):
        """The fake with --tool-format qwen4 refuses the effort the template refuses, as the Qwen4 backend does."""
        status, out = self.chat([{"role": "user", "content": "hi"}], reasoning_effort="turbo")
        self.assertEqual(status, 400)

    def test_thinking_comes_back_as_reasoning_content(self):
        emitted = "\nLet me think.\n</think>\n\nThe answer is 4."
        status, out = self.chat([{"role": "user", "content": "__emit__:" + emitted}])
        msg = out["choices"][0]["message"]
        self.assertEqual(msg["reasoning_content"], "Let me think.")
        self.assertEqual(msg["content"], "The answer is 4.")
        resp, data = self.srv.request("POST", "/v1/chat/completions", {
            "messages": [{"role": "user", "content": "__emit__:" + emitted}], "stream": True})
        events, done = parse_sse(data)
        self.assertTrue(done)
        deltas = [e["choices"][0]["delta"] for e in events]
        self.assertEqual("".join(d.get("reasoning_content", "") for d in deltas), "Let me think.")
        self.assertEqual("".join(d.get("content", "") for d in deltas), "The answer is 4.")

    def test_thinking_off_is_all_content(self):
        status, out = self.chat([{"role": "user", "content": "__emit__:Plain </think> text"}], reasoning_effort="off")
        msg = out["choices"][0]["message"]
        self.assertNotIn("reasoning_content", msg)
        self.assertEqual(msg["content"], "Plain </think> text")

    def test_unclosed_thinking_is_reasoning(self):
        status, out = self.chat([{"role": "user", "content": "__emit__:\nstill thinking \n"}])
        msg = out["choices"][0]["message"]
        self.assertEqual(msg["reasoning_content"], "still thinking")
        self.assertEqual(msg["content"], "")

    def test_tool_call_after_thinking(self):
        emitted = ("\nI will read it.\n</think>\n\nReading.\n<tool_call>\n<function=read>\n<parameter=path>\na.py\n"
                   "</parameter>\n<parameter=limit>\n20\n</parameter>\n</function>\n</tool_call>")
        status, out = self.chat([{"role": "user", "content": "__emit__:" + emitted}], [READ])
        choice = out["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        self.assertEqual(choice["message"]["reasoning_content"], "I will read it.")
        self.assertEqual(choice["message"]["content"], "Reading.")
        [c] = choice["message"]["tool_calls"]
        self.assertEqual((c["function"]["name"], json.loads(c["function"]["arguments"])), ("read", {"path": "a.py", "limit": 20}))

    def test_split_close_tag_across_tokens(self):
        """</think> arriving in pieces (the fake emits three bytes at a time) is still found."""
        emitted = "ab</think>cd"
        status, out = self.chat([{"role": "user", "content": "__emit__:" + emitted}])
        msg = out["choices"][0]["message"]
        self.assertEqual((msg["reasoning_content"], msg["content"]), ("ab", "cd"))

    def typed_arguments(self, rows):
        """The arguments of one call with a parameter per row, over both XML formats, both routes, with and without a stream."""
        schema = {"type": "object", "properties": {f"p{i}": r[0] for i, r in enumerate(rows)}, "$defs": DEFS, "definitions": {"D": MODEL}}
        text = xml_call("t", [(f"p{i}", r[1]) for i, r in enumerate(rows)])
        for name, srv, before in (("qwen4", self.srv, "</think>"), ("xml", self.xml_srv, "")):
            body = {"messages": [{"role": "user", "content": "__emit__:" + before + text}], "max_tokens": 100000}
            chat = {**body, "tools": [{"type": "function", "function": {"name": "t", "parameters": schema}}]}
            messages = {**body, "tools": [{"name": "t", "input_schema": schema}]}
            _, data = srv.request("POST", "/v1/chat/completions", chat)
            [c] = json.loads(data)["choices"][0]["message"]["tool_calls"]
            yield f"{name} chat", json.loads(c["function"]["arguments"])
            events, _ = parse_sse(srv.request("POST", "/v1/chat/completions", {**chat, "stream": True})[1])
            yield f"{name} chat stream", json.loads("".join(
                c["function"]["arguments"] for e in events for c in e["choices"][0]["delta"].get("tool_calls", [])))
            _, data = srv.request("POST", "/v1/messages", messages)
            [c] = [b for b in json.loads(data)["content"] if b["type"] == "tool_use"]
            yield f"{name} messages", c["input"]
            _, data = srv.request("POST", "/v1/messages", {**messages, "stream": True})
            deltas = [json.loads(x[6:]).get("delta", {}) for x in data.decode().splitlines() if x.startswith("data: {")]
            yield f"{name} messages stream", json.loads("".join(d.get("partial_json", "") for d in deltas))

    def check_arguments(self, rows):
        for where, got in self.typed_arguments(rows):
            for i, (schema, text, want) in enumerate(rows):
                with self.subTest(where=where, schema=schema, text=text):
                    self.assertEqual(json.dumps(got[f"p{i}"]), json.dumps(want))   # 1 is not True

    def test_schemas_that_are_not_text_give_typed_arguments(self):
        self.check_arguments(TYPED)

    def test_schemas_that_may_be_text_or_say_nothing_give_strings(self):
        self.check_arguments([(schema, text, text) for schema, text in TEXT])

    def test_python_words_are_json_only_as_the_whole_value_of_a_typed_parameter(self):
        flag, maybe = {"type": "boolean"}, {"anyOf": [INT, NULL]}
        self.check_arguments([
            (flag, "True", True), (flag, "False", False), (maybe, "None", None), ({"$ref": "#/$defs/E"}, "None", None),
            (flag, "TRUE", "TRUE"), (flag, " True", " True"), (flag, "True.", "True."), (flag, "Tru", "Tru"), (maybe, "Nones", "Nones"),
            ({"type": "array"}, "[True]", "[True]"), (STR, "True", "True"), ({"anyOf": [flag, STR]}, "False", "False"), ({}, "None", "None")])

    def test_undeclared_parameters_and_tools_give_strings(self):
        for tool in ({"name": "t"}, {"name": "t", "parameters": {"$defs": DEFS}}, {"name": "other", "parameters": MODEL}):
            with self.subTest(tool=tool["name"]):
                _, out = self.chat([{"role": "user", "content": "__emit__:</think>" + xml_call("t", [("a", "5")])}],
                                   [{"type": "function", "function": tool}])
                [c] = out["choices"][0]["message"]["tool_calls"]
                self.assertEqual(json.loads(c["function"]["arguments"]), {"a": "5"})

    def test_a_wide_circular_schema_does_not_hold_the_server(self):
        """64 references to itself, 16 hops deep, would be 64**16 branches: the walk has a budget."""
        branches = [{"$ref": "#/$defs/T"}] * 64
        for name, params in (("fan", {"T": {"allOf": branches}}),
                             ("enum", {"T": {"allOf": [{"$ref": "#/$defs/E"}] * 100000}, "E": {"enum": [1] * 100000}})):
            with self.subTest(name=name):
                params = {"properties": {"a": {"$ref": "#/$defs/T"}, "b": INT}, "$defs": params}
                _, out = self.chat([{"role": "user", "content": "__emit__:</think>" + xml_call("t", [("a", "five"), ("b", "5")])}],
                                   [{"type": "function", "function": {"name": "t", "parameters": params}}])
                [c] = out["choices"][0]["message"]["tool_calls"]
                self.assertEqual(json.loads(c["function"]["arguments"]), {"a": "five", "b": 5})

    def test_a_typed_call_renders_back_as_the_model_wrote_it(self):
        """The next prompt holds the call as written, so the state is reused, when lists and objects have json.dumps spacing."""
        schemas = {"i": {"anyOf": [INT, NULL]}, "b": {"enum": [True, False]}, "n": {"anyOf": [INT, NULL]},
                   "l": {"anyOf": [{"type": "array"}, NULL]}, "o": {"$ref": "#/$defs/E"}}
        tool = {"type": "function", "function": {"name": "t", "description": "", "parameters": {"properties": schemas, "$defs": DEFS}}}
        for name, before in (("qwen4", "</think>"), ("xml", "")):
            for l, same in (('["a", {"b": 1.5}]', True), ('["a",{"b":1.5}]', False)):
                with self.subTest(format=name, l=l):
                    srv = FakeServer(self.binary, "--tool-format", name)
                    try:
                        text = xml_call("t", [("i", "5"), ("b", "true"), ("n", "null"), ("l", l), ("o", '{"a": 1}')])
                        first = [{"role": "user", "content": "__emit__:" + before + text}]
                        body = {"tools": [tool], "max_tokens": 100000}
                        _, data = srv.request("POST", "/v1/chat/completions", {**body, "messages": first})
                        msg = json.loads(data)["choices"][0]["message"]
                        turn = first + [msg, {"role": "tool", "tool_call_id": msg["tool_calls"][0]["id"], "content": "ok"}]
                        _, data = srv.request("POST", "/v1/chat/completions", {**body, "messages": turn})
                        self.assertEqual(json.loads(data)["usage"]["prompt_tokens_details"]["cached_tokens"] > 0, same)
                        _, data = srv.request("POST", "/v1/chat/completions",
                                              {**body, "messages": turn + [{"role": "user", "content": "__prompt__"}]})
                        msg = json.loads(data)["choices"][0]["message"]
                        prompt = bytes.fromhex(msg["content"] or msg["reasoning_content"]).decode()
                        self.assertEqual(prompt.count(text), 2 if same else 1)   # the user's message holds it once
                    finally:
                        srv.stop()


if __name__ == "__main__":
    unittest.main()
