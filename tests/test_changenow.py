import json
from decimal import Decimal

import pytest

from taowallet.changenow import ChangeNow, ChangeNowError, _fmt, describe_status
from taowallet.http import HttpError, redact_url, request_json

KEY = "k3ysecret123"


def client(transport, no_sleep, key=KEY):
    return ChangeNow(api_key=key, transport=transport, sleep=no_sleep)


def test_estimate_parses_decimals_and_sends_plain_amount(transport, no_sleep):
    transport.on(
        "/v1/exchange-amount/0.0000001/tao_usdtbsc",
        body={"estimatedAmount": 1529.713496, "transactionSpeedForecast": "1-15", "warningMessage": None},
    )
    est = client(transport, no_sleep).estimate(Decimal("1E-7"), "TAO", "UsdtBsc")
    assert est.amount_out == Decimal("1529.713496")
    assert est.src == "tao" and est.dst == "usdtbsc" and est.speed_minutes == "1-15"
    assert "1E-7" not in transport.requests[0]["url"]
    assert "api_key=" + KEY in transport.requests[0]["url"]


def test_estimate_works_without_key(transport, no_sleep):
    transport.on("/v1/exchange-amount/10/tao_btc", body={"estimatedAmount": 0.0321})
    est = client(transport, no_sleep, key="").estimate("10", "tao", "btc")
    assert est.rate == Decimal("0.00321")
    assert "api_key" not in transport.requests[0]["url"]


def test_estimate_rejects_bad_input(transport, no_sleep):
    c = client(transport, no_sleep)
    with pytest.raises(ValueError):
        c.estimate("0", "tao", "btc")
    with pytest.raises(ValueError):
        c.estimate("1", "tao", "tao")
    with pytest.raises(ValueError):
        c.estimate("1", "tao", "../admin")
    assert transport.requests == []


def test_estimate_without_amount_in_answer_is_an_error(transport, no_sleep):
    transport.on("/v1/exchange-amount/", body={"estimatedAmount": None, "warningMessage": "x"})
    with pytest.raises(ChangeNowError):
        client(transport, no_sleep).estimate("1", "tao", "btc")


def test_api_error_is_translated_and_key_is_not_leaked(transport, no_sleep):
    transport.on(
        "/v1/exchange-amount/",
        status=400,
        body={"error": "deposit_too_small", "message": f"Out of min amount (key {KEY})"},
    )
    with pytest.raises(ChangeNowError) as info:
        client(transport, no_sleep).estimate("0.00001", "tao", "btc")
    assert info.value.code == "deposit_too_small" and info.value.status == 400
    assert KEY not in str(info.value)


def test_min_amount(transport, no_sleep):
    transport.on("/v1/min-amount/tao_usdtbsc", body={"minAmount": 0.0015219})
    assert client(transport, no_sleep).min_amount("tao", "usdtbsc") == Decimal("0.0015219")


def test_read_calls_retry_on_server_errors(transport, no_sleep):
    transport.on("/v1/min-amount/", status=502, body="bad gateway", times=2)
    transport.on("/v1/min-amount/", body={"minAmount": 1})
    assert client(transport, no_sleep).min_amount("tao", "btc") == Decimal("1")
    assert len(transport.requests) == 3 and no_sleep.calls == [1.0, 2.0]


def test_create_exchange_sends_expected_body_and_never_retries(transport, no_sleep):
    transport.on(
        "/v1/transactions/" + KEY,
        method="POST",
        body={
            "id": "abc123",
            "payinAddress": "5PayIn",
            "payoutAddress": "0xPayout",
            "fromCurrency": "tao",
            "toCurrency": "usdtbsc",
            "refundAddress": "5Refund",
            "amount": 306.35,
        },
    )
    ex = client(transport, no_sleep).create_exchange(
        "tao", "usdtbsc", Decimal("2"), " 0xPayout ", refund_address="5Refund"
    )
    assert ex.id == "abc123" and ex.payin_address == "5PayIn" and ex.expected_out == Decimal("306.35")
    assert ex.payin_extra_id is None and ex.refund_address == "5Refund"
    sent = json.loads(transport.requests[0]["body"])
    assert sent == {
        "from": "tao",
        "to": "usdtbsc",
        "amount": "2",
        "address": "0xPayout",
        "extraId": "",
        "refundAddress": "5Refund",
        "refundExtraId": "",
        "flow": "standard",
    }


def test_create_exchange_failure_is_not_retried(transport, no_sleep):
    transport.on("/v1/transactions/", method="POST", status=503, body="down")
    with pytest.raises(ChangeNowError):
        client(transport, no_sleep).create_exchange("tao", "btc", "1", "bc1qxyz")
    assert len(transport.requests) == 1


def test_create_exchange_refuses_a_swapped_payout_address(transport, no_sleep):
    transport.on(
        "/v1/transactions/",
        method="POST",
        body={"id": "abc", "payinAddress": "5PayIn", "payoutAddress": "0xAttacker"},
    )
    with pytest.raises(ChangeNowError) as info:
        client(transport, no_sleep).create_exchange("tao", "usdtbsc", "2", "0xMine")
    assert info.value.code == "payout_mismatch"


def test_create_exchange_requires_key_and_address(transport, no_sleep):
    with pytest.raises(ChangeNowError) as info:
        client(transport, no_sleep, key="").create_exchange("tao", "btc", "1", "bc1q")
    assert info.value.code == "missing_api_key"
    with pytest.raises(ValueError):
        client(transport, no_sleep).create_exchange("tao", "btc", "1", "  ")
    with pytest.raises(ValueError):
        client(transport, no_sleep).create_exchange("tao", "btc", "-1", "bc1q")
    assert transport.requests == []


def test_create_exchange_incomplete_answer(transport, no_sleep):
    transport.on("/v1/transactions/", method="POST", body={"id": "abc"})
    with pytest.raises(ChangeNowError):
        client(transport, no_sleep).create_exchange("tao", "btc", "1", "bc1q")


def test_status(transport, no_sleep):
    transport.on(f"/v1/transactions/abc123/{KEY}", body={"id": "abc123", "status": "waiting"})
    assert client(transport, no_sleep).status("abc123")["status"] == "waiting"
    with pytest.raises(ValueError):
        client(transport, no_sleep).status("../x")


def test_key_comes_from_environment(monkeypatch, transport):
    monkeypatch.setenv("CHANGENOW_API_KEY", "fromenv")
    assert ChangeNow(transport=transport).api_key == "fromenv"
    monkeypatch.delenv("CHANGENOW_API_KEY")
    assert ChangeNow(transport=transport).api_key is None


def test_fmt_and_status_text():
    assert _fmt(Decimal("1E-7")) == "0.0000001"
    assert _fmt("2.500") == "2.5"
    assert _fmt(10) == "10"
    assert _fmt(Decimal("1E+3")) == "1000"
    assert "KYC" in describe_status("verifying")
    assert describe_status("something_new") == "something_new"


def test_redact_url_and_http_error_text():
    url = "https://api.changenow.io/v1/min-amount/tao_btc?api_key=secret&x=1"
    assert "secret" not in redact_url(url) and "x=1" in redact_url(url)
    assert "secret" not in str(HttpError(500, "boom", url))


def test_request_json_rejects_non_json(transport, no_sleep):
    transport.on("/x", body="<html>")
    with pytest.raises(HttpError):
        request_json(transport, "GET", "https://example.test/x", sleep=no_sleep)
