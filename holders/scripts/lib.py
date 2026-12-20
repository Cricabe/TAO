"""Shared helpers: JSON-RPC against the Bittensor archive node (stdlib only)."""
import hashlib, json, struct, time, urllib.request

ARCHIVE = "https://archive.chain.opentensor.ai:443"
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SYSTEM_ACCOUNT = bytes.fromhex("26aa394eea5630e07c48ae0c9558cef7b99d880ec681799c0cf30e8886371da9")
_id = 0

def rpc(method, params=(), url=ARCHIVE, timeout=120, retries=5):
    global _id
    last = None
    for attempt in range(retries):
        _id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": _id, "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "tao-holders-scan/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                j = json.load(r)
            if "error" in j:
                raise RuntimeError(f"rpc error {method}: {j['error']}")
            return j["result"]
        except RuntimeError:
            raise
        except Exception as exc:  # network hiccup: retry
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"rpc failed {method}: {last}")

def ss58_encode(pub, prefix=42):
    raw = bytes([prefix]) + pub
    raw += hashlib.blake2b(b"SS58PRE" + raw, digest_size=64).digest()[:2]
    n = int.from_bytes(raw, "big"); out = ""
    while n:
        n, r = divmod(n, 58); out = B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\x00"))) + out

def ss58_decode(addr, prefix=42):
    n = 0
    for ch in addr:
        n = n * 58 + B58.index(ch)
    raw = n.to_bytes(35, "big")
    assert raw[0] == prefix, "wrong prefix"
    assert hashlib.blake2b(b"SS58PRE" + raw[:-2], digest_size=64).digest()[:2] == raw[-2:], "bad checksum"
    return raw[1:33]

def account_key(addr_or_pub):
    pub = ss58_decode(addr_or_pub) if isinstance(addr_or_pub, str) else addr_or_pub
    return "0x" + (SYSTEM_ACCOUNT + hashlib.blake2b(pub, digest_size=16).digest() + pub).hex()

def decode_account(hexdata):
    if hexdata is None:
        return None
    b = bytes.fromhex(hexdata[2:])
    nonce, consumers, providers, sufficients, free, reserved, frozen = struct.unpack_from("<IIIIQQQ", b, 0)
    return dict(nonce=nonce, consumers=consumers, providers=providers, sufficients=sufficients,
                free=free, reserved=reserved, frozen=frozen)

def block_hash(n):
    return rpc("chain_getBlockHash", [n])

def header_number(h):
    return int(rpc("chain_getHeader", [h])["number"], 16)
