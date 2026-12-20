import sys, time
sys.path.insert(0, "/tmp/claude-0/s/253074704009/scratchpad/holders/scripts")
from lib import *
fin = rpc("chain_getFinalizedHead"); head = header_number(fin)
print("finalized", head, fin)
addr = "5CxycCbVAvLT7StN7Y3XMDbUeMTWY1wQMQWJme6xpU8BTZ9o"
key = account_key(addr)
print("now:", decode_account(rpc("state_getStorage", [key, fin])))
print("genesis:", decode_account(rpc("state_getStorage", [key, block_hash(0)])))
for span in (100, 1000, 5000, 20000):
    a, b = head - span, head
    t = time.time()
    try:
        res = rpc("state_queryStorage", [[key], block_hash(a), block_hash(b)], timeout=180, retries=1)
        print(f"queryStorage span={span}: {time.time()-t:.1f}s, {len(res)} change sets")
    except Exception as e:
        print(f"queryStorage span={span}: FAILED after {time.time()-t:.1f}s: {str(e)[:200]}")
# old range
for span in (2000,):
    t = time.time()
    try:
        res = rpc("state_queryStorage", [[key], block_hash(1000000), block_hash(1000000 + span)], timeout=180, retries=1)
        print(f"queryStorage old span={span}: {time.time()-t:.1f}s, {len(res)} change sets")
    except Exception as e:
        print(f"queryStorage old span={span}: FAILED after {time.time()-t:.1f}s: {str(e)[:200]}")
# speed of point lookups at historical blocks
t = time.time()
for n in (1, 500000, 2000000, 4000000, 6000000, 8000000):
    h = block_hash(n); info = decode_account(rpc("state_getStorage", [key, h]))
    print(n, info and (info["nonce"], info["free"] / 1e9))
print("6 point lookups: %.1fs" % (time.time() - t))
# keys paging speed
t = time.time()
keys = rpc("state_getKeysPagedAt" if False else "state_getKeysPaged", ["0x" + SYSTEM_ACCOUNT.hex(), 1000, None, fin])
print("1000 keys: %.1fs" % (time.time() - t), len(keys))
t = time.time()
vals = rpc("state_queryStorageAt", [keys, fin])
print("1000 values: %.1fs" % (time.time() - t), len(vals[0]["changes"]))
