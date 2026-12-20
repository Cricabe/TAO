import pytest

from taowallet.market import MINUTE_MS, fetch_minute_closes


def rows(start_ms, count, price=150.0):
    return [[start_ms + i * MINUTE_MS, "0", "0", "0", str(price + i), "0"] for i in range(count)]


def test_paginates_and_orders(transport, no_sleep):
    end = 2_000 * MINUTE_MS
    start = end - 1_500 * MINUTE_MS
    transport.on(f"startTime={start}", body=rows(start, 1000))
    transport.on(f"startTime={start + 1000 * MINUTE_MS}", body=rows(start + 1000 * MINUTE_MS, 500, 9000.0))
    candles = fetch_minute_closes("taousdt", 1500, end_ms=end, transport=transport, sleep=no_sleep)
    assert len(candles) == 1500
    assert [c.open_time_ms for c in candles] == sorted(c.open_time_ms for c in candles)
    assert candles[0].close == 150.0 and candles[-1].close == 9499.0
    assert "symbol=TAOUSDT" in transport.requests[0]["url"]
    assert len(transport.requests) == 2


def test_empty_answer_stops(transport, no_sleep):
    transport.on("klines", body=[])
    assert fetch_minute_closes("TAOUSDT", 10, end_ms=10**12, transport=transport, sleep=no_sleep) == []


def test_unexpected_shape(transport, no_sleep):
    transport.on("klines", body={"code": -1121, "msg": "Invalid symbol."})
    with pytest.raises(ValueError):
        fetch_minute_closes("NOPE", 10, end_ms=10**12, transport=transport, sleep=no_sleep)


def test_minutes_must_be_positive():
    with pytest.raises(ValueError):
        fetch_minute_closes("TAOUSDT", 0, end_ms=1)
