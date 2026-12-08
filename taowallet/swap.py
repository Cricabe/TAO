"""Swap bookkeeping: follow an exchange and keep a local record of each one.

The record matters: once a deposit is sent, the exchange id is the only handle
for support or a refund, so it is written to disk *before* any coin moves.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

from .changenow import FINAL_STATUSES, ChangeNow, ChangeNowError

HOME_ENV = "TAOWALLET_HOME"
MAX_CONSECUTIVE_ERRORS = 5


def data_dir(env: "dict[str, str] | None" = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get(HOME_ENV) or (Path.home() / ".taowallet"))


def journal_path(env: "dict[str, str] | None" = None) -> Path:
    return data_dir(env) / "swaps.jsonl"


def record(entry: dict, env: "dict[str, str] | None" = None, *, now: Callable[[], float] = time.time) -> Path:
    """Append one JSON line describing a swap event.  Never stores secrets."""
    path = journal_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    line = json.dumps({"ts": int(now()), **entry}, ensure_ascii=False, sort_keys=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path


def read_journal(env: "dict[str, str] | None" = None) -> "list[dict]":
    path = journal_path(env)
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue  # a torn last line must not hide the rest
    return entries


def follow(
    client: ChangeNow,
    exchange_id: str,
    *,
    interval: float = 30.0,
    timeout: float = 3600.0,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    on_change: "Callable[[dict], None] | None" = None,
) -> dict:
    """Poll an exchange until it reaches a final status or ``timeout`` passes.

    Returns the last status document; check ``["status"]`` against
    ``FINAL_STATUSES`` to know whether it finished.
    """
    if interval <= 0:
        raise ValueError("interval must be positive")
    deadline = monotonic() + timeout
    last_status = None
    last_doc: "dict | None" = None
    errors = 0
    while True:
        try:
            doc = client.status(exchange_id)
            errors = 0
        except ChangeNowError:
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                raise
            doc = None
        if doc is not None:
            last_doc = doc
            status = str(doc.get("status"))
            if status != last_status:
                last_status = status
                if on_change:
                    on_change(doc)
            if status in FINAL_STATUSES:
                return doc
        if monotonic() + interval > deadline:
            return last_doc if last_doc is not None else {"id": exchange_id, "status": "unknown"}
        sleep(interval)
