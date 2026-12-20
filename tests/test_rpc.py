import json
import struct

import pytest

from taowallet import rpc, ss58
from taowallet.errors import ChainError

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
# Well-known System.Account storage key of the Substrate dev account Alice.
ALICE_KEY = (
    "0x26aa394eea5630e07c48ae0c9558cef7b99d880ec681799c0cf30e8886371da9"
    "de1e86a9a8c739864cf3cc5ec2bea59fd43593c715fdd31c61141abd04a99fd6822c8558854ccde39a5684e7a56da27d"
)


def account_hex(free, nonce=7, reserved=0, frozen=0):
    return "0x" + (struct.pack("<IIIIQQQ", nonce, 0, 1, 0, free, reserved, frozen) + bytes(16)).hex()


def test_storage_key_matches_known_vector():
    assert rpc.account_storage_key(ALICE) == ALICE_KEY


def test_decode_account():
    info = rpc.decode_account(account_hex(2_346_000_000, nonce=3, reserved=5, frozen=9))
    assert info == {"nonce": 3, "free": 2_346_000_000, "reserved": 5, "frozen": 9}
    assert rpc.decode_account(None)["free"] == 0
    # u64 maximum must not overflow or go negative
    assert rpc.decode_account(account_hex(2**64 - 1))["free"] == 2**64 - 1
    with pytest.raises(ChainError):
        rpc.decode_account("0x1234")
    with pytest.raises(ChainError):
        rpc.decode_account("zz")


def test_balance_sends_expected_request(transport):
    transport.on("entrypoint-finney", body={"jsonrpc": "2.0", "id": 1, "result": account_hex(1_500_000_000)})
    assert rpc.balance_rao(ALICE, transport=transport) == 1_500_000_000
    request = transport.requests[0]
    assert request["url"] == "https://entrypoint-finney.opentensor.ai:443" and request["method"] == "POST"
    sent = json.loads(request["body"])
    assert sent["method"] == "state_getStorage" and sent["params"] == [ALICE_KEY]


def test_missing_account_is_zero(transport):
    transport.on("entrypoint-finney", body={"jsonrpc": "2.0", "id": 1, "result": None})
    assert rpc.balance_rao(ALICE, transport=transport) == 0


def test_node_error_and_bad_address(transport):
    transport.on("entrypoint-finney", body={"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "nope"}})
    with pytest.raises(ChainError, match="nope"):
        rpc.balance_rao(ALICE, transport=transport)
    with pytest.raises(ss58.Ss58Error):
        rpc.balance_rao("not-an-address", transport=transport)


def test_unreachable_node(transport, no_sleep):
    transport.on("entrypoint-finney", status=503, body="unavailable")
    with pytest.raises(ChainError, match="No pude consultar"):
        rpc.call("system_chain", [], transport=transport, sleep=no_sleep)
    assert len(transport.requests) == 3


def test_endpoint_resolution():
    assert rpc.resolve_endpoint(None) == rpc.FINNEY
    assert rpc.resolve_endpoint("test") == rpc.TESTNET
    assert rpc.resolve_endpoint(" Finney ") == rpc.FINNEY
    assert rpc.http_url("ws://127.0.0.1:9944") == "http://127.0.0.1:9944"
    assert rpc.http_url("https://node.example:443") == "https://node.example:443"
    with pytest.raises(ChainError):
        rpc.resolve_endpoint("ftp://x")
    with pytest.raises(ChainError):
        rpc.resolve_endpoint("mainnet-typo")
