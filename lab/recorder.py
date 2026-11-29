"""Forward recorder: captures EVERY new pump.fun token at launch and its first
N minutes of trades, so the dataset has no survivorship bias.

Sources (all public, read-only, no wallet):
  * PumpPortal websocket  wss://pumpportal.fun/api/data   (create / trade / migration)
  * token metadata URI (IPFS / pump.fun CDN) for social links
  * DexScreener /tokens/v1/solana/{mints}  for the end-of-run outcome snapshot

Output: gzip JSON lines, one record per message, each with `_t` (receive time,
unix ms) and `_k` (kind: create|trade|migrate|meta|dex|info).
"""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import signal
import sys
import time
from pathlib import Path

import aiohttp
import websockets

WS_URL = os.environ.get("PUMPPORTAL_WS", "wss://pumpportal.fun/api/data")
DEX_URL = "https://api.dexscreener.com/tokens/v1/solana/"


def now_ms() -> int:
    return int(time.time() * 1000)


class Sink:
    """Hourly-rotated gzip jsonl writer."""

    def __init__(self, out_dir: Path, run_id: str):
        self.dir = out_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.f = None
        self.hour = None
        self.n = 0

    def write(self, rec: dict) -> None:
        h = time.strftime("%Y%m%dT%H", time.gmtime(rec["_t"] / 1000))
        if h != self.hour:
            self.close()
            self.hour = h
            self.f = gzip.open(self.dir / f"{self.run_id}_{h}.jsonl.gz", "at", compresslevel=6)
        self.f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        self.n += 1

    def close(self) -> None:
        if self.f:
            self.f.close()
            self.f = None


class Recorder:
    def __init__(self, out_dir: Path, minutes: float, track_minutes: float = 30.0,
                 fetch_meta: bool = True, max_tracked: int = 4000):
        self.run_id = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        self.sink = Sink(out_dir, self.run_id)
        self.deadline = time.time() + minutes * 60
        self.track_ms = track_minutes * 60_000
        self.fetch_meta = fetch_meta
        self.max_tracked = max_tracked
        self.tracked: dict[str, int] = {}   # mint -> created_at ms
        self.all_mints: list[str] = []
        self.stats = {"create": 0, "trade": 0, "migrate": 0, "reconnects": 0, "meta_ok": 0, "meta_fail": 0}
        self.ws = None
        self.meta_q: asyncio.Queue = asyncio.Queue()
        self.stop = asyncio.Event()

    # ------------------------------------------------------------------ ws
    async def send(self, obj: dict) -> None:
        if self.ws is not None:
            await self.ws.send(json.dumps(obj))

    async def subscribe(self, mints: list[str]) -> None:
        for i in range(0, len(mints), 100):
            await self.send({"method": "subscribeTokenTrade", "keys": mints[i:i + 100]})

    async def unsubscribe(self, mints: list[str]) -> None:
        for i in range(0, len(mints), 100):
            await self.send({"method": "unsubscribeTokenTrade", "keys": mints[i:i + 100]})

    def handle(self, msg: dict, t: int) -> list[str]:
        """Record one message. Returns mints to subscribe to."""
        if not isinstance(msg, dict):
            return []
        tx = msg.get("txType")
        if tx == "create":
            kind = "create"
        elif tx in ("buy", "sell"):
            kind = "trade"
        elif tx in ("migrate", "migration") or msg.get("method") == "migration":
            kind = "migrate"
        else:
            self.sink.write({"_t": t, "_k": "info", **msg})
            return []
        self.stats[kind] += 1
        self.sink.write({"_t": t, "_k": kind, **msg})
        mint = msg.get("mint")
        if kind == "create" and mint and mint not in self.tracked:
            self.tracked[mint] = t
            self.all_mints.append(mint)
            uri = msg.get("uri")
            if self.fetch_meta and uri:
                self.meta_q.put_nowait((mint, uri))
            return [mint]
        return []

    async def ws_loop(self) -> None:
        backoff = 1
        while not self.stop.is_set():
            try:
                async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=20,
                                              max_size=2 ** 22) as ws:
                    self.ws = ws
                    backoff = 1
                    await self.send({"method": "subscribeNewToken"})
                    await self.send({"method": "subscribeMigration"})
                    if self.tracked:
                        await self.subscribe(list(self.tracked))
                    async for raw in ws:
                        t = now_ms()
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        new = self.handle(msg, t)
                        if new:
                            await self.subscribe(new)
                        if self.stop.is_set():
                            break
            except (OSError, websockets.WebSocketException) as e:
                self.stats["reconnects"] += 1
                self.sink.write({"_t": now_ms(), "_k": "info", "error": repr(e)[:300]})
                print(f"ws error: {e!r}; reconnect in {backoff}s", file=sys.stderr)
            finally:
                self.ws = None
            if not self.stop.is_set():
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    # ------------------------------------------------------------- pruning
    async def prune_loop(self) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(15)
            t = now_ms()
            old = [m for m, c in self.tracked.items() if t - c > self.track_ms]
            if len(self.tracked) - len(old) > self.max_tracked:
                rest = sorted((c, m) for m, c in self.tracked.items() if m not in set(old))
                old += [m for _, m in rest[: len(self.tracked) - len(old) - self.max_tracked]]
            for m in old:
                self.tracked.pop(m, None)
            if old:
                try:
                    await self.unsubscribe(old)
                except websockets.WebSocketException:
                    pass

    # ------------------------------------------------------------ metadata
    async def meta_loop(self, session: aiohttp.ClientSession) -> None:
        async def one(mint: str, uri: str) -> None:
            try:
                async with session.get(uri, timeout=aiohttp.ClientTimeout(total=8)) as r:
                    if r.status != 200:
                        raise ValueError(r.status)
                    j = await r.json(content_type=None)
                rec = {"_t": now_ms(), "_k": "meta", "mint": mint}
                for key in ("twitter", "telegram", "website", "showName", "createdOn"):
                    if key in j:
                        rec[key] = j.get(key)
                rec["desc_len"] = len(str(j.get("description") or ""))
                rec["desc"] = str(j.get("description") or "")[:280]
                self.sink.write(rec)
                self.stats["meta_ok"] += 1
            except Exception:  # noqa: BLE001 - best effort
                self.stats["meta_fail"] += 1

        sem = asyncio.Semaphore(6)

        async def guarded(m, u):
            async with sem:
                await one(m, u)

        tasks = set()
        while not self.stop.is_set() or not self.meta_q.empty():
            try:
                mint, uri = await asyncio.wait_for(self.meta_q.get(), timeout=1)
            except asyncio.TimeoutError:
                continue
            task = asyncio.create_task(guarded(mint, uri))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        if tasks:
            await asyncio.wait(tasks, timeout=20)

    # ------------------------------------------------------------- outcome
    async def dex_snapshot(self, session: aiohttp.ClientSession, label: str) -> None:
        mints = list(self.all_mints)
        for i in range(0, len(mints), 30):
            chunk = mints[i:i + 30]
            for attempt in range(3):
                try:
                    async with session.get(DEX_URL + ",".join(chunk),
                                           timeout=aiohttp.ClientTimeout(total=15)) as r:
                        if r.status == 429:
                            await asyncio.sleep(5)
                            continue
                        data = await r.json(content_type=None)
                    break
                except Exception:  # noqa: BLE001
                    data = None
                    await asyncio.sleep(2)
            t = now_ms()
            for p in data or []:
                base = (p.get("baseToken") or {}).get("address")
                self.sink.write({
                    "_t": t, "_k": "dex", "label": label, "mint": base,
                    "dexId": p.get("dexId"), "pair": p.get("pairAddress"),
                    "priceUsd": p.get("priceUsd"), "priceNative": p.get("priceNative"),
                    "fdv": p.get("fdv"), "marketCap": p.get("marketCap"),
                    "liquidityUsd": (p.get("liquidity") or {}).get("usd"),
                    "volume": p.get("volume"), "txns": p.get("txns"),
                    "pairCreatedAt": p.get("pairCreatedAt"),
                    "socials": [s.get("type") for s in (p.get("info") or {}).get("socials", [])],
                })
            await asyncio.sleep(0.25)  # stay well under 300 req/min

    async def status_loop(self) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(60)
            s = dict(self.stats, tracked=len(self.tracked), rows=self.sink.n)
            print(time.strftime("%H:%M:%S"), json.dumps(s), flush=True)
            self.sink.write({"_t": now_ms(), "_k": "info", "stats": s})

    async def run(self) -> dict:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.stop.set)
            except NotImplementedError:
                pass
        headers = {"User-Agent": "research-recorder/0.1"}
        async with aiohttp.ClientSession(headers=headers) as session:
            tasks = [asyncio.create_task(c) for c in (
                self.ws_loop(), self.prune_loop(), self.meta_loop(session), self.status_loop())]
            while time.time() < self.deadline and not self.stop.is_set():
                await asyncio.sleep(1)
            self.stop.set()
            if self.ws is not None:
                await self.ws.close()
            await asyncio.wait(tasks, timeout=30)
            print("taking DexScreener outcome snapshot for", len(self.all_mints), "mints", flush=True)
            await self.dex_snapshot(session, "end_of_run")
        self.sink.close()
        return dict(self.stats, mints=len(self.all_mints), rows=self.sink.n, run_id=self.run_id)


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--track-minutes", type=float, default=30)
    ap.add_argument("--out", default="data/raw")
    ap.add_argument("--no-meta", action="store_true")
    a = ap.parse_args()
    rec = Recorder(Path(a.out), a.minutes, a.track_minutes, fetch_meta=not a.no_meta)
    print(json.dumps(asyncio.run(rec.run())))


if __name__ == "__main__":
    main()
