"""Decode change blocks via the taomarketcap public API and build the ledger.
Balances before/after come from the chain (history.py cache); events from the explorer;
each row is reconciled: explained delta must equal the on-chain delta."""
import json, os, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
from history import classify, contains
from lib import decode_account

API = "https://api.taomarketcap.com/public/v1/"

def get(path):
    wait = 2.0
    for _ in range(12):
        try:
            req = urllib.request.Request(API + path, headers={"User-Agent": "curl/8", "Accept": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504): raise
        except Exception:
            pass
        time.sleep(wait); wait = min(wait * 1.6, 60)
    raise RuntimeError("explorer unavailable: " + path)

def paged(kind, n):
    out, off = [], 0
    while True:
        d = get(f"{kind}/?block={n}&limit=100&offset={off}")
        out += d["results"]; off += 100
        if off >= d["count"] or not d["results"]: return out

def one(address, n):
    rec = {"block": n, "timestamp_ms": None, "events": [], "extrinsics": [], "errors": [], "source": "taomarketcap"}
    try:
        xts, evs = paged("extrinsics", n), paged("events", n)
    except Exception as ex:
        rec["errors"].append(str(ex)[:200]); return rec
    signed = set()
    for x in xts:
        if x.get("timestamp") and rec["timestamp_ms"] is None: rec["timestamp_iso"] = x["timestamp"]
        if x.get("address") == address or contains(x.get("calls"), [address]):
            rec["extrinsics"].append({"idx": x["extrinsic_idx"], "signer": x.get("address"), "hash": x.get("hash"),
                "success": x.get("success"), "call": "+".join(c.get("name", "?") for c in x.get("calls") or []) , "args": [c.get("args") for c in x.get("calls") or []]})
            if x.get("address") == address: signed.add(x["extrinsic_idx"])
    for e in sorted(evs, key=lambda e: e["event_idx"]):
        mine = contains(e.get("attributes"), [address])
        if mine or e.get("extrinsic_idx") in signed:
            rec["events"].append({"name": e["name"], "extrinsic_idx": e.get("extrinsic_idx"), "phase": e.get("phase"),
                                  "attributes": e.get("attributes"), "mentions_account": mine})
    return rec

def main():
    address, out_dir, pin = sys.argv[1], sys.argv[2], int(sys.argv[3])
    c = json.load(open(f"{out_dir}/{address}.cache.json"))
    vals = {int(k): v for k, v in c["vals"].items()}
    changes = sorted(h for h in vals if h > 0 and (h - 1) in vals and vals[h] != vals[h - 1])
    t0 = time.time()
    # Reuse blocks already decoded without errors in an earlier run (history does not change).
    prev = {}
    if os.path.exists(f"{out_dir}/{address}.raw.jsonl"):
        for line in open(f"{out_dir}/{address}.raw.jsonl"):
            r = json.loads(line)
            if not r.get("errors"): prev[r["block"]] = r
    todo = [n for n in changes if n not in prev]
    with ThreadPoolExecutor(4) as ex:
        fresh = dict(zip(todo, ex.map(lambda n: one(address, n), todo)))
    recs = [prev.get(n) or fresh[n] for n in changes]
    ledger = []
    for n, rec in zip(changes, recs):
        row = classify(address, rec, vals[n - 1], vals[n]); row["timestamp"] = rec.get("timestamp_iso")
        row["extrinsics"] = [{"idx": x["idx"], "signer": x["signer"], "hash": x["hash"], "call": x["call"]} for x in rec["extrinsics"]]
        ledger.append(row)
    with open(f"{out_dir}/{address}.raw.jsonl", "w") as f:
        for r in recs: f.write(json.dumps(r) + "\n")
    with open(f"{out_dir}/{address}.ledger.jsonl", "w") as f:
        for r in ledger: f.write(json.dumps(r) + "\n")
    g, fin = decode_account(vals[0]), decode_account(vals[pin])
    sd = sum(r["delta_free"] for r in ledger)
    s = {"address": address, "pin_block": pin, "genesis_account": g, "final_account": fin, "change_blocks": len(changes),
         "first_change_block": changes[0] if changes else None, "last_change_block": changes[-1] if changes else None,
         "first_change_time": ledger[0]["timestamp"] if ledger else None,
         "sum_delta_free": sd, "reconciles": (g or {}).get("free", 0) + sd == (fin or {}).get("free", 0),
         "rows_with_unexplained_delta": sum(1 for r in ledger if r["unexplained"] != 0),
         "rows_with_decode_errors": sum(1 for r in recs if r["errors"]),
         "total_transfer_in": sum(t["amount"] for r in ledger for t in r["transfers_in"]),
         "total_transfer_out": sum(t["amount"] for r in ledger for t in r["transfers_out"]),
         "event_source": "taomarketcap", "reused_blocks": len(changes) - len(todo), "seconds_decode": round(time.time() - t0, 1)}
    json.dump(s, open(f"{out_dir}/{address}.summary.json", "w"), indent=1)
    print(json.dumps(s))
main()
