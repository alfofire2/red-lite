"""Requests that redlite-server-fuzz (docs/REDLITE_DEV88_FUZZ.md) got a wrong answer for, over HTTP against the echo backend.

The echo backend writes three bytes per token, so a text shifted by one or two bytes is cut in other places.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from test_native_server import FakeServer, _compiler, fake_binary

TOOLS = [{"type": "function", "function": {"name": "f"}}]
CALL = '<tool_call>{"name":"f"}</tool_call>'


@unittest.skipUnless(_compiler(), "no C compiler")
class FuzzRegressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = FakeServer(fake_binary(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.tmp.cleanup()

    def chat(self, output: str, stop: list[str], **fields) -> dict:
        resp, data = self.server.request("POST", "/v1/chat/completions", {
            "messages": [{"role": "user", "content": "__emit__:" + output}], "stop": stop, **fields})
        self.assertEqual(resp.status, 200, data)
        return json.loads(data)["choices"][0]

    def test_overlapping_stops_do_not_depend_on_the_token_boundaries(self):
        for pad in ("", "x", "xx"):
            with self.subTest(pad=pad):
                self.assertEqual(self.chat(pad + "abcd", ["abc", "b"])["message"]["content"], pad + "a")

    def test_stop_sequence_named_is_the_one_complete_first(self):
        for pad in ("", "x", "xx"):
            with self.subTest(pad=pad):
                resp, data = self.server.request("POST", "/v1/messages", {
                    "max_tokens": 50, "messages": [{"role": "user", "content": "__emit__:" + pad + "abcd"}], "stop_sequences": ["abc", "ab"]})
                self.assertEqual(resp.status, 200, data)
                self.assertEqual(json.loads(data)["stop_sequence"], "ab")

    def test_stop_inside_the_opening_of_a_tool_call(self):
        for pad in ("x", "xx", "xxx"):
            with self.subTest(pad=pad):
                choice = self.chat(pad + CALL, ["<tool_call"], tools=TOOLS)
                self.assertEqual((choice["message"]["content"], choice["finish_reason"]), (pad, "stop"))

    def test_stop_across_the_opening_of_a_tool_call(self):
        for pad in ("x", "xx", "xxx"):
            with self.subTest(pad=pad):
                choice = self.chat(pad + CALL, ["x<tool_call>{"], tools=TOOLS)
                self.assertEqual((choice["message"]["content"], choice["finish_reason"]), (pad, "tool_calls"))


    def test_stop_that_ends_where_the_opening_of_a_tool_call_ends(self):
        for pad in ("yx", "yyx", "yyyx"):
            for stop, want in (("x<tool_call>", (pad[:-1], "stop")), ("<tool_call>", (pad, "tool_calls")),
                               ("call>", (pad, "tool_calls"))):
                with self.subTest(pad=pad, stop=stop):
                    choice = self.chat(pad + CALL, [stop], tools=TOOLS)
                    self.assertEqual((choice["message"]["content"], choice["finish_reason"]), want)


if __name__ == "__main__":
    unittest.main()
