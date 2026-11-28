"""Kurulum (setup) tipleri. Hepsi sadece OHLC kullanir; giris LIMIT emir, SL/TP mum high/low seviyelerinden.

Her kurulum (t, yon, giris, sl, tp, gecerlilik_mum) uretir. t = sinyal mumunun indeksi
(emir o mumun KAPANISINDA verilir).

  candle  : sinyal mumunun icine geri cekilme. Giris = high - oran*range (long), SL = son N mumun en dusugu.
  fib     : kucuk TF'de son itki bacagi (swing low -> swing high) onaylaninca, bacagin `fib` oraninda
            geri cekilmesine limit. SL = bacagin dibi (swing low) altina. TP = RR ile.
  breakout: kapanis son N mumun en yuksegini kirinca, kirilan seviyeye (retest) limit.
            SL = kirilim mumunun / son mumlarin dibi.
"""
from __future__ import annotations

import numpy as np

from .structure import swings


def _sl_tp(d, entry, sl, rr):
    risk = (entry - sl) * d
    return entry + d * rr * risk


def setup_candle(o, h, l, c, htr, ltr, avg_r, p, spread, buf, allowed):
    nb = p.sl_bars
    for t in range(max(25, nb), len(c)):
        for d in allowed(t):
            rng = h[t] - l[t]
            if rng <= 0:
                continue
            if d == 1:
                entry = h[t] - p.entry_retrace * rng
                sl = l[t - nb + 1:t + 1].min() - buf
                if entry > c[t] - spread:
                    continue
            else:
                entry = l[t] + p.entry_retrace * rng
                sl = h[t - nb + 1:t + 1].max() + buf + spread
                if entry < c[t]:
                    continue
            yield t, d, entry, sl, _sl_tp(d, entry, sl, p.rr), p.expiry_bars


def setup_fib(o, h, l, c, htr, ltr, avg_r, p, spread, buf, allowed):
    k = p.swing_k
    is_sh, is_sl = swings(h, l, k)
    last_sl_i = last_sh_i = -1
    for t in range(25, len(c)):
        i = t - k  # t kapanisinda onaylanan swing
        new_sh = i >= 0 and is_sh[i]
        new_sl = i >= 0 and is_sl[i]
        if new_sh:
            if last_sl_i >= 0 and 1 in allowed(t):
                lo, hi = l[last_sl_i], h[i]
                leg = hi - lo
                entry = hi - p.fib * leg
                sl = lo - buf
                # leg sonrasi fiyat zaten giris seviyesine inmisse limit gecersiz (piyasa ustunde)
                if leg > 0 and l[i + 1:t + 1].min() > entry + spread and c[t] - spread > entry:
                    yield t, 1, entry, sl, _sl_tp(1, entry, sl, p.rr), p.fib_expiry_bars
            last_sh_i = i
        if new_sl:
            if last_sh_i >= 0 and -1 in allowed(t):
                hi, lo = h[last_sh_i], l[i]
                leg = hi - lo
                entry = lo + p.fib * leg
                sl = hi + buf + spread
                if leg > 0 and h[i + 1:t + 1].max() < entry and c[t] < entry:
                    yield t, -1, entry, sl, _sl_tp(-1, entry, sl, p.rr), p.fib_expiry_bars
            last_sl_i = i


def setup_breakout(o, h, l, c, htr, ltr, avg_r, p, spread, buf, allowed):
    N, nb = p.breakout_n, p.sl_bars
    for t in range(max(25, N + 1), len(c)):
        prev_hi = h[t - N:t].max()
        prev_lo = l[t - N:t].min()
        dirs = allowed(t)
        if 1 in dirs and c[t] > prev_hi and c[t - 1] <= prev_hi:
            entry = prev_hi + spread
            sl = l[t - nb + 1:t + 1].min() - buf
            if entry < c[t] - spread and entry > sl:
                yield t, 1, entry, sl, _sl_tp(1, entry, sl, p.rr), p.fib_expiry_bars
        if -1 in dirs and c[t] < prev_lo and c[t - 1] >= prev_lo:
            entry = prev_lo
            sl = h[t - nb + 1:t + 1].max() + buf + spread
            if entry > c[t] and entry < sl:
                yield t, -1, entry, sl, _sl_tp(-1, entry, sl, p.rr), p.fib_expiry_bars


SETUPS = {"candle": setup_candle, "fib": setup_fib, "breakout": setup_breakout}
