"""Exercise the real urllib transport against a local HTTP server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from taowallet.http import HttpError, request_json, urllib_transport


class Handler(BaseHTTPRequestHandler):
    hits = []

    def _answer(self, status, body, content_type="application/json"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        Handler.hits.append(("GET", self.path, dict(self.headers)))
        if self.path.startswith("/ok"):
            self._answer(200, json.dumps({"hello": "mundo"}))
        elif self.path.startswith("/bad"):
            self._answer(400, json.dumps({"error": "deposit_too_small", "message": "Out of min amount"}))
        elif self.path.startswith("/flaky"):
            n = sum(1 for hit in Handler.hits if hit[1].startswith("/flaky"))
            self._answer(200, "{}") if n >= 3 else self._answer(503, "busy", "text/plain")
        else:
            self._answer(401, "Unauthorized", "text/plain")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode()
        Handler.hits.append(("POST", self.path, body, self.headers.get("Content-Type")))
        self._answer(200, json.dumps({"echo": json.loads(body)}))

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    Handler.hits = []
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_get_json(server):
    assert request_json(urllib_transport(5), "GET", server + "/ok") == {"hello": "mundo"}
    headers = Handler.hits[0][2]
    assert headers["User-Agent"].startswith("taowallet/") and headers["Accept"] == "application/json"


def test_post_json_body(server):
    answer = request_json(urllib_transport(5), "POST", server + "/x", payload={"amount": "2", "ñ": "sí"})
    assert answer == {"echo": {"amount": "2", "ñ": "sí"}}
    assert Handler.hits[0][3] == "application/json"


def test_error_status_keeps_the_body(server):
    with pytest.raises(HttpError) as info:
        request_json(urllib_transport(5), "GET", server + "/bad")
    assert info.value.status == 400 and "deposit_too_small" in info.value.body


def test_plain_text_error(server):
    with pytest.raises(HttpError) as info:
        request_json(urllib_transport(5), "GET", server + "/whatever")
    assert info.value.status == 401 and info.value.body == "Unauthorized"


def test_retries_then_succeeds(server, no_sleep):
    assert request_json(urllib_transport(5), "GET", server + "/flaky", retries=3, sleep=no_sleep) == {}
    assert no_sleep.calls == [1.0, 2.0]


def test_client_errors_are_not_retried(server, no_sleep):
    with pytest.raises(HttpError):
        request_json(urllib_transport(5), "GET", server + "/bad", retries=3, sleep=no_sleep)
    assert len(Handler.hits) == 1 and no_sleep.calls == []


def test_connection_refused_is_reported_and_retried(monkeypatch, no_sleep):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with pytest.raises(HttpError) as info:
        request_json(urllib_transport(2), "GET", "http://127.0.0.1:9/none", retries=2, sleep=no_sleep)
    assert info.value.status == 0 and "sin conexión" in info.value.body
    assert no_sleep.calls == [1.0, 2.0]
