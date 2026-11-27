"""Mum seviyesi hipotezleri: "Fiyat su mumun su seviyesine temas edince %0.5 dondu."

Adimlar
  1) H1, H4, D1'deki her mumun HIGH / LOW / ACILIS / KAPANIS seviyesi hafizaya alinir.
  2) Fiyat o seviyeden en az `away_pct` uzaklastiktan sonra seviyeye ILK geri donusu = "temas".
     Alttan gelirse DIRENC testi (dusus beklenir), ustten gelirse DESTEK testi (yukselis beklenir).
  3) Temas sonrasi (1 dakikalik veriyle): fiyat seviyeyi `break_pct` kirmadan `target_pct` donerse BASARILI.
  4) Her temas, referans mumun ozellikleriyle (TF, mum tipi, seviye, buyukluk, swing mi, yas) kaydedilir.
  5) Ayni ozellik grubundaki tum temaslar = bir HIPOTEZ. Basari orani 2023-24 ve 2025-26'da ayri olculur.
  6) Her buyuk donus (ZigZag) icin, donus fiyatindaki taze mum seviyeleri "sebep adayi" olarak listelenir.

Sadece OHLC kullanilir.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import ns, resample
from .patterns import CANDLE_NAMES, candle_class, rolling_avg_range
from .structure import swings

REF_TFS = ["H1", "H4", "D1"]
LEVELS = {"H": "HIGH (tepe)", "L": "LOW (dip)", "O": "ACILIS", "C": "KAPANIS"}
SIZE_NAMES = {0: "kucuk", 1: "normal", 2: "buyuk"}
AGE_BINS = [0, 5, 20, 100, 10**9]
AGE_NAMES = ["1-5 mum once", "6-20 mum once", "21-100 mum once", "100+ mum once"]
NS_DAY = 86_400 * 10**9


def _first(mask):
    if mask.size == 0:
        return -1
    i = int(mask.argmax())
    return i if mask[i] else -1


def collect_touches(m1: pd.DataFrame, away_pct=0.15, target_pct=0.5, break_pct=0.2,
                    max_wait_days=60, max_react_days=5):
    m15 = resample(m1, "M15")
    t15 = ns(m15.index)
    h15, l15 = m15["h"].to_numpy(), m15["l"].to_numpy()
    m1t = ns(m1.index)
    m1h, m1l = m1["h"].to_numpy(), m1["l"].to_numpy()
    wait = max_wait_days * NS_DAY
    react = max_react_days * NS_DAY
    rows = []
    for tf in REF_TFS:
        b = resample(m1, tf)
        o, h, l, c = (b[x].to_numpy() for x in "ohlc")
        close_ns = ns(b["close_time"])
        cls = candle_class(o, h, l, c)
        avg = rolling_avg_range(h, l)
        rel = (h - l) / np.where(np.isnan(avg), np.nan, avg)
        size = np.where(rel < 0.7, 0, np.where(rel < 1.4, 1, 2))
        is_sh, is_sl = swings(h, l, 2)
        for j in range(20, len(c)):
            s = int(np.searchsorted(t15, close_ns[j], "left"))
            e = int(np.searchsorted(t15, close_ns[j] + wait, "left"))
            if e - s < 3:
                continue
            for lv_name, L in (("H", h[j]), ("L", l[j]), ("O", o[j]), ("C", c[j])):
                d = L * away_pct / 100
                hh, ll = h15[s:e], l15[s:e]
                a = _first((ll <= L - d) | (hh >= L + d))
                if a < 0:
                    continue
                if ll[a] <= L <= hh[a]:
                    continue  # uzaklasma mumu seviyeyi de kesti: belirsiz
                side = 1 if hh[a] < L else -1  # +1: fiyat altta -> direnc testi; -1: ustte -> destek testi
                tt = _first((ll[a + 1:] <= L) & (hh[a + 1:] >= L))
                if tt < 0:
                    continue
                ti = s + a + 1 + tt
                # dakikalik: temasin tam dakikasi ve sonrasi
                ms = int(np.searchsorted(m1t, t15[ti], "left"))
                me = int(np.searchsorted(m1t, t15[ti] + react, "left"))
                if side == 1:
                    k0 = _first(m1h[ms:me] >= L)
                else:
                    k0 = _first(m1l[ms:me] <= L)
                if k0 < 0:
                    continue
                k0 += ms
                tgt = L * (1 - side * target_pct / 100)
                brk = L * (1 + side * break_pct / 100)
                hs, ls = m1h[k0:me], m1l[k0:me]
                if side == 1:
                    win_i, fail_i = _first(ls <= tgt), _first(hs >= brk)
                    fav = (L - np.minimum.accumulate(ls)) / L * 100
                else:
                    win_i, fail_i = _first(hs >= tgt), _first(ls <= brk)
                    fav = (np.maximum.accumulate(hs) - L) / L * 100
                if win_i >= 0 and (fail_i < 0 or win_i < fail_i):
                    res = 1
                elif fail_i >= 0:
                    res = 0
                else:
                    res = -1  # suresi doldu
                stop_at = fail_i if fail_i >= 0 else len(fav) - 1
                mfe = float(fav[stop_at]) if len(fav) else 0.0
                age = int(np.searchsorted(close_ns, t15[ti], "right") - 1 - j)
                swing = bool(is_sh[j]) if lv_name == "H" else bool(is_sl[j]) if lv_name == "L" else False
                rows.append((tf, j, int(close_ns[j]), lv_name, float(L), int(cls[j]),
                             int(size[j]) if not np.isnan(rel[j]) else 1, swing, side,
                             int(m1t[k0]), age, res, round(mfe, 3)))
    cols = ["tf", "ref_bar", "ref_close_ns", "level", "price", "cls", "size", "swing", "side",
            "touch_ns", "age_bars", "result", "mfe_pct"]
    t = pd.DataFrame(rows, columns=cols)
    t["touch_time"] = pd.to_datetime(t["touch_ns"])
    t["ref_time"] = pd.to_datetime(t["ref_close_ns"])
    t["age_b"] = pd.cut(t["age_bars"], AGE_BINS, labels=AGE_NAMES, right=True, include_lowest=True)
    return t


def describe(row) -> str:
    side = "ALTTAN geldiginde (direnc)" if row["side"] == 1 else "USTTEN geldiginde (destek)"
    sw = ", swing " + ("tepesi" if row["level"] == "H" else "dibi") if row.get("swing") else ""
    sz = SIZE_NAMES[int(row["size"])] + " " if "size" in row else ""
    cl = f"'{CANDLE_NAMES[int(row['cls'])]}' " if "cls" in row else ""
    lv = f"{LEVELS[row['level']]} seviyesine" if "level" in row else "seviyesine"
    return f"{row['tf']} {sz}{cl}mumunun {lv}{sw}, fiyat {side}"


def hypotheses(t: pd.DataFrame, split="2025-01-01", min_n=40, keys=("tf", "cls", "level", "size", "swing", "side")):
    t = t[t["result"] >= 0].copy()  # suresi dolanlar haric
    t["donem"] = np.where(t["touch_time"] < pd.Timestamp(split), "A", "B")
    keys = list(keys)
    g = t.groupby(keys)
    out = g.agg(test=("result", "size"), basari_pct=("result", "mean"), ort_tepki_pct=("mfe_pct", "mean")).reset_index()
    per = t.pivot_table(index=keys, columns="donem", values="result", aggfunc=["mean", "size"])
    per.columns = [f"{a}_{b}" for a, b in per.columns]
    out = out.merge(per.reset_index(), on=keys, how="left")
    out = out[(out["test"] >= min_n)]
    out["basari_pct"] = (out["basari_pct"] * 100).round(1)
    out["A_2023_24_pct"] = (out["mean_A"] * 100).round(1)
    out["B_2025_26_pct"] = (out["mean_B"] * 100).round(1)
    out["n_A"], out["n_B"] = out["size_A"], out["size_B"]
    out["ort_tepki_pct"] = out["ort_tepki_pct"].round(3)
    out["hipotez"] = [describe(r) for r in out.to_dict("records")]
    base = t["result"].mean() * 100
    out["fark_vs_ortalama"] = (out["basari_pct"] - base).round(1)
    out["tutarli"] = (out["A_2023_24_pct"] > base) & (out["B_2025_26_pct"] > base)
    return out.drop(columns=[c for c in out.columns if c.startswith(("mean_", "size_"))]), base


def explain_reversals(ev: pd.DataFrame, touches: pd.DataFrame, tol_pct=0.05, window_h=6) -> pd.DataFrame:
    """Her buyuk donus icin, donus fiyatinda temas edilen taze mum seviyeleri (sebep adaylari)."""
    tt = touches.sort_values("touch_ns")
    tns = tt["touch_ns"].to_numpy()
    out = []
    for r in ev.itertuples():
        t = pd.Timestamp(r.time).value
        side = 1 if r.kind == 1 else -1  # tepe -> direnc temasi
        a = np.searchsorted(tns, t - window_h * 3600 * 10**9, "left")
        b = np.searchsorted(tns, t + 60 * 10**9, "right")
        cand = tt.iloc[a:b]
        cand = cand[(cand["side"] == side) & ((cand["price"] - r.price).abs() / r.price * 100 <= tol_pct)]
        texts = [f"{describe(c)} ({pd.Timestamp(c['ref_time']):%Y-%m-%d %H:%M} mumu)" for c in cand.to_dict("records")]
        out.append(dict(time=r.time, type=r.type, price=r.price, hareket_pct=r.sonraki_hareket_pct,
                        sebep_sayisi=len(texts), mum_sebepleri=" | ".join(texts) if texts else "-"))
    return pd.DataFrame(out)
