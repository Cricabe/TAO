"""Stake of every staking coldkey at a pinned block, valued in TAO at the on-chain spot price.

Sources (all on-chain, at one block):
  SubtensorModule.StakingColdkeysByIndex  -> every coldkey that holds stake
  StakeInfoRuntimeApi.get_stake_info_for_coldkeys -> positions (hotkey, netuid, alpha)
  swap_currentAlphaPriceAll               -> TAO price of each subnet's alpha (netuid 0 == 1)
"""
import asyncio, json, sys, time
from async_substrate_interface import AsyncSubstrateInterface

URL = "wss://archive.chain.opentensor.ai:443"
PIN = int(sys.argv[1]); OUT = sys.argv[2]
BATCH = 100; CONC = 3

async def main():
    t0 = time.time()
    async with AsyncSubstrateInterface(URL, ss58_format=42) as s:
        h = await s.get_block_hash(PIN)
        await s.init_runtime(block_hash=h)
        n = (await s.query("SubtensorModule", "NumStakingColdkeys", block_hash=h)).value
        prices_raw = (await s.rpc_request("swap_currentAlphaPriceAll", [h]))["result"]
        prices = {p["netuid"]: int(p["price"]) for p in prices_raw}
        print("pin", PIN, h, "staking coldkeys:", n, "subnets with price:", len(prices), flush=True)
        coldkeys = []
        qm = await s.query_map("SubtensorModule", "StakingColdkeysByIndex", block_hash=h, page_size=1000)
        async for k, v in qm:
            coldkeys.append(v.value if hasattr(v, "value") else v)
        coldkeys = sorted(set(coldkeys))
        print("enumerated", len(coldkeys), "unique coldkeys in %.0fs" % (time.time() - t0), flush=True)
        sem = asyncio.Semaphore(CONC)
        results = {}
        done = [0]
        async def fetch(chunk):
            for attempt in range(6):
                try:
                    async with sem:
                        r = await s.runtime_call("StakeInfoRuntimeApi", "get_stake_info_for_coldkeys", [chunk], block_hash=h)
                    v = r.value if hasattr(r, "value") else r
                    for ck, infos in v:
                        results[ck] = infos
                    done[0] += len(chunk)
                    if done[0] % 5000 < len(chunk):
                        print(f"  {done[0]}/{len(coldkeys)} in {time.time()-t0:.0f}s", flush=True)
                    return
                except Exception as ex:
                    await asyncio.sleep(2 * (attempt + 1))
                    last = ex
            print("FAILED chunk", chunk[0], type(last).__name__, str(last)[:200], flush=True)
        await asyncio.gather(*[fetch(coldkeys[i:i + BATCH]) for i in range(0, len(coldkeys), BATCH)])
    missing = [c for c in coldkeys if c not in results]
    rows = []
    with open(OUT + ".positions.jsonl", "w") as f:
        for ck in coldkeys:
            infos = results.get(ck) or []
            tao = 0; root = 0; alpha = 0; best = None
            for i in infos:
                net = i["netuid"]; st = int(i["stake"])
                val = st if net == 0 else st * prices.get(net, 0) // 10**9
                tao += val; alpha += st
                if net == 0: root += st
                if best is None or val > best[0]: best = (val, i["hotkey"], net)
            f.write(json.dumps({"coldkey": ck, "tao_value": tao, "positions": [
                {"hotkey": i["hotkey"], "netuid": i["netuid"], "stake": int(i["stake"]), "locked": int(i.get("locked", 0))} for i in infos]}) + "\n")
            rows.append((ck, len(infos), alpha, tao, root, best[1] if best else "", best[2] if best else ""))
    rows.sort(key=lambda r: -r[3])
    with open(OUT, "w") as f:
        f.write(f"# block {PIN} {h} prices=spot\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\n")
    with open(OUT + ".prices.json", "w") as f:
        json.dump(prices, f)
    print(json.dumps({"block": PIN, "coldkeys": len(coldkeys), "missing": len(missing),
                      "sum_stake_tao_value": sum(r[3] for r in rows) / 1e9, "sum_root_stake_tao": sum(r[4] for r in rows) / 1e9,
                      "seconds": round(time.time() - t0, 1)}), flush=True)

asyncio.run(main())
