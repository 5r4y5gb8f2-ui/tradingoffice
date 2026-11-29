"""GeckoTerminal public API (no key): recent trades of a pool.

Used as the default trade source because public Solana RPC is far too slow
from CI runners. Limits: ~30 calls/min, a trades call returns at most the
latest 300 trades, so each token is polled several times during its window.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime

import aiohttp

BASE = "https://api.geckoterminal.com/api/v2/networks/solana"


def iso_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


class Gecko:
    def __init__(self, session: aiohttp.ClientSession, rpm: float = 26):
        self.s = session
        self.gap = 60.0 / rpm
        self.last = 0.0
        self.lock = asyncio.Lock()
        self.calls = 0
        self.errors = 0
        self.deadline = float("inf")

    async def get(self, path: str, params: dict | None = None, retries: int = 4):
        for attempt in range(retries):
            if time.time() > self.deadline:
                return None
            async with self.lock:
                w = self.last + self.gap - time.monotonic()
                if w > 0:
                    await asyncio.sleep(w)
                self.last = time.monotonic()
            try:
                async with self.s.get(BASE + path, params=params, headers={"Accept": "application/json"},
                                      timeout=aiohttp.ClientTimeout(total=20)) as r:
                    self.calls += 1
                    if r.status == 404:
                        return {"data": []}   # pool not indexed (yet)
                    if r.status == 429 or r.status >= 500:
                        raise RuntimeError(f"http {r.status}")
                    return await r.json(content_type=None)
            except Exception:  # noqa: BLE001
                self.errors += 1
                await asyncio.sleep(min(30, 3 * 2 ** attempt))
        return None

    async def trades(self, pool: str) -> list[dict] | None:
        j = await self.get(f"/pools/{pool}/trades")
        if j is None:
            return None
        out = []
        for d in j.get("data") or []:
            a = d.get("attributes") or {}
            out.append({
                "tx": a.get("tx_hash"), "block": a.get("block_number"), "ts": a.get("block_timestamp"),
                "kind": a.get("kind"), "trader": a.get("tx_from_address"),
                "from_amt": a.get("from_token_amount"), "to_amt": a.get("to_token_amount"),
                "from_token": a.get("from_token_address"), "to_token": a.get("to_token_address"),
                "usd": a.get("volume_in_usd"),
                "p_from_usd": a.get("price_from_in_usd"), "p_to_usd": a.get("price_to_in_usd"),
            })
        return out
