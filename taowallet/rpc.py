"""Read-only Bittensor queries over plain HTTPS JSON-RPC (standard library only).

Enough to read a balance without installing anything.  Signing and sending
live in ``chain.py`` and need the optional wallet libraries.
"""

from __future__ import annotations

import hashlib
import struct
import time
from typing import Any, Callable

from . import ss58
from .errors import ChainError
from .http import HttpError, Transport, request_json, urllib_transport

FINNEY = "wss://entrypoint-finney.opentensor.ai:443"
TESTNET = "wss://test.finney.opentensor.ai:443"
NETWORKS = {"finney": FINNEY, "main": FINNEY, "principal": FINNEY, "test": TESTNET, "prueba": TESTNET}

# twox128("System") + twox128("Account"): the storage prefix of System.Account.
SYSTEM_ACCOUNT_PREFIX = bytes.fromhex("26aa394eea5630e07c48ae0c9558cef7" "b99d880ec681799c0cf30e8886371da9")
# AccountInfo { nonce u32, consumers u32, providers u32, sufficients u32,
#               data { free u64, reserved u64, frozen u64, flags u128 } }
_ACCOUNT_HEAD = struct.Struct("<IIIIQQQ")


def resolve_endpoint(endpoint: "str | None") -> str:
    """Accept a network nickname or a ws(s)/http(s) URL; default to mainnet."""
    if not endpoint:
        return FINNEY
    text = endpoint.strip()
    if text.lower() in NETWORKS:
        return NETWORKS[text.lower()]
    if text.split("://", 1)[0] not in ("ws", "wss", "http", "https") or "://" not in text:
        raise ChainError(f"Red desconocida: {endpoint!r}. Usa 'finney', 'test' o una URL wss://")
    return text


def http_url(endpoint: "str | None") -> str:
    """The HTTP(S) form of an endpoint, for one-shot JSON-RPC calls."""
    url = resolve_endpoint(endpoint)
    if url.startswith("wss://"):
        return "https://" + url[len("wss://") :]
    if url.startswith("ws://"):
        return "http://" + url[len("ws://") :]
    return url


def call(
    method: str,
    params: "list[Any]",
    endpoint: "str | None" = None,
    *,
    transport: "Transport | None" = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Any:
    """One read-only JSON-RPC call.  Retried, so never use it to submit."""
    url = http_url(endpoint)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        answer = request_json(transport or urllib_transport(), "POST", url, payload=payload, retries=2, sleep=sleep)
    except HttpError as exc:
        raise ChainError(f"No pude consultar la red Bittensor ({url}): {exc.body[:200] or exc.status}") from None
    if not isinstance(answer, dict):
        raise ChainError("Respuesta inesperada del nodo.")
    if answer.get("error"):
        raise ChainError(f"El nodo respondió con error: {answer['error']}")
    return answer.get("result")


def account_storage_key(address: str) -> str:
    public_key = ss58.decode(address)
    hashed = hashlib.blake2b(public_key, digest_size=16).digest() + public_key
    return "0x" + (SYSTEM_ACCOUNT_PREFIX + hashed).hex()


def decode_account(data: "str | None") -> dict:
    """Decode a SCALE-encoded AccountInfo; a missing account has no balance."""
    if data is None:
        return {"nonce": 0, "free": 0, "reserved": 0, "frozen": 0}
    try:
        raw = bytes.fromhex(data[2:] if data.startswith("0x") else data)
        nonce, _consumers, _providers, _sufficients, free, reserved, frozen = _ACCOUNT_HEAD.unpack_from(raw, 0)
    except (ValueError, struct.error, AttributeError):
        raise ChainError("No pude interpretar la cuenta que devolvió el nodo.") from None
    return {"nonce": nonce, "free": free, "reserved": reserved, "frozen": frozen}


def account(address: str, endpoint: "str | None" = None, *, transport: "Transport | None" = None) -> dict:
    return decode_account(call("state_getStorage", [account_storage_key(address)], endpoint, transport=transport))


def balance_rao(address: str, endpoint: "str | None" = None, *, transport: "Transport | None" = None) -> int:
    """Free balance in rao (1 TAO = 1e9 rao)."""
    return account(address, endpoint, transport=transport)["free"]
