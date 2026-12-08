import asyncio, json
from async_substrate_interface import AsyncSubstrateInterface
URL = "wss://archive.chain.opentensor.ai:443"
async def main():
    async with AsyncSubstrateInterface(URL, ss58_format=42) as s:
        rt = await s.init_runtime()
        md = rt.metadata
        print("runtime spec:", rt.runtime_version)
        for p in md.pallets:
            if p.name in ("SubtensorModule", "Swap"):
                names = [f.name for f in (p.storage or [])]
                print(p.name, "storage count", len(names))
                sel = [n for n in names if any(k in n for k in ("Stake", "Alpha", "Share", "SubnetTAO", "Coldkey", "Owner", "TotalIssuance", "Lock"))]
                print("  ", sel)
        # runtime apis
        try:
            apis = rt.metadata_v15.value()["apis"] if getattr(rt, "metadata_v15", None) else None
        except Exception as ex:
            apis = None; print("v15 apis lookup failed", type(ex).__name__, ex)
        if apis:
            for a in apis:
                if any(k in a["name"] for k in ("Stake", "Subnet", "Swap", "Delegate")):
                    print("API", a["name"], [m["name"] for m in a["methods"]])
asyncio.run(asyncio.wait_for(main(), 300))
