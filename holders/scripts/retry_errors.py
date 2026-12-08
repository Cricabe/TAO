"""Re-fetch only the blocks whose explorer decode failed, then rebuild ledger rows and summary."""
import json, os, sys
sys.argv = sys.argv[:1] + ["x", "x", "0"] if False else sys.argv
sys.path.insert(0, os.path.dirname(__file__))
import importlib.util
src = open(os.path.join(os.path.dirname(__file__), "decode_tmc.py")).read().rsplit("main()", 1)[0]
exec(src)
address, out_dir, pin = sys.argv[1], sys.argv[2], int(sys.argv[3])
vals = {int(k): v for k, v in json.load(open(f"{out_dir}/{address}.cache.json"))["vals"].items()}
recs = [json.loads(l) for l in open(f"{out_dir}/{address}.raw.jsonl")]
fixed = 0
for i, r in enumerate(recs):
    if r["errors"]:
        n = one(address, r["block"])
        if not n["errors"]: recs[i] = n; fixed += 1
ledger = []
for rec in recs:
    n = rec["block"]; row = classify(address, rec, vals[n - 1], vals[n]); row["timestamp"] = rec.get("timestamp_iso")
    row["extrinsics"] = [{"idx": x["idx"], "signer": x["signer"], "hash": x["hash"], "call": x["call"]} for x in rec["extrinsics"]]
    ledger.append(row)
open(f"{out_dir}/{address}.raw.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in recs))
open(f"{out_dir}/{address}.ledger.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in ledger))
s = json.load(open(f"{out_dir}/{address}.summary.json"))
s["rows_with_unexplained_delta"] = sum(1 for r in ledger if r["unexplained"] != 0)
s["rows_with_decode_errors"] = sum(1 for r in recs if r["errors"])
s["total_transfer_in"] = sum(t["amount"] for r in ledger for t in r["transfers_in"])
s["total_transfer_out"] = sum(t["amount"] for r in ledger for t in r["transfers_out"])
s["first_change_time"] = ledger[0]["timestamp"] if ledger else None
json.dump(s, open(f"{out_dir}/{address}.summary.json", "w"), indent=1)
print(address[:8], "fixed", fixed, "unexplained", s["rows_with_unexplained_delta"], "errors", s["rows_with_decode_errors"])
