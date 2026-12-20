import json

import pytest


class FakeTransport:
    """Scripted HTTP transport: records requests, replays queued answers."""

    def __init__(self):
        self.requests = []
        self.routes = []  # (predicate, responder)

    def on(self, fragment, status=200, body=None, *, method=None, times=None):
        text = body if isinstance(body, str) else json.dumps(body)
        self.routes.append({"fragment": fragment, "method": method, "status": status, "text": text, "times": times})
        return self

    def __call__(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        for route in self.routes:
            if route["fragment"] in url and (route["method"] in (None, method)):
                if route["times"] is not None:
                    if route["times"] == 0:
                        continue
                    route["times"] -= 1
                return route["status"], route["text"]
        raise AssertionError(f"unexpected request: {method} {url}")


@pytest.fixture
def transport():
    return FakeTransport()


@pytest.fixture
def no_sleep():
    calls = []

    def sleep(seconds):
        calls.append(seconds)

    sleep.calls = calls
    return sleep
