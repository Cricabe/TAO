"""Exceptions shared by the wallet and chain layers (kept free of heavy imports)."""


class WalletError(Exception):
    """Problem with a local key file: missing, wrong password, bad mnemonic."""


class ChainError(Exception):
    """The Bittensor network rejected a request or could not be reached."""
