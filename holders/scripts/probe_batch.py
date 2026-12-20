import sys, json, time, urllib.request
sys.path.insert(0, "/tmp/claude-0/s/253074704009/scratchpad/holders/scripts")
from lib import *
def batch(calls, timeout=120):
    body = json.dumps([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]).encode()
    req = urllib.request.Request(ARCHIVE, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)
for size in (10, 100, 500):
    t = time.time()
    try:
        res = batch([("chain_getBlockHash", [1000000 + i * 1000]) for i in range(size)])
        ok = isinstance(res, list) and len(res) == size
        print(f"batch {size} getBlockHash: {time.time()-t:.2f}s ok={ok}", (res if not ok else "")[:200] if not ok else "")
    except Exception as ex:
        print(f"batch {size} failed: {type(ex).__name__} {str(ex)[:200]}")
key = account_key("5Hd2ze5ug8n1bo3UCAcQsf66VNjKqGos8u6apNfzcU86pg4N")
res = batch([("chain_getBlockHash", [1000000 + i * 80000]) for i in range(100)])
hashes = [r["result"] for r in sorted(res, key=lambda r: r["id"])]
t = time.time()
res = batch([("state_getStorage", [key, h]) for h in hashes])
print(f"batch 100 getStorage at historic blocks: {time.time()-t:.2f}s", sum(1 for r in res if r.get("result")), "non-null;", "errors:", sum(1 for r in res if "error" in r))
vals = [decode_account(r.get("result")) for r in sorted(res, key=lambda r: r["id"])]
print([ (v["nonce"], round(v["free"]/1e9)) if v else None for v in vals][:100:9])
