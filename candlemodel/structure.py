"""Piyasa yapisi: swing high/low ve yapi kirilimi (BOS) ile trend.

Sadece high/low/close kullanilir. Ileriye bakma (look-ahead) yoktur:
bir swing, sagindaki k mum kapandiktan sonra "bilinir" kabul edilir.
"""
from __future__ import annotations

import numpy as np


def swings(h: np.ndarray, l: np.ndarray, k: int):
    """Swing high/low tespiti. Donen: (is_sh, is_sl) - swing'in OLUSTUGU mum indeksinde True.

    Swing i, ancak i+k numarali mum kapandiginda onaylanir.
    """
    n = len(h)
    is_sh = np.zeros(n, bool)
    is_sl = np.zeros(n, bool)
    for i in range(k, n - k):
        hl, hr = h[i - k:i], h[i + 1:i + k + 1]
        if h[i] > hl.max() and h[i] >= hr.max():
            is_sh[i] = True
        ll, lr = l[i - k:i], l[i + 1:i + k + 1]
        if l[i] < ll.min() and l[i] <= lr.min():
            is_sl[i] = True
    return is_sh, is_sl


def bos_trend(h: np.ndarray, l: np.ndarray, c: np.ndarray, k: int = 2):
    """Yapi kirilimi trendi (her mumun KAPANISINDA bilinen durum).

    +1 yukselen trend : kapanis son onayli swing high'in ustune cikti (ve o zamandan beri
                        son swing low asagi kirilmadi)
    -1 dusen trend    : kapanis son onayli swing low'un altina indi
     0                : henuz belirlenmedi

    Ayrica her mum icin bilinen son swing high / swing low seviyelerini dondurur.
    """
    n = len(c)
    is_sh, is_sl = swings(h, l, k)
    trend = np.zeros(n, np.int8)
    last_sh = np.full(n, np.nan)
    last_sl = np.full(n, np.nan)
    sh = sl = np.nan
    state = 0
    for j in range(n):
        i = j - k  # j kapandiginda onaylanan swing adayi
        if i >= 0:
            if is_sh[i]:
                sh = h[i]
            if is_sl[i]:
                sl = l[i]
        if not np.isnan(sh) and c[j] > sh:
            state = 1
        elif not np.isnan(sl) and c[j] < sl:
            state = -1
        trend[j] = state
        last_sh[j], last_sl[j] = sh, sl
    return trend, last_sh, last_sl


def align_htf(ltf_close_ns: np.ndarray, htf_close_ns: np.ndarray, htf_values: np.ndarray):
    """Her kucuk TF mumu icin, o mumun kapanisinda KAPANMIS olan son buyuk TF mumunun degeri."""
    idx = np.searchsorted(htf_close_ns, ltf_close_ns, side="right") - 1
    out = np.zeros(len(ltf_close_ns), dtype=htf_values.dtype)
    ok = idx >= 0
    out[ok] = htf_values[idx[ok]]
    return out, idx
