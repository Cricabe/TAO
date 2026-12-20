"""Reconstruct every balance change of one Bittensor account from genesis to a pinned block.

Method (no indexer needed, only the public archive node):
  1. Sample System.Account(address) on a grid of blocks, then bisect every interval whose
     end points differ until each change is pinned to a single block.
  2. For each change block: decode the block's events and extrinsics and keep the ones that
     involve the account, plus the block timestamp.
  3. Write a ledger: balance before/after (ground truth from state) and the decoded cause.

Usage: history.py ADDRESS OUT_DIR PIN_BLOCK [--grid N] [--max-changes N] [--no-decode]
"""
import asyncio, json, os, sys, time, urllib.request, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import ARCHIVE, account_key, decode_account, ss58_decode

WS = "wss://archive.chain.opentensor.ai:443"
# Two public archive nodes; each worker thread owns one and backs off on its own rate limit.
ENDPOINTS = [
    {"url": ARCHIVE, "batch": 40, "pause": 0.3},
    {"url": "https://bittensor-finney.api.onfinality.io/public", "batch": 10, "pause": 0.25},
]


class RateLimited(Exception):
    pass


def batch_once(url, calls, timeout=120):
    body = json.dumps([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "tao-holders-scan/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (429, 502, 503, 504):
            raise RateLimited(f"http {e.code}")
        raise
    if isinstance(res, dict):
        res = [res]
    if not isinstance(res, list) or len(res) != len(calls):
        raise RateLimited(f"short answer: {str(res)[:120]}")
    res.sort(key=lambda x: x.get("id", 0))
    for x in res:
        if "error" in x:
            msg = json.dumps(x["error"])
            if any(k in msg.lower() for k in ("rate limit", "too many", "budget", "-32004", "-32029")):
                raise RateLimited(msg[:160])
            raise RuntimeError(f"rpc error: {msg[:200]}")
    return [x["result"] for x in res]


class State:
    """Cached lookups of the raw System.Account value at block heights."""

    def __init__(self, address, cache_path=None, log=print):
        self.key = account_key(address)
        self.hashes = {}
        self.vals = {}
        self.lookups = 0
        self.cache_path = cache_path
        self.log = log
        self.rate_hits = 0
        if cache_path and os.path.exists(cache_path):
            data = json.load(open(cache_path))
            self.hashes = {int(k): v for k, v in data["hashes"].items()}
            self.vals = {int(k): v for k, v in data["vals"].items()}
            log(f"  resumed {len(self.vals)} cached lookups")

    def save(self):
        if self.cache_path:
            tmp = self.cache_path + ".tmp"
            json.dump({"hashes": self.hashes, "vals": self.vals}, open(tmp, "w"))
            os.replace(tmp, self.cache_path)

    def fetch(self, heights):
        import queue, threading
        need = sorted(set(h for h in heights if h not in self.vals))
        if not need:
            return
        q = queue.Queue()
        for n in need:
            q.put(n)
        lock = threading.Lock()
        failed = []

        def worker(ep):
            backoff = 5.0
            while True:
                chunk = []
                try:
                    while len(chunk) < ep["batch"]:
                        chunk.append(q.get_nowait())
                except queue.Empty:
                    pass
                if not chunk:
                    return
                while True:
                    try:
                        hs = batch_once(ep["url"], [("chain_getBlockHash", [n]) for n in chunk])
                        vs = batch_once(ep["url"], [("state_getStorage", [self.key, h]) for h in hs])
                        with lock:
                            for n, h, v in zip(chunk, hs, vs):
                                self.hashes[n] = h
                                self.vals[n] = v
                        backoff = 5.0
                        time.sleep(ep["pause"])
                        break
                    except RateLimited as ex:
                        with lock:
                            self.rate_hits += 1
                        # hand the work back so the other endpoint can take it, then wait
                        for n in chunk:
                            q.put(n)
                        time.sleep(backoff)
                        backoff = min(backoff * 1.6, 90)
                        chunk = []
                        try:
                            while len(chunk) < ep["batch"]:
                                chunk.append(q.get_nowait())
                        except queue.Empty:
                            pass
                        if not chunk:
                            return
                    except Exception as ex:
                        time.sleep(3)
                        with lock:
                            failed.append(str(ex)[:120])
                        if len(failed) > 200:
                            return

        threads = [threading.Thread(target=worker, args=(ep,), daemon=True) for ep in ENDPOINTS]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        missing = [n for n in need if n not in self.vals]
        if missing:
            raise RuntimeError(f"{len(missing)} lookups failed; last errors: {failed[-3:]}")
        self.lookups += len(need)
        self.save()


def find_changes(state, pin, grid, max_changes, log):
    points = sorted(set(range(0, pin, grid)) | {pin})
    state.fetch(points)
    intervals = [(a, b) for a, b in zip(points, points[1:]) if state.vals[a] != state.vals[b]]
    changes = []
    level = 0
    while intervals:
        level += 1
        open_ = []
        for a, b in intervals:
            if b - a == 1:
                changes.append(b)
            else:
                open_.append((a, b))
        if len(changes) + len(open_) > max_changes:
            return None, len(changes) + len(open_)
        state.fetch([(a + b) // 2 for a, b in open_])
        nxt = []
        for a, b in open_:
            m = (a + b) // 2
            if state.vals[a] != state.vals[m]:
                nxt.append((a, m))
            if state.vals[m] != state.vals[b]:
                nxt.append((m, b))
        intervals = nxt
        if level % 4 == 0:
            log(f"  bisect level {level}: {len(changes)} pinned, {len(intervals)} open, {state.lookups} lookups, {state.rate_hits} rate-limit waits")
    return sorted(changes), len(changes)


def contains(obj, needles):
    if isinstance(obj, str):
        return obj in needles
    if isinstance(obj, dict):
        return any(contains(v, needles) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(contains(v, needles) for v in obj)
    return False


def plain(obj):
    if isinstance(obj, dict):
        return {str(k): plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [plain(v) for v in obj]
    if isinstance(obj, (int, float, str, bool)) or obj is None:
        return obj
    if isinstance(obj, (bytes, bytearray)):
        return "0x" + bytes(obj).hex()
    return str(obj)


async def decode_blocks(address, heights, hashes, log, conc=4):
    from async_substrate_interface import AsyncSubstrateInterface

    needles = {address, "0x" + ss58_decode(address).hex()}
    out = {}
    sem = asyncio.Semaphore(conc)
    done = [0]
    t0 = time.time()

    async with AsyncSubstrateInterface(WS, ss58_format=42) as s:

        async def robust(make, what, rec):
            """Run one node query, waiting out the archive node's historical-work budget."""
            wait = 4.0
            for attempt in range(12):
                try:
                    return await make()
                except Exception as ex:
                    text = f"{type(ex).__name__}: {str(ex)[:160]}"
                    limited = any(k in text.lower() for k in ("rate limit", "too many", "budget", "32004"))
                    await asyncio.sleep(wait if limited else 1 + attempt)
                    if limited:
                        wait = min(wait * 1.6, 90)
                    last = text
            rec["errors"].append(f"{what}: {last}")
            return None

        async def one(n):
            h = hashes[n]
            rec = {"block": n, "hash": h, "timestamp_ms": None, "events": [], "extrinsics": [], "errors": []}
            async with sem:
                ts = await robust(lambda: s.query("Timestamp", "Now", block_hash=h), "timestamp", rec)
                if ts is not None:
                    rec["timestamp_ms"] = int(ts.value if hasattr(ts, "value") else ts)
                events = await robust(lambda: s.get_events(block_hash=h), "events", rec) or []
                block = await robust(lambda: s.get_block(block_hash=h), "block", rec)
            signed_idx = set()
            if block:
                for idx, xt in enumerate(block.get("extrinsics") or []):
                    try:
                        v = plain(xt.value if hasattr(xt, "value") else xt)
                    except Exception as ex:
                        rec["errors"].append(f"extrinsic {idx}: {type(ex).__name__}")
                        continue
                    if not isinstance(v, dict):
                        continue
                    signer = v.get("address")
                    if signer == address or contains(v.get("call"), needles):
                        call = v.get("call") or {}
                        rec["extrinsics"].append({
                            "idx": idx, "signer": signer, "hash": v.get("extrinsic_hash"),
                            "call": f"{call.get('call_module')}.{call.get('call_function')}",
                            "args": call.get("call_args"),
                        })
                        if signer == address:
                            signed_idx.add(idx)
            for e in events:
                v = plain(e.value if hasattr(e, "value") else e)
                if not isinstance(v, dict):
                    continue
                name = f"{v.get('module_id')}.{v.get('event_id')}"
                attrs = v.get("attributes")
                xi = v.get("extrinsic_idx")
                mine = contains(attrs, needles)
                by_me = xi in signed_idx and v.get("module_id") in ("Balances", "SubtensorModule", "System", "Proxy", "Multisig", "Utility", "TransactionPayment")
                if mine or by_me:
                    rec["events"].append({"name": name, "extrinsic_idx": xi, "phase": v.get("phase"), "attributes": attrs, "mentions_account": mine})
            out[n] = rec
            done[0] += 1
            if done[0] % 100 == 0:
                log(f"  decoded {done[0]}/{len(heights)} blocks in {time.time()-t0:.0f}s")

        await asyncio.gather(*[one(n) for n in heights])
    return out


def classify(address, rec, before, after):
    """Best-effort explanation of one change block from its decoded events."""
    b = decode_account(before) or {"free": 0, "reserved": 0, "frozen": 0, "nonce": 0}
    a = decode_account(after) or {"free": 0, "reserved": 0, "frozen": 0, "nonce": 0}
    row = {
        "block": rec["block"], "timestamp_ms": rec.get("timestamp_ms"),
        "free_before": b["free"], "free_after": a["free"], "delta_free": a["free"] - b["free"],
        "reserved_after": a["reserved"], "nonce_before": b["nonce"], "nonce_after": a["nonce"],
        "created": before is None, "reaped": after is None,
        "transfers_in": [], "transfers_out": [], "deposits": 0, "withdraws": 0, "fees": 0,
        "stake_events": [], "other_events": [], "calls": [x["call"] for x in rec.get("extrinsics", [])],
    }
    for e in rec.get("events", []):
        name, at = e["name"], e["attributes"]
        if name == "Balances.Transfer" and isinstance(at, dict):
            if at.get("to") == address:
                row["transfers_in"].append({"from": at.get("from"), "amount": int(at.get("amount", 0))})
            if at.get("from") == address:
                row["transfers_out"].append({"to": at.get("to"), "amount": int(at.get("amount", 0))})
        elif name == "Balances.Deposit" and isinstance(at, dict) and at.get("who") == address:
            row["deposits"] += int(at.get("amount", 0))
        elif name == "Balances.Withdraw" and isinstance(at, dict) and at.get("who") == address:
            row["withdraws"] += int(at.get("amount", 0))
        elif name == "TransactionPayment.TransactionFeePaid" and isinstance(at, dict) and at.get("who") == address:
            row["fees"] += int(at.get("actual_fee", at.get("actualFee", 0)) or 0) + int(at.get("tip", 0) or 0)
        elif name.startswith("SubtensorModule."):
            row["stake_events"].append({"name": name, "attributes": at})
        elif name not in ("System.ExtrinsicSuccess",):
            row["other_events"].append({"name": name, "attributes": at})
    tin = sum(t["amount"] for t in row["transfers_in"]); tout = sum(t["amount"] for t in row["transfers_out"])
    row["explained_delta"] = tin - tout + row["deposits"] - row["withdraws"]
    row["unexplained"] = row["delta_free"] - row["explained_delta"]
    kinds = []
    if row["created"]: kinds.append("created")
    if row["transfers_in"]: kinds.append("transfer_in")
    if row["transfers_out"]: kinds.append("transfer_out")
    if any("Stake" in s["name"] for s in row["stake_events"]) or any("stake" in c for c in row["calls"]): kinds.append("stake")
    if not kinds: kinds.append("other")
    row["kind"] = "+".join(kinds)
    return row


def main():
    address, out_dir, pin = sys.argv[1], sys.argv[2], int(sys.argv[3])
    opt = sys.argv[4:]
    grid = int(opt[opt.index("--grid") + 1]) if "--grid" in opt else 20000
    max_changes = int(opt[opt.index("--max-changes") + 1]) if "--max-changes" in opt else 6000
    os.makedirs(out_dir, exist_ok=True)
    logf = open(os.path.join(out_dir, f"{address}.log"), "a")

    def log(msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True); logf.write(line + "\n"); logf.flush()

    t0 = time.time()
    log(f"history {address} pin={pin} grid={grid}")
    state = State(address, cache_path=os.path.join(out_dir, f"{address}.cache.json"), log=log)
    changes, n = find_changes(state, pin, grid, max_changes, log)
    grid_points = sorted(h for h in state.vals if h % grid == 0 or h == pin)
    series = []
    for h in grid_points:
        info = decode_account(state.vals[h])
        series.append({"block": h, "free": info["free"] if info else None, "nonce": info["nonce"] if info else None})
    genesis = decode_account(state.vals[0])
    final = decode_account(state.vals[pin])
    summary = {
        "address": address, "pin_block": pin, "grid": grid, "lookups": state.lookups,
        "genesis_account": genesis, "final_account": final,
        "complete": changes is not None, "change_blocks": n,
        "seconds_bisect": round(time.time() - t0, 1),
    }
    json.dump(series, open(os.path.join(out_dir, f"{address}.series.json"), "w"))
    if changes is None:
        log(f"too many changes (>{max_changes}): {n} at cutoff; summary mode only")
        json.dump(summary, open(os.path.join(out_dir, f"{address}.summary.json"), "w"), indent=1)
        return
    log(f"{len(changes)} change blocks found with {state.lookups} lookups in {time.time()-t0:.0f}s")
    # make sure the block before each change is cached (it is, by construction) and has a hash
    state.fetch([c - 1 for c in changes])
    if "--no-decode" in opt:
        # Events are decoded separately (decode_tmc.py); keep earlier raw/ledger files intact.
        summary["seconds_total"] = round(time.time() - t0, 1)
        json.dump(summary, open(os.path.join(out_dir, f"{address}.summary.json"), "w"), indent=1)
        log("summary (no decode): " + json.dumps(summary))
        return
    else:
        decoded = asyncio.run(decode_blocks(address, changes, state.hashes, log))
    ledger = [classify(address, decoded[c], state.vals[c - 1], state.vals[c]) for c in changes]
    with open(os.path.join(out_dir, f"{address}.raw.jsonl"), "w") as f:
        for c in changes:
            f.write(json.dumps(decoded[c]) + "\n")
    with open(os.path.join(out_dir, f"{address}.ledger.jsonl"), "w") as f:
        for row in ledger:
            f.write(json.dumps(row) + "\n")
    # checks
    running = (genesis or {}).get("free", 0)
    sum_delta = sum(r["delta_free"] for r in ledger)
    summary.update({
        "first_change_block": changes[0] if changes else None,
        "last_change_block": changes[-1] if changes else None,
        "sum_delta_free": sum_delta,
        "reconciles": running + sum_delta == (final or {}).get("free", 0),
        "rows_with_unexplained_delta": sum(1 for r in ledger if r["unexplained"] != 0),
        "rows_with_decode_errors": sum(1 for c in changes if decoded[c].get("errors")),
        "total_transfer_in": sum(t["amount"] for r in ledger for t in r["transfers_in"]),
        "total_transfer_out": sum(t["amount"] for r in ledger for t in r["transfers_out"]),
        "seconds_total": round(time.time() - t0, 1),
    })
    json.dump(summary, open(os.path.join(out_dir, f"{address}.summary.json"), "w"), indent=1)
    log("summary: " + json.dumps(summary))


if __name__ == "__main__":
    main()
