import json, time, urllib.request, sys
sys.path.insert(0, "/tmp/claude-0/s/253074704009/scratchpad/holders/scripts")
from lib import account_key, decode_account
ONF = "https://bittensor-finney.api.onfinality.io/public"
def batch(url, calls, timeout=120):
    body = json.dumps([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "tao-holders-scan/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
key = account_key("5Gs1zPdtVKJ9dh1DdTRYrNPbxnkBmLCBPQ5FVMjn7mV1kUNA")
for size in (10, 40, 100):
    t = time.time()
    st, res = batch(ONF, [("chain_getBlockHash", [3000000 + i * 1000]) for i in range(size)])
    ok = isinstance(res, list) and len(res) == size and all("result" in r for r in res)
    print(f"onfinality batch {size} hashes: {time.time()-t:.2f}s status={st} ok={ok}", "" if ok else str(res)[:300])
    if ok:
        hs = [r["result"] for r in sorted(res, key=lambda r: r["id"])]
        t = time.time()
        st, res2 = batch(ONF, [("state_getStorage", [key, h]) for h in hs])
        ok2 = isinstance(res2, list) and len(res2) == size and all("result" in r for r in res2)
        print(f"   storage: {time.time()-t:.2f}s status={st} ok={ok2}", "" if ok2 else str(res2)[:300])
        if ok2:
            v = [decode_account(r["result"]) for r in sorted(res2, key=lambda r: r["id"])]
            print("   sample:", [(x["nonce"], round(x["free"] / 1e9, 2)) if x else None for x in v[:3]])
