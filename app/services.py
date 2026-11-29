"""Background services of the desktop app, all in one asyncio loop:
  * pump.fun recorder (+ live engine attached to its sink)
  * launchpad recorder
  * nightly walk-forward retrain (subprocess, so the UI stays responsive)
Recorders restart in fresh 6-hour segments so files stay small and a crash
loses at most one segment.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from lab.pools import PoolRecorder
from lab.recorder import Recorder

from .live import LiveEngine, load_rules
from .store import Store, data_dir, load_settings

SEGMENT_MIN = 360


class Services:
    def __init__(self):
        self.home = data_dir()
        self.raw = self.home / "data" / "raw"
        self.raw_pools = self.home / "data" / "raw_pools"
        self.reports = self.home / "reports"
        self.store = Store()
        self.settings = load_settings()
        self.engine = LiveEngine(self.store, self.settings, load_rules(self.reports / "rules_pumpfun.json"))
        self.rec: Recorder | None = None
        self.pools: PoolRecorder | None = None
        self.tasks: list[asyncio.Task] = []
        self.retrain = {"running": False, "last": None, "last_rc": None}
        self.started = time.time()

    def apply_settings(self, s: dict) -> None:
        self.settings.update(s)
        self.engine.s = self.settings
        self.engine.set_rules(load_rules(self.reports / "rules_pumpfun.json"))

    def _env(self) -> None:
        os.environ["PUMPPORTAL_API_KEY"] = self.settings.get("pumpportal_api_key", "")
        os.environ["SOLANA_RPC"] = self.settings.get("solana_rpc", "")

    async def pump_loop(self) -> None:
        while True:
            if not self.settings.get("record_pumpfun", True):
                await asyncio.sleep(10)
                continue
            self._env()
            self.rec = Recorder(self.raw, SEGMENT_MIN, 30, extra_minutes=10)
            self.rec.install_signals = False
            self.rec.sink.listeners.append(self.engine.on_record)
            self.store.log(f"pump.fun kaydı başladı (işlem kaynağı: {self.rec.mode})")
            try:
                await self.rec.run()
            except Exception as e:  # noqa: BLE001
                self.store.log(f"pump.fun kaydı hata: {e!r}", "error")
                await asyncio.sleep(10)

    async def pools_loop(self) -> None:
        while True:
            if not self.settings.get("record_launchpads", True):
                await asyncio.sleep(10)
                continue
            self.pools = PoolRecorder(self.raw_pools, SEGMENT_MIN, 30)
            self.store.log("platform kaydı başladı (Meteora, PumpSwap, LaunchLab ...)")
            try:
                await self.pools.run()
            except Exception as e:  # noqa: BLE001
                self.store.log(f"platform kaydı hata: {e!r}", "error")
                await asyncio.sleep(10)

    async def tick_loop(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                self.engine.tick()
            except Exception as e:  # noqa: BLE001
                self.store.log(f"motor hata: {e!r}", "error")

    async def retrain_loop(self) -> None:
        last_day = None
        while True:
            await asyncio.sleep(30)
            now = dt.datetime.now()
            if now.hour == int(self.settings.get("retrain_hour", 4)) and last_day != now.date():
                last_day = now.date()
                await self.run_retrain()

    async def run_retrain(self) -> int:
        if self.retrain["running"]:
            return -1
        self.retrain["running"] = True
        self.store.log("gece eğitimi başladı (walk-forward + plasebo)")
        root = Path(__file__).resolve().parent.parent
        head = [sys.executable, "--daily"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "lab.daily"]
        cmd = [*head, "--raw", str(self.raw), "--raw-pools", str(self.raw_pools),
               "--out", str(self.reports / "daily")]
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(root if root.exists() else self.home),
                                                    stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, **kw)
        out, _ = await proc.communicate()
        (self.reports).mkdir(parents=True, exist_ok=True)
        (self.reports / "last_retrain.log").write_bytes(out or b"")
        self.retrain.update(running=False, last=time.time(), last_rc=proc.returncode)
        self.engine.set_rules(load_rules(self.reports / "rules_pumpfun.json"))
        self.store.log(f"gece eğitimi bitti (kod {proc.returncode}); kalıcı kural: {len(self.engine.rules)}")
        return proc.returncode

    async def demo_loop(self, path: str) -> None:
        """Developer aid: replay a recorded/synthetic file into the engine (TRADEOFFICE_DEMO=file)."""
        from lab.dataset import iter_raw
        recs = sorted(iter_raw([path]), key=lambda r: r["_t"])
        shift = int(time.time() * 1000) - recs[-1]["_t"] - 1000
        for i, r in enumerate(recs):
            r["_t"] += shift
            self.engine.on_record(r)
            if i % 2000 == 0:
                await asyncio.sleep(0)
        self.store.log(f"demo verisi yüklendi: {len(recs)} kayıt")

    def start(self) -> None:
        demo = os.environ.get("TRADEOFFICE_DEMO")
        loops = (self.demo_loop(demo), self.tick_loop()) if demo else \
            (self.pump_loop(), self.pools_loop(), self.tick_loop(), self.retrain_loop())
        self.tasks = [asyncio.create_task(c) for c in loops]

    async def stop(self) -> None:
        for r in (self.rec, self.pools):
            if r is not None and hasattr(r, "stop"):
                r.stop.set()
        for t in self.tasks:
            t.cancel()

    def status(self) -> dict:
        def size(p: Path) -> int:
            return sum(f.stat().st_size for f in p.glob("*.gz")) if p.exists() else 0
        du = shutil.disk_usage(self.home)
        rec = self.rec
        return {
            "uptime_s": round(time.time() - self.started),
            "home": str(self.home),
            "pump": None if rec is None else {**rec.stats, "mode": rec.mode, "tracked": len(rec.tracked),
                                              "backlog": len(rec.gheap) + rec.enrich_q.qsize(),
                                              "enrich_done": rec.enrich_done, "rows": rec.sink.n},
            "pools": None if self.pools is None else self.pools.stats,
            "engine": self.engine.counts | {"open": len(self.engine.positions), "rules": len(self.engine.rules),
                                            "smart_wallets": len(self.engine.smart), "bots": len(self.engine.bots)},
            "data_mb": round((size(self.raw) + size(self.raw_pools)) / 1e6, 1),
            "disk_free_gb": round(du.free / 1e9, 1),
            "retrain": self.retrain,
        }
