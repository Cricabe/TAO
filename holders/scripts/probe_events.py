import asyncio, sys, time, json
from async_substrate_interface import AsyncSubstrateInterface
URL = "wss://archive.chain.opentensor.ai:443"
async def main():
    async with AsyncSubstrateInterface(URL, ss58_format=42) as s:
        for n in (9675749, 6000000, 3000000, 1000000, 100000, 1):
            t = time.time()
            try:
                h = await s.get_block_hash(n)
                ev = await s.get_events(block_hash=h)
                names = {}
                sample = None
                for e in ev:
                    v = e.value if hasattr(e, "value") else e
                    name = f"{v.get('module_id')}.{v.get('event_id')}"
                    names[name] = names.get(name, 0) + 1
                    if name == "Balances.Transfer" and sample is None:
                        sample = v
                print(n, "events:", len(ev), "%.1fs" % (time.time() - t), dict(sorted(names.items(), key=lambda kv: -kv[1])[:6]))
                if sample:
                    print("   sample transfer:", json.dumps(sample, default=str)[:400])
            except Exception as ex:
                print(n, "FAILED", type(ex).__name__, str(ex)[:300])
asyncio.run(asyncio.wait_for(main(), 300))
