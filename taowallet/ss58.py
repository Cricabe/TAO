"""SS58 address encoding/decoding with the standard library only.

Bittensor (finney) uses the generic Substrate prefix 42, so TAO addresses
start with "5".  Validating the checksum before sending catches typos and
addresses from other chains.
"""

from __future__ import annotations

import hashlib

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_INDEX = {char: i for i, char in enumerate(ALPHABET)}
TAO_PREFIX = 42
_CONTEXT = b"SS58PRE"


class Ss58Error(ValueError):
    """The text is not a valid SS58 address for the expected network."""


def _b58decode(text: str) -> bytes:
    value = 0
    for char in text:
        try:
            value = value * 58 + _INDEX[char]
        except KeyError:
            raise Ss58Error(f"carácter inválido en la dirección: {char!r}") from None
    body = value.to_bytes((value.bit_length() + 7) // 8, "big") if value else b""
    zeros = len(text) - len(text.lstrip("1"))
    return b"\x00" * zeros + body


def _b58encode(data: bytes) -> str:
    value = int.from_bytes(data, "big")
    chars = []
    while value:
        value, rem = divmod(value, 58)
        chars.append(ALPHABET[rem])
    zeros = len(data) - len(data.lstrip(b"\x00"))
    return "1" * zeros + "".join(reversed(chars))


def _prefix_bytes(prefix: int) -> bytes:
    if 0 <= prefix < 64:
        return bytes([prefix])
    if 64 <= prefix < 16384:
        first = ((prefix & 0b0000_0000_1111_1100) >> 2) | 0b0100_0000
        second = (prefix >> 8) | ((prefix & 0b0000_0000_0000_0011) << 6)
        return bytes([first, second])
    raise Ss58Error(f"prefijo de red fuera de rango: {prefix}")


def _checksum(payload: bytes) -> bytes:
    return hashlib.blake2b(_CONTEXT + payload, digest_size=64).digest()[:2]


def encode(public_key: bytes, prefix: int = TAO_PREFIX) -> str:
    if len(public_key) != 32:
        raise Ss58Error("la clave pública debe tener 32 bytes")
    payload = _prefix_bytes(prefix) + bytes(public_key)
    return _b58encode(payload + _checksum(payload))


def decode(address: str, prefix: "int | None" = TAO_PREFIX) -> bytes:
    """Return the 32-byte public key, checking checksum and network prefix."""
    if not isinstance(address, str) or not address:
        raise Ss58Error("dirección vacía")
    if address != address.strip():
        raise Ss58Error("la dirección tiene espacios")
    raw = _b58decode(address)
    if len(raw) == 35:
        prefix_len = 1
        found = raw[0]
        if found >= 64:
            raise Ss58Error("prefijo de red mal codificado")
    elif len(raw) == 36:
        prefix_len = 2
        first, second = raw[0], raw[1]
        if not 64 <= first < 128:
            raise Ss58Error("prefijo de red mal codificado")
        found = ((first & 0b0011_1111) << 2) | (second >> 6) | ((second & 0b0011_1111) << 8)
        if found < 64:
            raise Ss58Error("prefijo de red mal codificado")
    else:
        raise Ss58Error("largo de dirección inválido (se espera una cuenta de 32 bytes)")
    payload, check = raw[:-2], raw[-2:]
    if _checksum(payload) != check:
        raise Ss58Error("la dirección no pasa la verificación (¿un carácter mal copiado?)")
    if prefix is not None and found != prefix:
        raise Ss58Error(f"la dirección es de otra red (prefijo {found}, se esperaba {prefix})")
    return payload[prefix_len:]


def is_valid(address: str, prefix: "int | None" = TAO_PREFIX) -> bool:
    try:
        decode(address, prefix)
    except Ss58Error:
        return False
    return True
