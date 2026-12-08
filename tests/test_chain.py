"""chain.py against a scripted client: no network, no real keys, nothing sent."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from taowallet import chain, rpc, ss58
from taowallet.errors import ChainError

SENDER = ss58.encode(bytes(range(32)))
DEST_KEY = bytes.fromhex("9095c8e1867ad223abd0e6bc99d5f552e615f4b8f9cd42491fc6e58e9788fb0d")
DEST = ss58.encode(DEST_KEY)
OTHER = ss58.encode(bytes(range(2, 34)))
AMOUNT = 123_456_789
# Captured from the real chain (finney, runtime 498) for exactly this destination and amount.
REAL_CALL = bytes.fromhex("0503009095c8e1867ad223abd0e6bc99d5f552e615f4b8f9cd42491fc6e58e9788fb0d56346f1d")
TX_HASH = "0x" + "ab" * 32


class Signer:
    def __init__(self, address=SENDER, valid=True):
        self.ss58_address = address
        self.valid = valid
        self.signed = []

    def sign(self, payload):
        self.signed.append(bytes(payload))
        return b"\x07" * 64

    def verify(self, payload, signature):
        return self.valid


class FakeClient:
    def __init__(self, *, fee=101_874, deposit=500, result=None, submit_error=None, call_data=None,
                 era=None, genesis=chain.FINNEY_GENESIS, address=None, hash_fails=False):
        self.fee, self.deposit = fee, deposit
        self.result = result or SimpleNamespace(
            success=True, message="Success", block_hash="0xblock", extrinsic_id="9675900-0007",
            fee=SimpleNamespace(rao=101_874), explorer_url="https://explorer/x", error=None, data={},
        )
        self.submit_error = submit_error
        self.call_data, self.era, self.genesis, self.address = call_data, era, genesis, address
        self.submitted, self.plans, self.prepared = [], [], []
        self.entered = self.closed = 0

        async def attach(unsigned, signature):
            if hash_fails:
                raise RuntimeError("private api moved")
            return SimpleNamespace(extrinsic_hash=TX_HASH)

        self._substrate = SimpleNamespace(raw=SimpleNamespace(attach_signature=attach))

    async def __aenter__(self):
        self.entered += 1
        return self

    async def __aexit__(self, *exc):
        self.closed += 1

    async def constant(self, item):
        assert item == "ExistentialDeposit"
        return self.deposit

    async def plan(self, intent, wallet, period=None):
        self.plans.append((intent, wallet.ss58_address, wallet.public_key, period))
        return SimpleNamespace(fee=SimpleNamespace(rao=self.fee))

    async def compose(self, call):
        return call

    async def prepare_call(self, call, *, address, period):
        self.prepared.append((call, address, period))
        data = self.call_data or (b"\x05\x03" + chain.transfer_arguments(call["dest"], call["value"]))
        return SimpleNamespace(
            call_data=data,
            payload=data + b"\x15\x02\x00\x00extra",
            address=self.address or address,
            era=self.era if self.era is not None else {"period": period, "current": 9_675_946},
            genesis_hash=self.genesis,
        )

    async def submit_signature(self, unsigned, signature, *, wait_for_inclusion, wait_for_finalization):
        self.submitted.append((unsigned, signature, wait_for_inclusion, wait_for_finalization))
        if self.submit_error:
            raise self.submit_error
        return self.result


FAKE_BT = SimpleNamespace(
    constants=SimpleNamespace(Balances=SimpleNamespace(ExistentialDeposit="ExistentialDeposit")),
    calls=SimpleNamespace(Balances=SimpleNamespace(transfer_keep_alive=lambda dest, value: {"dest": dest, "value": value})),
    Transfer=lambda dest_ss58, amount_tao: {"dest": dest_ss58, "amount": amount_tao},
    Balance=SimpleNamespace(from_rao=lambda rao: ("rao", rao)),
)


@pytest.fixture
def client(monkeypatch):
    holder = {"client": FakeClient(), "endpoints": []}

    def make(endpoint):
        holder["endpoints"].append(endpoint)
        return holder["client"]

    monkeypatch.setattr(chain, "_client", make)
    monkeypatch.setattr(chain, "_bt", lambda: FAKE_BT)
    monkeypatch.setattr(chain, "_existential_deposit", {})
    return holder


def failure(**overrides):
    base = dict(success=False, message="boom", block_hash=None, extrinsic_id=None, fee=None,
                explorer_url=None, error=None, data={})
    base.update(overrides)
    return SimpleNamespace(**base)


# --- pure helpers -----------------------------------------------------------


@pytest.mark.parametrize(
    "value, encoded",
    [
        (0, "00"),
        (1, "04"),
        (63, "fc"),
        (64, "0101"),
        (16383, "fdff"),
        (16384, "02000100"),
        (2**30 - 1, "feffffff"),
        (2**30, "0300000040"),
        (AMOUNT, "56346f1d"),
        (10**9, "02286bee"),
        (5 * 10**9, "0700f2052a01"),
        (2**64 - 1, "13ffffffffffffffff"),
    ],
)
def test_compact_matches_scale_vectors(value, encoded):
    assert chain.compact(value).hex() == encoded


def test_compact_rejects_negative():
    with pytest.raises(ValueError):
        chain.compact(-1)


def test_transfer_arguments_match_bytes_seen_on_the_real_chain():
    assert REAL_CALL[:2] == b"\x05\x03"  # Balances.transfer_keep_alive
    assert chain.transfer_arguments(DEST, AMOUNT) == REAL_CALL[2:]


def test_ws_url_translates_schemes_and_nicknames():
    assert chain.ws_url(None) == rpc.FINNEY
    assert chain.ws_url("test") == rpc.TESTNET
    assert chain.ws_url("https://node.example:443") == "wss://node.example:443"
    assert chain.ws_url("http://localhost:9944") == "ws://localhost:9944"
    assert chain.ws_url("wss://node.example:443") == "wss://node.example:443"


def unsigned(**overrides):
    base = dict(
        call_data=REAL_CALL,
        payload=REAL_CALL + b"tail",
        address=SENDER,
        era={"period": 64, "current": 1},
        genesis_hash=chain.FINNEY_GENESIS,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def check(doc, **overrides):
    args = dict(sender=SENDER, dest=DEST, amount_rao=AMOUNT, endpoint_url=rpc.FINNEY)
    args.update(overrides)
    chain.check_unsigned(doc, **args)


def test_check_unsigned_accepts_the_exact_transfer():
    check(unsigned())


@pytest.mark.parametrize(
    "doc, overrides, text",
    [
        (unsigned(), {"dest": OTHER}, "no coincide"),
        (unsigned(), {"amount_rao": AMOUNT + 1}, "no coincide"),
        (unsigned(call_data=REAL_CALL + b"\x00", payload=REAL_CALL + b"\x00tail"), {}, "no coincide"),
        (unsigned(call_data=b"\x05"), {}, "no coincide"),
        (unsigned(payload=b"other" + REAL_CALL), {}, "no contiene"),
        (unsigned(address=OTHER), {}, "otra cuenta"),
        (unsigned(era="00"), {}, "vencimiento"),
        (unsigned(era={"period": 0}), {}, "vencimiento"),
        (unsigned(genesis_hash="0x" + "11" * 32), {}, "red principal"),
    ],
)
def test_check_unsigned_refuses_anything_else(doc, overrides, text):
    with pytest.raises(ChainError, match=text):
        check(doc, **overrides)


def test_check_unsigned_only_pins_genesis_on_mainnet():
    check(unsigned(genesis_hash="0x" + "11" * 32), endpoint_url=rpc.TESTNET)


# --- reads --------------------------------------------------------------------


def test_balance_uses_the_dependency_free_reader(monkeypatch):
    seen = []
    monkeypatch.setattr(rpc, "balance_rao", lambda address, endpoint: seen.append((address, endpoint)) or 42)
    assert chain.balance_rao(SENDER, "test") == 42
    assert seen == [(SENDER, "test")]


def test_fee_is_quoted_for_the_exact_transfer_without_a_key(client):
    assert chain.estimate_fee_rao(SENDER, DEST, AMOUNT, None) == 101_874
    intent, address, public_key, period = client["client"].plans[0]
    assert intent == {"dest": DEST, "amount": ("rao", AMOUNT)}
    assert (address, public_key, period) == (SENDER, bytes(range(32)), chain.ERA_PERIOD)
    assert client["client"].closed == 1
    # the same connection also learned the minimum balance: no second round trip
    assert chain.existential_deposit_rao(None) == 500
    assert client["client"].entered == 1


def test_existential_deposit_is_fetched_once_per_endpoint(client):
    client["client"].deposit = 777
    assert chain.existential_deposit_rao("test") == 777
    assert chain.existential_deposit_rao("test") == 777
    assert client["client"].entered == 1
    assert client["endpoints"] == ["test"]


@pytest.mark.parametrize("dest, amount", [("5notanaddress", AMOUNT), (DEST, 0), (DEST, -5), (DEST, 2**64), (DEST, 1.5), (DEST, True)])
def test_bad_requests_never_reach_the_network(client, dest, amount):
    with pytest.raises(ChainError):
        chain.estimate_fee_rao(SENDER, dest, amount, None)
    with pytest.raises(ChainError):
        chain.transfer(Signer(), dest, amount, None)
    assert client["client"].entered == 0


def test_read_failures_become_chain_errors(client):
    async def broken(intent, wallet, period=None):
        raise RuntimeError("socket closed")

    client["client"].plan = broken
    with pytest.raises(ChainError, match="RuntimeError: socket closed"):
        chain.estimate_fee_rao(SENDER, DEST, AMOUNT, None)


def test_missing_library_gives_install_hint(monkeypatch):
    monkeypatch.setitem(sys.modules, "bittensor", None)
    with pytest.raises(ChainError, match=r"pip install 'taowallet\[wallet\]'"):
        chain._bt()


# --- transfer -----------------------------------------------------------------


def test_transfer_signs_what_was_asked_and_submits_once(client):
    signer = Signer()
    result = chain.transfer(signer, DEST, AMOUNT, None)

    fake = client["client"]
    assert fake.prepared == [({"dest": DEST, "value": AMOUNT}, SENDER, chain.ERA_PERIOD)]
    assert signer.signed == [REAL_CALL + b"\x15\x02\x00\x00extra"]
    assert len(fake.submitted) == 1
    _unsigned, signature, inclusion, finalization = fake.submitted[0]
    assert signature == b"\x07" * 64 and inclusion is True and finalization is True
    assert result == chain.TransferResult(
        tx_hash=TX_HASH, block_hash="0xblock", extrinsic_id="9675900-0007", fee_rao=101_874,
        explorer_url="https://explorer/x",
    )
    assert fake.closed == 1


def test_transfer_falls_back_to_the_extrinsic_id_when_the_hash_is_unavailable(client):
    client["client"] = FakeClient(hash_fails=True)
    assert chain.transfer(Signer(), DEST, AMOUNT, None).tx_hash == "9675900-0007"


def test_transfer_refuses_to_sign_a_different_destination(client):
    evil = b"\x05\x03" + chain.transfer_arguments(OTHER, AMOUNT)
    client["client"] = FakeClient(call_data=evil)
    signer = Signer()
    with pytest.raises(ChainError, match="No se firmó ni se envió nada"):
        chain.transfer(signer, DEST, AMOUNT, None)
    assert signer.signed == [] and client["client"].submitted == []
    assert client["client"].closed == 1


def test_transfer_refuses_an_immortal_transaction(client):
    client["client"] = FakeClient(era="00")
    with pytest.raises(ChainError, match="vencimiento"):
        chain.transfer(Signer(), DEST, AMOUNT, None)
    assert client["client"].submitted == []


def test_transfer_does_not_submit_an_invalid_signature(client):
    with pytest.raises(ChainError, match="firma generada no es válida"):
        chain.transfer(Signer(valid=False), DEST, AMOUNT, None)
    assert client["client"].submitted == []


def test_transfer_to_self_is_refused(client):
    with pytest.raises(ChainError, match="misma cuenta"):
        chain.transfer(Signer(address=DEST), DEST, AMOUNT, None)
    assert client["client"].entered == 0


def test_preparation_errors_say_nothing_was_sent(client):
    async def broken(call, *, address, period):
        raise RuntimeError("metadata unavailable")

    client["client"].prepare_call = broken
    with pytest.raises(ChainError, match="no se envió nada"):
        chain.transfer(Signer(), DEST, AMOUNT, None)
    assert client["client"].submitted == []


def test_connection_failure_says_nothing_was_sent(client, monkeypatch):
    def refuse(endpoint):
        raise OSError("dns")

    monkeypatch.setattr(chain, "_client", refuse)
    with pytest.raises(ChainError, match="no se envió nada"):
        chain.transfer(Signer(), DEST, AMOUNT, None)


@pytest.mark.parametrize("error", [RuntimeError("connection lost"), asyncio.TimeoutError()])
def test_a_lost_submission_is_reported_as_unknown_and_never_retried(client, error):
    client["client"] = FakeClient(submit_error=error)
    with pytest.raises(ChainError) as caught:
        chain.transfer(Signer(), DEST, AMOUNT, None)
    message = str(caught.value)
    assert "NO la repitas" in message and TX_HASH in message and "14 minutos" in message
    assert len(client["client"].submitted) == 1
    assert client["client"].closed == 1


def test_unknown_outcome_flag_from_the_library_is_respected(client):
    client["client"] = FakeClient(result=failure(data={"submission_outcome_unknown": True}))
    with pytest.raises(ChainError, match="NO la repitas"):
        chain.transfer(Signer(), DEST, AMOUNT, None)


def test_rejection_before_inclusion_says_nothing_was_sent(client):
    client["client"] = FakeClient(result=failure(message="Invalid Transaction: Payment"))
    with pytest.raises(ChainError, match="rechazó la transferencia; no se envió nada. Motivo: Invalid Transaction: Payment"):
        chain.transfer(Signer(), DEST, AMOUNT, None)


def test_failure_inside_a_block_explains_that_the_fee_was_charged(client):
    client["client"] = FakeClient(
        result=failure(message="InsufficientBalance", block_hash="0xblock", extrinsic_id="9675900-0007")
    )
    with pytest.raises(ChainError) as caught:
        chain.transfer(Signer(), DEST, AMOUNT, None)
    message = str(caught.value)
    assert "9675900-0007" in message and "FALLÓ: InsufficientBalance" in message and "comisión de red sí se cobró" in message
