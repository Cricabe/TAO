"""Read-only checks against the real network.  Opt in with TAOWALLET_LIVE=1.

Nothing is ever submitted: the transfer is built and signed with a throwaway
key that has no funds, and then discarded.
"""

import asyncio
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("TAOWALLET_LIVE") != "1", reason="set TAOWALLET_LIVE=1 to touch the network")


def test_quote_and_sign_without_submitting():
    bt = pytest.importorskip("bittensor")
    from bittensor.keyfiles import Keypair

    from taowallet import chain

    signer = Keypair.create_from_mnemonic(Keypair.generate_mnemonic(12))
    dest = Keypair.create_from_mnemonic(Keypair.generate_mnemonic(12)).ss58_address
    amount = 123_456_789

    assert chain.balance_rao(signer.ss58_address) == 0
    fee = chain.estimate_fee_rao(signer.ss58_address, dest, amount)
    assert 10_000 < fee < 10_000_000
    assert chain.existential_deposit_rao() == 500

    async def build():
        async with chain._client(None) as client:
            call = await client.compose(bt.calls.Balances.transfer_keep_alive(dest=dest, value=amount))
            unsigned = await client.prepare_call(call, address=signer.ss58_address, period=chain.ERA_PERIOD)
            chain.check_unsigned(
                unsigned, sender=signer.ss58_address, dest=dest, amount_rao=amount, endpoint_url=chain.ws_url(None)
            )
            with pytest.raises(chain.ChainError):
                chain.check_unsigned(
                    unsigned, sender=signer.ss58_address, dest=dest, amount_rao=amount + 1, endpoint_url=chain.ws_url(None)
                )
            signature = bytes(signer.sign(bytes(unsigned.payload)))
            assert signer.verify(bytes(unsigned.payload), signature)
            return await chain._signed_hash(client, unsigned, signature)

    tx_hash = asyncio.run(build())
    assert tx_hash and tx_hash.startswith("0x") and len(tx_hash) == 66


def test_node_accepts_our_signature_format():
    """Ask the node to validate (not submit) a transfer signed by an unfunded throwaway key.

    Invalid::Payment (0x010001) means format and signature are right and only funds are
    missing; Invalid::BadProof (0x010004) would mean the library signs wrongly for the
    current runtime.  Nothing enters the transaction pool.
    """
    bt = pytest.importorskip("bittensor")
    from bittensor.keyfiles import Keypair

    from taowallet import chain, rpc

    signer = Keypair.create_from_mnemonic(Keypair.generate_mnemonic(12))
    dest = Keypair.create_from_mnemonic(Keypair.generate_mnemonic(12)).ss58_address

    async def build():
        async with chain._client(None) as client:
            call = await client.compose(bt.calls.Balances.transfer_keep_alive(dest=dest, value=10**8))
            unsigned = await client.prepare_call(call, address=signer.ss58_address, period=chain.ERA_PERIOD)
            good = bytes(signer.sign(bytes(unsigned.payload)))
            bad = bytes([good[0] ^ 1]) + good[1:]
            raw = client._substrate.raw
            return [(await raw.attach_signature(unsigned, sig)).data for sig in (good, bad)]

    good, bad = asyncio.run(build())
    head = rpc.call("chain_getFinalizedHead", [])

    def validate(data):
        return rpc.call("state_call", ["TaggedTransactionQueue_validate_transaction", "0x02" + data.hex() + head[2:], head])

    assert validate(good).startswith("0x010001")
    assert validate(bad).startswith("0x010004")
