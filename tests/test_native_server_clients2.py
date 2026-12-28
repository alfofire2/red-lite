"""dev88, dev89: the second half of test_native_server_clients.py: large bodies, deadlines, reader threads, request ids
and the log, against the fake backend (no model). Two files so that scripts/dev/run_tests.py can run them side by side.
"""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from test_agent_eval import ae
from test_native_server import FakeServer, _compiler
from test_native_server_anthropic import parse_events
import test_native_server_clients as clients   # the module, not its class: its tests must not run twice
from test_native_server_clients import CHAT, MESSAGES, PINGS


@unittest.skipUnless(_compiler(), "no C compiler available")
class MoreClientTests(unittest.TestCase):
    setUpClass = classmethod(clients.ClientTests.setUpClass.__func__)
    tearDownClass = classmethod(clients.ClientTests.tearDownClass.__func__)
    server, body, post, open, log = (clients.ClientTests.server, clients.ClientTests.body, clients.ClientTests.post,
                                     clients.ClientTests.open, clients.ClientTests.log)
    answer = clients.ClientTests.answer
    COUNT, together, assert_shutdown_status = (clients.ClientTests.COUNT, clients.ClientTests.together,
                                               clients.ClientTests.assert_shutdown_status)

    # ---- after the review: large bodies, deadlines, the log, Expect

    DEADLINES = "1000,1000,500,2000"   # header, body grace, drain without a key, drain (milliseconds)

    def impatient(self, *args) -> FakeServer:
        with mock.patch.dict(os.environ, {"REDLITE_FAKE_DEADLINES_MS": self.DEADLINES}):
            return self.server(*args)

    def keyed(self) -> str:
        key = Path(self.tmp.name) / "key"
        key.write_text("sk-test-key\n")
        return str(key)

    def connect(self, srv, data=b"") -> socket.socket:
        sock = socket.create_connection(("127.0.0.1", srv.port), timeout=15)
        self.addCleanup(sock.close)
        sock.sendall(data)
        return sock

    def head(self, length, *headers) -> bytes:
        lines = [f"POST {CHAT} HTTP/1.1", "Host: x", f"Content-Length: {length}", *headers]
        return "\r\n".join(lines).encode() + b"\r\n\r\n"

    def test_health_answers_after_a_body_of_millions_of_values(self):
        srv = self.server()
        body = b'{"model":"m","messages":[{"role":"user","content":"hi"}],"tools":[' + b"0," * (15 << 20) + b"0]}"
        sock = self.connect(srv, self.head(len(body)) + body)
        t0 = time.monotonic()
        self.assertEqual(srv.request("GET", "/health")[0].status, 200)
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertIn(b"too many JSON values (limit 1000000)", self.answer(sock))

    def test_a_body_holds_at_most_a_million_json_values(self):
        srv = self.server()
        def body(zeros):   # 8 other values: the root, "m", 1, messages, one message, "user", the text, pad
            return (b'{"model":"m","max_tokens":1,"messages":[{"role":"user","content":"a, [b] {c}: \\" d"}],"pad":['
                    + b",".join([b"0"] * zeros) + b"]}")
        for path, shape in ((CHAT, None), (MESSAGES, "error"), (self.COUNT, "error")):
            self.assertEqual(srv.request("POST", path, raw=body(999992))[0].status, 200, path)
            resp, data = srv.request("POST", path, raw=body(999993))
            out = json.loads(data)
            self.assertEqual((resp.status, out.get("type"), out["error"]["message"]),
                             (400, shape, "too many JSON values (limit 1000000)"), path)
        # OpenAI carries a call's arguments as a string of JSON, which is parsed into values of its own
        call = {"id": "c", "type": "function", "function": {"name": "f", "arguments": "[" + "0," * 1000000 + "0]"}}
        resp, data = self.post(srv, CHAT, messages=[{"role": "user", "content": "Go"},
                                                    {"role": "assistant", "content": None, "tool_calls": [call]},
                                                    {"role": "tool", "tool_call_id": "c", "content": "ok"}])
        self.assertEqual(resp.status, 400)
        self.assertIn(b"too many JSON values", data)

    def trickle(self, sock, data) -> tuple[bytes, float]:
        """data one byte every 0.3 s until the server answers; the answer and the seconds it took."""
        t0 = time.monotonic()
        for i in range(len(data)):
            sock.sendall(data[i:i + 1])
            if select.select([sock], [], [], 0.3)[0]:
                break
        return self.answer(sock), time.monotonic() - t0

    def test_a_slow_header_block_has_one_deadline(self):
        srv = self.impatient()
        sock = self.connect(srv, b"P")
        answer, took = self.trickle(sock, b"OST /v1/chat/completions HTTP/1.1\r\n")
        self.assertTrue(answer.startswith(b"HTTP/1.1 408 "), answer)
        self.assertTrue(0.8 < took < 5, took)

    def test_a_body_that_stalls_has_a_deadline(self):
        srv = self.impatient()
        answer, took = self.trickle(self.connect(srv, self.head(1000)), b"{" * 100)
        self.assertTrue(answer.startswith(b"HTTP/1.1 408 "), answer)
        self.assertTrue(0.8 < took < 5, took)
        self.assertEqual(srv.request("GET", "/health")[0].status, 200)

    def test_a_body_is_given_time_for_the_bytes_that_arrived(self):
        srv = self.impatient()   # 1 s of grace plus 1 s for each 16 KiB received
        body = json.dumps(self.body("x" * (320 << 10))).encode()
        sock = self.connect(srv, self.head(len(body)))
        t0 = time.monotonic()
        for i in range(0, len(body), 8192):   # 160 KiB/s, ten times the minimum: a slow test machine still keeps up
            sock.sendall(body[i:i + 8192])
            time.sleep(0.05)
        self.assertGreater(time.monotonic() - t0, 1.5)   # longer than the grace
        self.assertTrue(sock.recv(4096).startswith(b"HTTP/1.1 200 "))
        sock = self.connect(srv, self.head(32 << 20))   # a large length declared buys nothing
        t0 = time.monotonic()
        while not select.select([sock], [], [], 0.1)[0] and time.monotonic() - t0 < 5:
            sock.sendall(b"{")
        self.assertTrue(self.answer(sock).startswith(b"HTTP/1.1 408 "))
        self.assertTrue(0.8 < time.monotonic() - t0 < 4.5, time.monotonic() - t0)

    def test_a_body_that_goes_silent_is_dropped_whatever_it_earned(self):
        srv = self.impatient()   # 1 s of grace; 64 KiB would have earned 4 s more
        sock = self.connect(srv, self.head(1 << 20) + b"x" * (64 << 10))
        t0 = time.monotonic()
        self.assertTrue(self.answer(sock).startswith(b"HTTP/1.1 408 "))
        self.assertTrue(0.8 < time.monotonic() - t0 < 3.5, time.monotonic() - t0)
        sock = self.connect(srv, self.head(1 << 20) + b"x" * (64 << 10))   # the same, then a byte now and then
        answer, took = self.trickle(sock, b"x" * 100)
        self.assertTrue(answer.startswith(b"HTTP/1.1 408 "), answer)
        self.assertTrue(0.8 < took < 3.5, took)
        self.quick_health(srv)

    # ---- requests are read off the accepting thread

    def quick_health(self, srv, seconds=3.0):
        t0 = time.monotonic()
        self.assertEqual(srv.request("GET", "/health")[0].status, 200)
        self.assertLess(time.monotonic() - t0, seconds)

    def test_a_stalled_client_delays_nobody(self):
        srv = self.server()   # the default deadlines: 10 s
        self.connect(srv, b"POST /v1/chat")
        self.connect(srv, self.head(1000) + b"{")
        time.sleep(0.2)
        self.quick_health(srv)
        t0 = time.monotonic()
        self.assertEqual(self.post(srv, CHAT, "hi")[0].status, 200)
        self.assertLess(time.monotonic() - t0, 5.0)

    def test_a_burst_of_clients_is_served(self):
        srv = self.server("--queue", "32")
        for _ in range(3):
            answers = self.together(20, lambda: self.post(srv, CHAT, "hi"))
            self.assertEqual([a[0].status if isinstance(a, tuple) else repr(a) for a in answers], [200] * 20)

    def test_no_free_reader_for_a_second_is_a_503(self):
        srv = self.server("--readers", "2", "--reader-wait-ms", "500")   # the default deadlines: 10 s
        stalled = [self.connect(srv, b"POST /v1/chat"), self.connect(srv, self.head(1000) + b"{")]
        time.sleep(0.2)
        ids = []
        for low, high in ((0.4, 5.0), (0.0, 2.0)):   # the first waits for a reader, the next is turned away at once
            t0 = time.monotonic()
            answer = self.answer(self.connect(srv))   # not read: nothing has to be sent
            self.assertTrue(low <= time.monotonic() - t0 < high, (low, time.monotonic() - t0))
            head, _, body = answer.partition(b"\r\n\r\n")
            self.assertTrue(head.startswith(b"HTTP/1.1 503 ") and b"\r\nRetry-After: 1" in head, answer)
            self.assertEqual(json.loads(body)["error"]["type"], "overloaded_error")
            rid = json.loads(body)["request_id"]
            self.assertTrue(re.fullmatch(r"req_\d+", rid), answer)
            ids.append(rid)
            self.assertIn(b"\r\nrequest-id: %s\r\nx-request-id: %s\r\n" % (rid.encode(), rid.encode()), head)
        for sock in stalled:
            sock.close()
        deadline = time.monotonic() + 5
        others = []   # a number taken for a refusal is not handed to the next connection
        while (resp := srv.request("GET", "/health")[0]).status != 200:
            others.append(resp.getheader("request-id"))
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        others.append(self.request_id(resp))
        self.assertEqual(len(set(ids + others)), len(ids + others), (ids, others))
        log = self.log(srv)
        for rid in ids:
            self.assertIn("too many requests are being read (request %s)\n" % rid[4:], log)

    def test_what_arrived_before_the_close_does_not_reset_the_answer(self):
        # the request is all there before the server closes: the connection waits for a reader, then is turned away.
        # Bytes that arrive after the close still reset, so a GET with a large body in flight cannot be pinned.
        srv = self.server("--readers", "1", "--reader-wait-ms", "300")
        for _ in range(5):
            stalled = self.connect(srv, b"POST /v1/chat")   # takes the reader, so the next one is not accepted for 300 ms
            time.sleep(0.05)
            answer = self.answer_or_reset(self.connect(srv, b"GET /health HTTP/1.1\r\n\r\n" + b"x" * 30000))
            self.assertTrue(answer.startswith(b"HTTP/1.1 503 "), answer)
            stalled.close()
            time.sleep(0.4)   # the reader has left

    def answer_or_reset(self, sock) -> bytes:
        answer = b""
        while chunk := sock.recv(4096):   # to EOF: a ConnectionResetError fails the test
            answer += chunk
        return answer

    def test_a_get_is_answered_without_its_body(self):
        srv = self.server("--api-key-file", self.keyed())
        for path, status, extra in (("/health", b"200", ()), ("/v1/health", b"200", ()), ("/health", b"200", ("Transfer-Encoding: chunked",)),
                                    ("/v1/models", b"200", ("x-api-key: sk-test-key",)),
                                    ("/v1/models/redlite-fake-echo", b"200", ("x-api-key: sk-test-key",))):
            data = "\r\n".join([f"GET {path} HTTP/1.1", f"Content-Length: {32 << 20}", *extra]).encode() + b"\r\n\r\n"
            t0 = time.monotonic()
            answer = self.answer(self.connect(srv, data))
            self.assertTrue(answer.startswith(b"HTTP/1.1 " + status), (path, answer))
            self.assertLess(time.monotonic() - t0, 3.0, path)

    def test_sigint_with_many_clients_ends_the_process(self):
        with mock.patch.dict(os.environ, {"REDLITE_FAKE_COUNT_MS": "300"}):
            srv = self.server("--token-delay-ms", "5", "--prefill-ms", "100")
        stop, held = threading.Event(), []

        def client(kind):
            while not stop.is_set():
                try:
                    if kind == 0:
                        self.post(srv, self.COUNT, "count me")
                    elif kind == 1:
                        self.post(srv, CHAT, "x" * 100, stream=True)
                    elif kind == 2:
                        srv.request("GET", "/health")
                        srv.request("GET", "/nowhere")
                    elif kind == 3:   # a stall that stays open
                        sock = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
                        held.append(sock)
                        sock.sendall(self.head(1000) + b"{")
                        time.sleep(1.0)
                    else:             # a reset in the middle of a request
                        sock = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                        sock.sendall(self.head(1000) + b"{" if len(held) % 2 else b"GET /health HTTP/1.1\r\n\r\n")
                        sock.close()
                        time.sleep(0.02)
                except (OSError, http.client.HTTPException):
                    time.sleep(0.02)

        threads = [threading.Thread(target=client, args=(i % 5,)) for i in range(16)]
        for t in threads:
            t.start()
        try:
            time.sleep(3.0)
            srv.proc.send_signal(signal.SIGINT)
            srv.proc.wait(timeout=10)
        finally:
            stop.set()
            for t in threads:
                t.join(timeout=20)
            for sock in held:
                sock.close()
        self.assertIn("shut down cleanly", self.log(srv))   # which checks the exit status too

    def test_without_a_key_a_request_of_a_web_page_is_refused(self):
        srv = self.server()
        for origin in ("https://evil.example", "null", "http://localhost.evil.example", "http://127.0.0.1.evil.example",
                       "http://localhost@evil.example", "http://localhost:80@evil.example", "HTTPS://evil.example:8080",
                       "http://[::1].evil.example", "http://"):
            resp, data = self.post(srv, CHAT, "hi", headers={"Origin": origin, "Content-Type": "text/plain"})
            self.assertEqual((resp.status, json.loads(data)["error"]["message"]),
                             (403, "cross-origin request refused: without an API key only web pages served from localhost are answered"), origin)
        evil = {"Origin": "https://evil.example"}
        resp, data = self.post(srv, MESSAGES, "hi", headers=evil)
        self.assertEqual((resp.status, json.loads(data)["type"], json.loads(data)["error"]["type"]), (403, "error", "permission_error"))
        resp, _ = srv.request("POST", CHAT, raw=b"not JSON", headers=evil)
        self.assertEqual(resp.status, 403)   # before the body is parsed
        self.assertEqual(srv.request("GET", "/health", headers=evil)[0].status, 200)
        log = self.log(srv)
        self.assertIn(f"refused POST {CHAT} 403: cross-origin", log)
        self.assertNotIn("finish=", log)

    def test_other_origins_and_a_key_pass(self):
        srv = self.server()
        for origin in (None, "http://localhost:3000", "http://127.0.0.1:8080", "http://[::1]:8080", "HTTP://LOCALHOST:3000",
                       "https://localhost", "app://obsidian.md", "vscode-webview://abc"):
            self.assertEqual(self.post(srv, CHAT, "hi", headers={"Origin": origin} if origin else None)[0].status, 200, origin)
        srv = self.server("--api-key-file", self.keyed())
        evil = {"Origin": "https://evil.example"}
        self.assertEqual(self.post(srv, CHAT, "hi", headers={**evil, "Authorization": "Bearer sk-test-key"})[0].status, 200)
        self.assertEqual(self.post(srv, CHAT, "hi", headers=evil)[0].status, 401)

    def test_the_body_of_a_refused_request_is_waited_for_less_without_a_key(self):
        with mock.patch.dict(os.environ, {"REDLITE_FAKE_DEADLINES_MS": "1000,1000,500,4000"}):
            srv = self.server("--api-key-file", self.keyed())
        for headers, status, low, high in (((), b"401", 0.3, 3.0), (("x-api-key: sk-wrong",), b"401", 0.3, 3.0),
                                           (("x-api-key: sk-test-key",), b"413", 3.5, 10.0)):
            t0 = time.monotonic()
            answer = self.answer(self.connect(srv, self.head(40 << 20, *headers) + b"{"))
            self.assertTrue(answer.startswith(b"HTTP/1.1 " + status), answer)
            self.assertTrue(low < time.monotonic() - t0 < high, (headers, time.monotonic() - t0))

    def test_a_refused_body_is_read_while_it_keeps_coming(self):
        with mock.patch.dict(os.environ, {"REDLITE_FAKE_DEADLINES_MS": "1000,1000,500,2000"}):
            srv = self.server("--api-key-file", self.keyed())
        sock = self.connect(srv, self.head(33 << 20, "x-api-key: sk-test-key"))
        t0 = time.monotonic()
        for _ in range(33):   # about 3.3 s: past the 2 s that once ended it
            sock.sendall(b"x" * (1 << 20))
            time.sleep(0.1)
        self.assertGreater(time.monotonic() - t0, 2.5)
        answer = b""
        while chunk := sock.recv(4096):
            answer += chunk
        self.assertTrue(answer.startswith(b"HTTP/1.1 413 "), answer)

    def test_sigint_ends_a_stalled_read(self):
        for data in (b"POST", self.head(1000), self.head(1000, "x-api-key: sk-wrong")):
            srv = self.server("--api-key-file", self.keyed())
            self.connect(srv, data)
            time.sleep(0.3)
            srv.proc.send_signal(signal.SIGINT)
            self.assertEqual(srv.proc.wait(timeout=5), 0, data)

    def test_refusal_lines_are_cut_and_limited(self):
        srv = self.server()
        for i in range(25):
            srv.request("GET", f"/{i:02}" + "a" * 200)
        time.sleep(10.2)
        srv.request("GET", "/last")
        lines = [line for line in self.log(srv).splitlines() if "refused" in line]
        self.assertEqual(len(lines), 21, lines)
        self.assertIn("GET /00" + "a" * 77 + " 404: unknown endpoint", lines[0])
        self.assertNotIn("a" * 78, lines[0])
        self.assertIn("GET /last 404: unknown endpoint (request 26) (5 refusal lines dropped)", lines[20])

    # ---- K4

    def request_id(self, resp) -> str:
        rid = resp.getheader("request-id")
        self.assertTrue(re.fullmatch(r"req_\d+", rid or ""))
        self.assertEqual(resp.getheader("x-request-id"), rid)
        return rid

    def test_every_answer_has_a_request_id(self):
        srv = self.server()
        ids = [self.request_id(srv.request("GET", path)[0]) for path in ("/health", "/v1/models")]
        refused = {}
        for path in (CHAT, MESSAGES):
            for stream in (False, True):
                ids.append(self.request_id(self.post(srv, path, "hi", stream=stream)[0]))
            resp, data = self.post(srv, path, 5)   # content is neither a string nor an array
            self.assertEqual(resp.status, 400)
            refused[path] = rid = self.request_id(resp)
            ids.append(rid)
            self.assertEqual(json.loads(data).get("request_id"), rid if path == MESSAGES else None, data)
        self.assertEqual(len(set(ids)), len(ids), ids)
        # an error on an open stream
        resp, data = self.post(srv, MESSAGES, "__fail_late__", stream=True)
        event, error = parse_events(data)[-1]
        self.assertEqual((event, error["request_id"]), ("error", self.request_id(resp)))
        log = self.log(srv)
        for path, rid in refused.items():
            self.assertRegex(log, r"refused POST %s 400: .* \(request %s\)\n" % (path, rid[4:]))

    def raw_id(self, head: str) -> str:
        m = re.search(r"\r\nrequest-id: (req_\d+)\r\nx-request-id: \1\r\n", head)
        self.assertIsNotNone(m, head)
        return m[1]

    def test_each_request_in_flight_has_its_own_id(self):
        for path, ping in PINGS.items():
            # the ping and /health are seen after 0.1 to 0.2 s: the request ahead lasts at least ten times that
            srv = self.server("--prefill-ms", "4000", "--ping-ms", "100")
            ahead = self.open(srv, path, "hi")
            queued = self.open(srv, path, "__fail__", stream=True)
            early = b""
            while ping.encode() not in early:   # its headers go out with the first ping, from the accepting thread
                chunk = queued.recv(4096)
                self.assertTrue(chunk, early)
                early += chunk
            health = self.request_id(srv.request("GET", "/health")[0])   # a reader, while the worker has the first
            self.assertEqual(select.select([ahead], [], [], 0)[0], [], "the request ahead had already finished")
            first = self.answer(ahead).decode()
            head, body = (early + self.answer(queued)).decode().split("\r\n\r\n", 1)
            log = self.log(srv)
            first_id = "req_" + re.search(r"request (\d+): prompt=", log)[1]
            queued_id = "req_" + re.search(r"request (\d+) queued behind", log)[1]
            self.assertEqual((self.raw_id(first), self.raw_id(head + "\r\n")), (first_id, queued_id), log)
            self.assertNotIn(health, (first_id, queued_id))
            self.assertTrue(head.startswith("HTTP/1.1 200 "), head)
            for header in ("Retry-After", "x-should-retry"):   # the 200 went out before the failure
                self.assertNotIn(header, head)
            self.assertIn("fake backend failure", body)
            if path == MESSAGES:
                event, error = parse_events(body.encode())[-1]
                self.assertEqual((event, error["request_id"]), ("error", queued_id))
            else:   # OpenAI's error has no id in it
                [error] = [json.loads(e[6:]) for e in body.split("\n\n") if e.startswith('data: {"error"')]
                self.assertEqual((list(error), sorted(error["error"])), (["error"], ["code", "message", "param", "type"]))

    def test_retry_advice(self):
        for path in (CHAT, MESSAGES):
            srv = self.server("--queue", "1", "--token-delay-ms", "20")
            self.open(srv, path, "x" * 3000)   # 20 s of answer: it runs until the server is stopped
            waiting = self.open(srv, path, "waits")
            resp, data = self.post(srv, path, "third")
            self.assertEqual((resp.status, resp.getheader("Retry-After"), resp.getheader("x-should-retry")), (503, "5", None), data)
            srv.proc.send_signal(signal.SIGINT)   # the one still waiting is told, with no advice against trying again
            text = self.answer(waiting).decode()
            self.assert_shutdown_status(text, path)
            head = text.split("\r\n\r\n", 1)[0]
            self.assertIn("request %s: not answered, the server is shutting down\n" % self.raw_id(head)[4:], self.log(srv))
        srv = self.server()
        for path in (CHAT, MESSAGES):
            for content, status, advice in (("__fail__", 500, "false"), ("__too_long__", 400, None), (5, 400, None)):
                resp, data = self.post(srv, path, content)
                self.assertEqual((resp.status, resp.getheader("x-should-retry"), resp.getheader("Retry-After")), (status, advice, None), data)
        resp, data = srv.request("GET", "/nope")
        self.assertEqual((resp.status, resp.getheader("x-should-retry"), resp.getheader("Retry-After")), (404, None, None), data)

    # ---- dev89 K9

    def test_the_log_line_has_the_times(self):
        srv = self.server("--prefill-ms", "200", "--token-delay-ms", "10")
        first = self.open(srv, CHAT, "x" * 150)   # 52 tokens: running while the second arrives
        self.assertEqual(self.post(srv, MESSAGES, "__drafts__")[0].status, 200)
        self.answer(first)
        gone = self.open(srv, CHAT, "x" * 3000)
        time.sleep(0.5)
        gone.close()
        srv.wait_for("client disconnected after")
        log = self.log(srv)
        tail = r" queued_ms=(\d+) prefill_ms=(\d+) decode_ms=(\d+)( drafts=\d+,\d+ kept=\d+,\d+)?$"
        done = re.findall(r"^\[redlite-server\] request \d+: prompt=\d+ cached=\d+ completion=\d+ finish=stop" + tail, log, re.M)
        self.assertEqual(len(done), 2, log)
        (queued1, prefill, decode, drafts), (queued, _, _, drafts2) = done
        self.assertLess(int(queued1), int(prefill), log)   # nothing was ahead of it
        self.assertGreater(int(decode), int(prefill), log)   # 520 ms against 200
        self.assertGreaterEqual(int(prefill), 200, log)
        self.assertGreaterEqual(int(decode), 200, log)
        self.assertGreaterEqual(int(queued), 200, log)
        self.assertEqual((drafts, drafts2), ("", " drafts=5,2 kept=3,1"))
        self.assertRegex(log, re.compile(r"^\[redlite-server\] request \d+: client disconnected after \d+ tokens" + tail, re.M))
        # what scripts/dev/agent_eval.py reads from this very log: all three lines
        times = [[int(x) for x in m] for m in re.findall(r" queued_ms=(\d+) prefill_ms=(\d+) decode_ms=(\d+)", log)]
        self.assertEqual(len(times), 3, log)
        queued_s, prompt_s, completion_s = (round(sum(t) / 1000, 2) for t in zip(*times))
        self.assertEqual(ae.native_times(log), {"prompt_s": prompt_s, "completion_s": completion_s, "queued_s": queued_s,
                                             "draft_tokens": 7, "draft_accepted": 4})

    def test_expect_100_continue(self):
        srv = self.server("--api-key-file", self.keyed())
        body = json.dumps(self.body("hi")).encode()
        sock = self.connect(srv, self.head(len(body), "Expect: 100-continue", "x-api-key: sk-test-key"))
        sock.settimeout(3)
        self.assertEqual(sock.recv(4096), b"HTTP/1.1 100 Continue\r\n\r\n")
        sock.sendall(body)
        self.assertTrue(sock.recv(4096).startswith(b"HTTP/1.1 200 "))
        # refused: the client will send no body, so there is nothing to wait for (the drains take 5 s and 1 s)
        for key, status, limit in (("sk-test-key", b"413", 2.0), ("sk-wrong", b"401", 0.7)):
            t0 = time.monotonic()
            sock = self.connect(srv, self.head(40 << 20, "Expect: 100-continue", "x-api-key: " + key))
            self.assertTrue(self.answer(sock).startswith(b"HTTP/1.1 " + status))
            self.assertLess(time.monotonic() - t0, limit, key)


if __name__ == "__main__":
    unittest.main()
