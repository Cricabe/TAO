"""Full scan of System.Account at one pinned block. Output: accounts.tsv (address, free, reserved, frozen, nonce)."""
import sys, time, json, threading
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "/tmp/claude-0/s/253074704009/scratchpad/holders/scripts")
from lib import *

OUT = sys.argv[1]
PIN = sys.argv[2] if len(sys.argv) > 2 else None
if PIN:
    pin_hash = block_hash(int(PIN)); pin_num = int(PIN)
else:
    pin_hash = rpc("chain_getFinalizedHead"); pin_num = header_number(pin_hash)
print("pinned block", pin_num, pin_hash, flush=True)
PREFIX = "0x" + SYSTEM_ACCOUNT.hex()
lock = threading.Lock()
rows = []
done_pages = [0]

def scan(byte):
    """All keys whose blake2_128 hash starts with this byte."""
    sub = PREFIX + f"{byte:02x}"
    start = None
    local = []
    while True:
        keys = rpc("state_getKeysPaged", [sub, 1000, start, pin_hash])
        if not keys:
            break
        changes = rpc("state_queryStorageAt", [keys, pin_hash])[0]["changes"]
        for k, v in changes:
            pub = bytes.fromhex(k[2:])[-32:]
            info = decode_account(v)
            if info is None:
                continue
            local.append((ss58_encode(pub), info["free"], info["reserved"], info["frozen"], info["nonce"]))
        start = keys[-1]
        if len(keys) < 1000:
            break
    with lock:
        rows.extend(local)
        done_pages[0] += 1
        if done_pages[0] % 32 == 0:
            print(f"  {done_pages[0]}/256 prefixes, {len(rows)} accounts", flush=True)

t = time.time()
with ThreadPoolExecutor(max_workers=12) as ex:
    list(ex.map(scan, range(256)))
rows.sort(key=lambda r: -r[1])
with open(OUT, "w") as f:
    f.write(f"# block {pin_num} {pin_hash}\n")
    for r in rows:
        f.write("\t".join(map(str, r)) + "\n")
total_free = sum(r[1] for r in rows); total_res = sum(r[2] for r in rows)
issuance = rpc("state_getStorage", ["0xc2261276cc9d1f8598ea4b6a74b15c2f57c875e4cff74148e4628f264b974c80", pin_hash])
iss = int.from_bytes(bytes.fromhex(issuance[2:])[:8], "little")
print(json.dumps({"block": pin_num, "hash": pin_hash, "accounts": len(rows), "sum_free_tao": total_free / 1e9,
                  "sum_reserved_tao": total_res / 1e9, "balances_total_issuance_tao": iss / 1e9,
                  "seconds": round(time.time() - t, 1)}), flush=True)
