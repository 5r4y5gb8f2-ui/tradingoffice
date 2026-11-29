"""Fetch pump.fun bonding-curve trades straight from Solana RPC (no API key).

PumpPortal's free feed now only streams token *creations*; per-token trade
streams need a funded API key. Instead, after a token's tracking window closes
we read every transaction on its bonding-curve account and decode the
program's TradeEvent. This is ground truth (on-chain) and also works for
backfills.

RPC endpoint: env SOLANA_RPC (default public mainnet-beta, ~4 getTransaction/s).
A free Helius/QuickNode/Triton URL can be supplied as a GitHub secret.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import struct
import time

import aiohttp

RPC_URL = os.environ.get("SOLANA_RPC") or "https://api.mainnet-beta.solana.com"
PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
TRADE_DISC = hashlib.sha256(b"event:TradeEvent").digest()[:8]
EVENT_IX_TAG = bytes.fromhex("e445a52e51cb9a1d")  # anchor emit_cpi prefix

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_IDX = {c: i for i, c in enumerate(_B58)}


def b58encode(b: bytes) -> str:
    n = int.from_bytes(b, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    pad = len(b) - len(b.lstrip(b"\0"))
    return "1" * pad + out


def b58decode(s: str) -> bytes:
    n = 0
    for c in s:
        n = n * 58 + _B58_IDX[c]
    full = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\0" * pad + full


def decode_trade_event(data: bytes) -> dict | None:
    """data starts with the 8-byte TradeEvent discriminator."""
    if not data.startswith(TRADE_DISC) or len(data) < 8 + 32 + 8 + 8 + 1 + 32 + 8 + 8 + 8:
        return None
    o = 8
    mint = b58encode(data[o:o + 32]); o += 32
    sol, tok = struct.unpack_from("<QQ", data, o); o += 16
    is_buy = data[o] == 1; o += 1
    user = b58encode(data[o:o + 32]); o += 32
    ts, vsol, vtok = struct.unpack_from("<qQQ", data, o)
    return {"mint": mint, "solAmount": sol / 1e9, "tokenAmount": tok / 1e6, "isBuy": is_buy,
            "user": user, "timestamp": ts, "vSol": vsol / 1e9, "vTok": vtok / 1e6}


def events_from_tx(tx: dict) -> list[dict]:
    meta = (tx or {}).get("meta") or {}
    if meta.get("err") is not None:
        return []
    out = []
    for line in meta.get("logMessages") or []:
        if line.startswith("Program data: "):
            try:
                ev = decode_trade_event(base64.b64decode(line[14:]))
            except ValueError:
                ev = None
            if ev:
                out.append(ev)
    if out:
        return out
    for group in meta.get("innerInstructions") or []:
        for ix in group.get("instructions") or []:
            d = ix.get("data")
            if not d:
                continue
            try:
                raw = b58decode(d)
            except KeyError:
                continue
            if raw.startswith(EVENT_IX_TAG):
                ev = decode_trade_event(raw[8:])
                if ev:
                    out.append(ev)
    return out


class Rpc:
    def __init__(self, session: aiohttp.ClientSession, url: str = RPC_URL, rps: float = 3.5):
        self.s, self.url, self.min_gap = session, url, 1.0 / rps
        self.lock = asyncio.Lock()
        self.last = 0.0
        self.calls = 0
        self.errors = 0
        self.deadline = float("inf")   # unix time; after it every call returns None at once

    async def call(self, method: str, params: list, retries: int = 6):
        for attempt in range(retries):
            if time.time() > self.deadline:
                return None
            async with self.lock:
                wait = self.last + self.min_gap - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                self.last = time.monotonic()
            try:
                async with self.s.post(self.url, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                       "params": params},
                                       timeout=aiohttp.ClientTimeout(total=20)) as r:
                    self.calls += 1
                    if r.status == 429 or r.status >= 500:
                        raise RuntimeError(f"http {r.status}")
                    j = await r.json(content_type=None)
                if "error" in j:
                    raise RuntimeError(str(j["error"])[:200])
                return j.get("result")
            except Exception:  # noqa: BLE001
                self.errors += 1
                await asyncio.sleep(min(30, 1.5 * 2 ** attempt))
        return None

    async def signatures(self, address: str, max_sigs: int = 3000) -> list[dict]:
        """All signatures for address, oldest first (capped)."""
        sigs, before = [], None
        while len(sigs) < max_sigs:
            opts = {"limit": 1000}
            if before:
                opts["before"] = before
            res = await self.call("getSignaturesForAddress", [address, opts])
            if not res:
                break
            sigs += res
            if len(res) < 1000:
                break
            before = res[-1]["signature"]
        sigs.reverse()
        return sigs

    async def trades(self, mint: str, bonding_curve: str, until_ts: int | None = None,
                     max_tx: int = 1500) -> tuple[list[dict], dict]:
        """Decoded trades for mint, oldest first, up to unix time until_ts."""
        sigs = await self.signatures(bonding_curve)
        info = {"n_sigs": len(sigs), "truncated": False, "create_block_time": None}
        if sigs:
            info["create_block_time"] = sigs[0].get("blockTime")
        ok = [s for s in sigs if s.get("err") is None and
              (until_ts is None or (s.get("blockTime") or 0) <= until_ts)]
        if len(ok) > max_tx:
            # dense head (features) + evenly spaced tail (price path only; reserves are in every event)
            head = max_tx * 2 // 3
            rest = ok[head:]
            step = max(1, len(rest) // (max_tx - head))
            ok, info["truncated"] = ok[:head] + rest[::step] + rest[-1:], True
            info["dense_until"] = ok[head - 1].get("blockTime")
        out = []
        for s in ok:
            if time.time() > self.deadline:
                info["incomplete"] = True
                break
            tx = await self.call("getTransaction", [s["signature"], {
                "encoding": "json", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
            for i, ev in enumerate(events_from_tx(tx)):
                if ev["mint"] != mint:
                    continue
                ev["slot"] = s.get("slot")
                ev["sig"] = s["signature"]
                ev["ix"] = i
                out.append(ev)
        return out, info
