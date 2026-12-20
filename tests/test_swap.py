import json
import os

import pytest

from taowallet import swap
from taowallet.changenow import ChangeNow, ChangeNowError


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, seconds):
        self.t += seconds

    def monotonic(self):
        return self.t


class ScriptedClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def status(self, exchange_id):
        self.calls += 1
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return {"id": exchange_id, "status": item}


def test_follow_reports_each_change_once_and_stops_when_final():
    clock = Clock()
    client = ScriptedClient(["waiting", "waiting", "confirming", "exchanging", "sending", "finished"])
    seen = []
    doc = swap.follow(client, "abc", interval=30, timeout=3600, sleep=clock.sleep, monotonic=clock.monotonic,
                      on_change=lambda d: seen.append(d["status"]))
    assert doc["status"] == "finished"
    assert seen == ["waiting", "confirming", "exchanging", "sending", "finished"]
    assert client.calls == 6 and clock.t == 150


def test_follow_times_out_with_last_known_status():
    clock = Clock()
    client = ScriptedClient(["waiting"])
    doc = swap.follow(client, "abc", interval=30, timeout=100, sleep=clock.sleep, monotonic=clock.monotonic)
    assert doc["status"] == "waiting" and clock.t <= 100


def test_follow_tolerates_transient_errors_but_not_persistent_ones():
    clock = Clock()
    boom = ChangeNowError("down")
    client = ScriptedClient([boom, boom, "waiting", boom, "finished"])
    doc = swap.follow(client, "abc", interval=1, timeout=100, sleep=clock.sleep, monotonic=clock.monotonic)
    assert doc["status"] == "finished"

    client = ScriptedClient([boom])
    with pytest.raises(ChangeNowError):
        swap.follow(client, "abc", interval=1, timeout=100, sleep=clock.sleep, monotonic=clock.monotonic)
    assert client.calls == swap.MAX_CONSECUTIVE_ERRORS


def test_follow_unknown_when_nothing_ever_answered():
    clock = Clock()
    client = ScriptedClient([ChangeNowError("down")])
    doc = swap.follow(client, "abc", interval=10, timeout=15, sleep=clock.sleep, monotonic=clock.monotonic)
    assert doc == {"id": "abc", "status": "unknown"}


@pytest.mark.parametrize("status", ["verifying"])
def test_verifying_is_not_final(status):
    clock = Clock()
    client = ScriptedClient([status])
    doc = swap.follow(client, "abc", interval=30, timeout=60, sleep=clock.sleep, monotonic=clock.monotonic)
    assert doc["status"] == "verifying"


def test_journal_round_trip_and_permissions(tmp_path):
    env = {"TAOWALLET_HOME": str(tmp_path / "home")}
    path = swap.record({"id": "abc", "event": "created"}, env, now=lambda: 1700000000.9)
    swap.record({"id": "abc", "event": "deposit_sent", "tx": "0x01"}, env, now=lambda: 1700000100)
    assert path == tmp_path / "home" / "swaps.jsonl"
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    entries = swap.read_journal(env)
    assert [e["event"] for e in entries] == ["created", "deposit_sent"]
    assert entries[0]["ts"] == 1700000000


def test_journal_survives_a_torn_line(tmp_path):
    env = {"TAOWALLET_HOME": str(tmp_path)}
    swap.record({"id": "a"}, env, now=lambda: 1)
    with open(swap.journal_path(env), "a", encoding="utf-8") as handle:
        handle.write('{"id": "b", "ev')
    assert [e["id"] for e in swap.read_journal(env)] == ["a"]
    assert swap.read_journal({"TAOWALLET_HOME": str(tmp_path / "nope")}) == []


def test_follow_validates_interval():
    with pytest.raises(ValueError):
        swap.follow(ScriptedClient(["waiting"]), "abc", interval=0)
