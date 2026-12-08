import asyncio, json, time
from async_substrate_interface import AsyncSubstrateInterface
URL = "wss://archive.chain.opentensor.ai:443"
PIN = 9675844
async def main():
    async with AsyncSubstrateInterface(URL, ss58_format=42) as s:
        h = await s.get_block_hash(PIN)
        rt = await s.init_runtime(block_hash=h)
        n = await s.query("SubtensorModule", "NumStakingColdkeys", block_hash=h)
        print("NumStakingColdkeys:", n.value if hasattr(n, "value") else n)
        for name in ("TotalStake", "TotalIssuance"):
            v = await s.query("SubtensorModule", name, block_hash=h)
            print(name, (v.value if hasattr(v, "value") else v))
        first = await s.query("SubtensorModule", "StakingColdkeysByIndex", [0], block_hash=h)
        print("StakingColdkeysByIndex[0]:", first.value if hasattr(first, "value") else first)
        # runtime api
        addr = "5Hd2ze5ug8n1bo3UCAcQsf66VNjKqGos8u6apNfzcU86pg4N"
        t = time.time()
        try:
            r = await s.runtime_call("StakeInfoRuntimeApi", "get_stake_info_for_coldkey", [addr], block_hash=h)
            v = r.value if hasattr(r, "value") else r
            print("get_stake_info_for_coldkey: %.1fs" % (time.time() - t), type(v).__name__, len(v))
            print(json.dumps(v[:3], default=str)[:1500])
        except Exception as ex:
            print("runtime_call failed:", type(ex).__name__, str(ex)[:500])
        try:
            r = await s.runtime_call("StakeInfoRuntimeApi", "get_stake_info_for_coldkeys", [[addr, "5HMtFEQ9Kw3j4mKyQKX17HutMSB5o1jLWbFMTGgVkzeS8CCx"]], block_hash=h)
            v = r.value if hasattr(r, "value") else r
            print("coldkeys call ok:", type(v).__name__, len(v), [(str(x[0])[:10], len(x[1])) for x in v])
        except Exception as ex:
            print("coldkeys runtime_call failed:", type(ex).__name__, str(ex)[:500])
        try:
            apis = rt.metadata_v15.value()
        except Exception as ex:
            apis = None
        try:
            from async_substrate_interface.types import Runtime
            print("runtime attrs:", [a for a in dir(rt) if "api" in a.lower() or "v15" in a.lower()])
        except Exception as ex:
            print(ex)
        # prices
        try:
            r = await s.rpc_request("swap_currentAlphaPriceAll", [h])
            res = r.get("result")
            print("swap_currentAlphaPriceAll:", type(res).__name__, str(res)[:300])
        except Exception as ex:
            print("price rpc failed", type(ex).__name__, str(ex)[:300])
asyncio.run(asyncio.wait_for(main(), 300))
