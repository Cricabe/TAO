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
