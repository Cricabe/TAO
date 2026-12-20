import json, sys
D = "/tmp/claude-0/s/253074704009/scratchpad/holders/"
free = {}
for line in open(D + "accounts.tsv"):
    if line.startswith("#"): continue
    a, f, r, fr, n = line.rstrip("\n").split("\t")
    free[a] = (int(f), int(r), int(n))
stake = {}
for line in open(D + "stake.tsv"):
    if line.startswith("#"): continue
    ck, npos, alpha, tao, root, bh, bn = line.rstrip("\n").split("\t")
    stake[ck] = (int(tao), int(npos), int(root), bh, bn)
labels = {}
for e in json.load(open(D + "dl/tmc_exchanges.json")):
    for c in e["coldkeys"]:
        labels[c] = e["exchange"].replace("․", ".")
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
def pub(addr):
    n = 0
    for ch in addr: n = n * 58 + B58.index(ch)
    return n.to_bytes(35, "big")[1:33]
rows = []
for a in set(free) | set(stake):
    f, r, n = free.get(a, (0, 0, 0)); s = stake.get(a, (0, 0, 0, "", ""))
    rows.append({"address": a, "free": f, "reserved": r, "staked_tao": s[0], "positions": s[1], "root_stake": s[2],
                 "total": f + r + s[0], "nonce": n, "label": labels.get(a, ""),
                 "protocol": pub(a)[:4] == b"modl"})
rows.sort(key=lambda x: -x["total"])
json.dump(rows[:500], open(D + "ranking_top500.json", "w"), indent=0)
tot = sum(x["total"] for x in rows)
print("accounts:", len(rows), "sum total (free+reserved+stake value): %.2f TAO" % (tot / 1e9))
print("staking coldkeys without System.Account entry:", sum(1 for a in stake if a not in free))
k = 0
for i, x in enumerate(rows[:40], 1):
    tag = "PROTOCOL" if x["protocol"] else x["label"]
    if not x["protocol"]: k += 1
    print(f"{i:>3} {'' if x['protocol'] else '#'+str(k):>4} {x['address']} free={x['free']/1e9:>13,.2f} stake={x['staked_tao']/1e9:>13,.2f} total={x['total']/1e9:>13,.2f} pos={x['positions']:>4} nonce={x['nonce']:>6} {tag}")
