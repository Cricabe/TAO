"""Tiny JSON-over-HTTPS helper on top of the standard library.

Kept dependency-free on purpose: the quoting and cost-analysis commands must
work on a machine that has nothing but Python installed.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

USER_AGENT = "taowallet/0.1"

# (method, url, headers, body) -> (status, text)
Transport = Callable[[str, str, Mapping[str, str], "bytes | None"], "tuple[int, str]"]


class HttpError(Exception):
    """The server answered with an error status, or could not be reached."""

    def __init__(self, status: int, body: str, url: str):
        self.status = status
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status} for {redact_url(url)}: {body[:300]}")


def redact_url(url: str) -> str:
    """Hide credentials that some APIs put in the URL (path or query)."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    safe = [(k, "***" if "key" in k.lower() or "token" in k.lower() else v) for k, v in query]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(safe)))


def urllib_transport(timeout: float = 30.0) -> Transport:
    def send(method: str, url: str, headers: Mapping[str, str], body: "bytes | None") -> "tuple[int, str]":
        request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise HttpError(0, f"sin conexión: {exc}", url) from exc

    return send


def request_json(
    transport: Transport,
    method: str,
    url: str,
    *,
    headers: "Mapping[str, str] | None" = None,
    payload: Any = None,
    retries: int = 0,
    backoff: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Any:
    """Send a request and decode the JSON answer.

    Only idempotent calls should pass ``retries``: connection failures, 429 and
    5xx are retried with exponential backoff.  Anything >= 400 raises
    ``HttpError``.
    """
    all_headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if headers:
        all_headers.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        all_headers["Content-Type"] = "application/json"

    attempt = 0
    while True:
        try:
            status, text = transport(method, url, all_headers, body)
        except HttpError:
            if attempt >= retries:
                raise
            status, text = 0, ""
        if status and status < 400:
            try:
                return json.loads(text)
            except json.JSONDecodeError as exc:
                raise HttpError(status, f"respuesta no es JSON: {text[:200]}", url) from exc
        retryable = status == 0 or status == 429 or status >= 500
        if not retryable or attempt >= retries:
            raise HttpError(status, text, url)
        sleep(backoff * (2**attempt))
        attempt += 1
