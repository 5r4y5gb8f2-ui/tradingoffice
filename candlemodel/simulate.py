"""Limit emrin 1 dakikalik (M1) veri uzerinde gercekci simulasyonu.

histdata fiyatlari BID'dir. ASK = BID + spread.
  Long : BUY LIMIT  ASK <= giris olunca dolar.  SL/TP satis -> BID ile kontrol.
  Short: SELL LIMIT BID >= giris olunca dolar.  SL/TP alis  -> ASK ile kontrol.
Muhafazakar kurallar:
  * Emir dolmadan once fiyat TP'ye ulasirsa emir iptal edilir (hareket kacirildi).
  * Dolum dakikasinda SL'e de degildiyse SL sayilir; TP dolum dakikasinda sayilmaz.
  * Ayni dakikada hem SL hem TP'ye degildiyse SL sayilir.
  * Bosluklu (gap) acilislarda stop, acilis fiyatindan (daha kotu) kapanir.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

FILLED, UNFILLED, CANCELLED = 1, 0, -1
EXIT_NAMES = {0: "-", 1: "TP", 2: "SL", 3: "SURE"}


@dataclass
class M1:
    t: np.ndarray  # int64 ns (dakika acilisi)
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray

    @classmethod
    def from_df(cls, df):
        return cls(np.asarray(df.index.astype("datetime64[ns]").asi8), df["o"].to_numpy(), df["h"].to_numpy(),
                   df["l"].to_numpy(), df["c"].to_numpy())


def _first(mask: np.ndarray) -> int:
    """Ilk True indeksi, yoksa -1."""
    if mask.size == 0:
        return -1
    i = int(mask.argmax())
    return i if mask[i] else -1


def simulate_order(m: M1, start_ns: int, expiry_ns: int, hold_ns: int, direction: int,
                   entry: float, sl: float, tp: float, spread: float, comm: float):
    """Tek bir limit emri simule eder.

    Donen: (durum, R, dolum_ns, bitis_ns, cikis_tipi, dolum_fiyati, cikis_fiyati)
    bitis_ns = emir iptal/sure dolumu ya da pozisyon kapanis zamani.
    """
    s = int(np.searchsorted(m.t, start_ns, side="left"))
    e = int(np.searchsorted(m.t, expiry_ns, side="left"))
    if s >= len(m.t):
        return UNFILLED, 0.0, 0, int(expiry_ns), 0, np.nan, np.nan
    H, L, O, C = m.h, m.l, m.o, m.c
    if direction == 1:
        f = _first(L[s:e] <= entry - spread)
        q = _first(H[s:e] >= tp)
    else:
        f = _first(H[s:e] >= entry)
        q = _first(L[s:e] + spread <= tp)
    if f < 0:
        if q >= 0:
            return CANCELLED, 0.0, 0, int(m.t[s + q]), 0, np.nan, np.nan
        return UNFILLED, 0.0, 0, int(expiry_ns), 0, np.nan, np.nan
    if 0 <= q < f:
        return CANCELLED, 0.0, 0, int(m.t[s + q]), 0, np.nan, np.nan

    fi = s + f
    if direction == 1:
        fill = min(entry, O[fi] + spread) if f > 0 else entry
    else:
        fill = max(entry, O[fi]) if f > 0 else entry
    fill_ns = int(m.t[fi])
    he = int(np.searchsorted(m.t, fill_ns + hold_ns, side="left"))
    he = max(he, fi + 1)
    if direction == 1:
        a = _first(L[fi:he] <= sl)
        b = _first(H[fi + 1:he] >= tp)
    else:
        a = _first(H[fi:he] + spread >= sl)
        b = _first(L[fi + 1:he] + spread <= tp)
    b = b + 1 if b >= 0 else -1  # fi tabanli indekse cevir

    if a >= 0 and (b < 0 or a <= b):
        ai = fi + a
        if direction == 1:
            ex = min(sl, O[ai]) if a > 0 else sl
        else:
            ex = max(sl, O[ai] + spread) if a > 0 else sl
        kind, xi = 2, ai
    elif b >= 0:
        bi = fi + b
        ex = max(tp, O[bi]) if direction == 1 else min(tp, O[bi] + spread)
        kind, xi = 1, bi
    else:
        xi = he - 1
        ex = C[xi] if direction == 1 else C[xi] + spread
        kind = 3
    risk = abs(entry - sl) + comm
    pnl = (ex - fill) * direction - comm
    return FILLED, pnl / risk, fill_ns, int(m.t[xi]) + 60_000_000_000, kind, fill, ex
