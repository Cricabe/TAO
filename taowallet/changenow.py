"""ChangeNOW API client (https://changenow.io).

ChangeNOW is a company-run *instant swap* service - not a DEX: you send coins
to a one-time deposit address it generates, it trades through third-party
liquidity, and it sends the other asset to your payout address.  While the
swap runs the funds are under its control and it can hold them for AML/KYC
review.  There is no order book and no limit order.

Quotes (v1 ``exchange-amount`` / ``min-amount``) work without an API key.
Creating an exchange and reading its status need a (free) partner API key,
read from the ``CHANGENOW_API_KEY`` environment variable - never hard-code it.
The v1 standard flow is used because v2 endpoints may need manual activation
per key; note that v1 carries the key in the URL path.
"""

from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from .http import HttpError, Transport, request_json, urllib_transport

BASE_URL = "https://api.changenow.io"
API_KEY_ENV = "CHANGENOW_API_KEY"

# Statuses after which an exchange will not change any more.  Anything else,
# including values the docs do not list, is treated as still in progress.
FINAL_STATUSES = frozenset({"finished", "failed", "refunded"})
# Every status the API documents, in the order a healthy exchange goes through.
KNOWN_STATUSES = (
    "new",
    "waiting",
    "confirming",
    "exchanging",
    "sending",
    "finished",
    "failed",
    "refunded",
    "verifying",
)

STATUS_ES = {
    "new": "creado",
    "waiting": "esperando tu depósito",
    "confirming": "depósito visto, confirmando en la red",
    "exchanging": "intercambiando",
    "sending": "enviando a tu dirección de pago",
    "finished": "terminado",
    "failed": "falló: escribe a support@changenow.io con el id para pedir el reembolso",
    "refunded": "reembolsado a la dirección de reembolso",
    "verifying": "RETENIDO para verificación AML/KYC: ChangeNOW pedirá documentos; no tiene plazo fijo",
}


class ChangeNowError(Exception):
    """ChangeNOW rejected the request."""

    def __init__(self, message: str, *, code: "str | None" = None, status: int = 0):
        self.code = code
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class Estimate:
    src: str
    dst: str
    amount_in: Decimal
    amount_out: Decimal
    speed_minutes: "str | None" = None
    warning: "str | None" = None

    @property
    def rate(self) -> Decimal:
        """Units of ``dst`` received per unit of ``src``, fees included."""
        return self.amount_out / self.amount_in


@dataclass(frozen=True)
class Exchange:
    id: str
    src: str
    dst: str
    amount_in: Decimal
    expected_out: "Decimal | None"
    payin_address: str
    payout_address: str
    payin_extra_id: "str | None" = None
    refund_address: "str | None" = None


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _fmt(amount: "Decimal | float | str | int") -> str:
    """Plain decimal notation (the API rejects exponents such as 1E-7)."""
    text = format(_dec(amount), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _pair(src: str, dst: str) -> str:
    src, dst = src.strip().lower(), dst.strip().lower()
    for ticker in (src, dst):
        if not ticker.isalnum():
            raise ValueError(f"ticker inválido: {ticker!r}")
    if src == dst:
        raise ValueError("origen y destino son la misma moneda")
    return f"{src}_{dst}"


class ChangeNow:
    """Thin client for the v1 API (legacy tickers such as ``usdtbsc``)."""

    def __init__(
        self,
        api_key: "str | None" = None,
        *,
        base_url: str = BASE_URL,
        transport: "Transport | None" = None,
        sleep: "Callable[[float], None] | None" = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get(API_KEY_ENV) or None
        self.base_url = base_url.rstrip("/")
        self._transport = transport or urllib_transport()
        self._kwargs = {"sleep": sleep} if sleep else {}

    # -- plumbing ----------------------------------------------------------

    def _call(self, method: str, path: str, *, query: "dict | None" = None, payload: Any = None, retries: int = 0) -> Any:
        url = f"{self.base_url}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        try:
            return request_json(self._transport, method, url, payload=payload, retries=retries, **self._kwargs)
        except HttpError as exc:
            raise self._translate(exc) from None

    def _translate(self, exc: HttpError) -> ChangeNowError:
        import json

        code = None
        message = exc.body[:300]
        try:
            data = json.loads(exc.body)
            if isinstance(data, dict):
                code = data.get("error")
                message = data.get("message") or code or message
        except ValueError:
            pass
        text = f"ChangeNOW ({exc.status}): {message}"
        if self.api_key:
            text = text.replace(self.api_key, "***")
        return ChangeNowError(text, code=code, status=exc.status)

    def _require_key(self) -> str:
        if not self.api_key:
            raise ChangeNowError(
                f"Falta la API key de ChangeNOW. Pide una gratis en https://changenow.io/affiliate "
                f"y expórtala: export {API_KEY_ENV}=...",
                code="missing_api_key",
            )
        return self.api_key

    def _key_query(self) -> "dict | None":
        return {"api_key": self.api_key} if self.api_key else None

    # -- public data (no key needed) ---------------------------------------

    def currencies(self, active: bool = True) -> "list[dict]":
        data = self._call("GET", "/v1/currencies", query={"active": "true" if active else "false"}, retries=2)
        if not isinstance(data, list):
            raise ChangeNowError("respuesta inesperada al listar monedas")
        return data

    def min_amount(self, src: str, dst: str) -> Decimal:
        data = self._call("GET", f"/v1/min-amount/{_pair(src, dst)}", query=self._key_query(), retries=2)
        return _dec(data["minAmount"])

    def estimate(self, amount: "Decimal | float | str", src: str, dst: str) -> Estimate:
        """Floating-rate quote: how much ``dst`` you would get for ``amount`` of ``src``."""
        amount = _dec(amount)
        if amount <= 0:
            raise ValueError("el monto debe ser positivo")
        data = self._call(
            "GET",
            f"/v1/exchange-amount/{_fmt(amount)}/{_pair(src, dst)}",
            query=self._key_query(),
            retries=2,
        )
        if not isinstance(data, dict) or data.get("estimatedAmount") is None:
            raise ChangeNowError(f"ChangeNOW no devolvió un estimado para {src}->{dst}")
        return Estimate(
            src=src.lower(),
            dst=dst.lower(),
            amount_in=amount,
            amount_out=_dec(data["estimatedAmount"]),
            speed_minutes=data.get("transactionSpeedForecast"),
            warning=data.get("warningMessage"),
        )

    # -- exchanges (key needed) --------------------------------------------

    def create_exchange(
        self,
        src: str,
        dst: str,
        amount: "Decimal | float | str",
        payout_address: str,
        *,
        refund_address: "str | None" = None,
        payout_extra_id: "str | None" = None,
        refund_extra_id: "str | None" = None,
    ) -> Exchange:
        """Create a floating-rate exchange and return where to send the deposit.

        Not retried on purpose: a retry after a lost answer could create a
        second exchange.
        """
        key = self._require_key()
        _pair(src, dst)
        amount = _dec(amount)
        if amount <= 0:
            raise ValueError("el monto debe ser positivo")
        if not payout_address or not payout_address.strip():
            raise ValueError("falta la dirección de pago (donde recibes)")
        body = {
            "from": src.lower(),
            "to": dst.lower(),
            "amount": _fmt(amount),
            "address": payout_address.strip(),
            "extraId": payout_extra_id or "",
            "refundAddress": (refund_address or "").strip(),
            "refundExtraId": refund_extra_id or "",
            "flow": "standard",
        }
        data = self._call("POST", f"/v1/transactions/{urllib.parse.quote(key, safe='')}", payload=body)
        if not isinstance(data, dict) or not data.get("id") or not data.get("payinAddress"):
            raise ChangeNowError("ChangeNOW no devolvió id / dirección de depósito")
        returned_payout = str(data.get("payoutAddress") or "")
        if returned_payout and returned_payout != payout_address.strip():
            raise ChangeNowError(
                "La dirección de pago que devolvió ChangeNOW no coincide con la tuya; "
                f"NO deposites. id={data.get('id')}",
                code="payout_mismatch",
            )
        expected = data.get("amount")
        return Exchange(
            id=str(data["id"]),
            src=src.lower(),
            dst=dst.lower(),
            amount_in=amount,
            expected_out=_dec(expected) if expected is not None else None,
            payin_address=str(data["payinAddress"]),
            payout_address=returned_payout or payout_address.strip(),
            payin_extra_id=(str(data["payinExtraId"]) if data.get("payinExtraId") else None),
            refund_address=(str(data["refundAddress"]) if data.get("refundAddress") else None),
        )

    def status(self, exchange_id: str) -> dict:
        key = self._require_key()
        if not exchange_id or not exchange_id.isalnum():
            raise ValueError("id de intercambio inválido")
        data = self._call(
            "GET",
            f"/v1/transactions/{exchange_id}/{urllib.parse.quote(key, safe='')}",
            retries=2,
        )
        if not isinstance(data, dict) or "status" not in data:
            raise ChangeNowError("respuesta de estado inesperada")
        return data


def describe_status(status: str) -> str:
    return STATUS_ES.get(status, status)
