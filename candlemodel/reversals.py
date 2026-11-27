"""Buyuk donus analizi: fiyat neden o seviyeden dondu? (sadece mumlar)

1) M15'te ZigZag ile, ardindan en az `threshold` % ters hareket gelen tum dip/tepeler bulunur.
2) Her donus icin M5, M15, H1, H4, D1 (+W1 seviyeleri) uzerinde mum/seviye ozellikleri kaydedilir:
     lvl_*  : donusten ONCE bilinen seviyeler (eski swing dip/tepe, onceki gun/hafta high-low, fib)
     bar_*  : donus mumunun yapisi (o mum KAPANINCA bilinir)
     conf_* : donusten SONRAKI mumun onayi (bir mum gecikmeli bilinir)
3) Ayni ozellikler, donus YAPMAYAN siradan M15 dip/tepelerinde de hesaplanir (karsilastirma grubu).
   Boylece "bu yapi gorulunce gercekten buyuk donus gelme ihtimali" olculur.

Uzun (dip) ve kisa (tepe) olaylar aynalanir: dipte "alt fitil", tepede "ust fitil" ayni ozelliktir.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import PAIRS
from .data import ns, resample
from .patterns import CANDLE_NAMES, candle_class, mirror_class, rolling_avg_range
from .structure import swings

TFS = ["M5", "M15", "H1", "H4", "D1"]
LEVEL_TFS = ["M15", "H1", "H4", "D1"]
FIBS = [0.382, 0.5, 0.618, 0.786]
SWEEP_DEPTH = 0.3  # seviyenin en fazla (ortalama mum boyu * bu) kadar otesine gecip geri kapatma = likidite avi


def zigzag(h: np.ndarray, l: np.ndarray, threshold_pct: float):
    """Klasik ZigZag. Donen: [(bar_index, tip(+1 tepe / -1 dip), fiyat, onay_index), ...]
    onay_index: %threshold ters hareketin tamamlandigi bar (bolge bu anda hafizaya alinir)."""
    thr = threshold_pct / 100.0
    piv = []
    direction = 0
    hi_i, lo_i = 0, 0
    for i in range(1, len(h)):
        if h[i] > h[hi_i]:
            hi_i = i
        if l[i] < l[lo_i]:
            lo_i = i
        if direction >= 0 and l[i] <= h[hi_i] * (1 - thr) and (direction == 1 or hi_i < i):
            if direction == 1 or not piv:
                piv.append((hi_i, 1, h[hi_i], i))
            direction = -1
            lo_i = i
        elif direction <= 0 and h[i] >= l[lo_i] * (1 + thr):
            if direction == -1 or not piv:
                piv.append((lo_i, -1, l[lo_i], i))
            direction = 1
            hi_i = i
    return piv


class TFView:
    """Bir zaman diliminin mumlari + onayli swing seviyeleri (onay zamaniyla)."""

    def __init__(self, m1: pd.DataFrame, tf: str, k: int = 2):
        b = resample(m1, tf)
        self.tf = tf
        self.open_ns = ns(b.index)
        self.close_ns = ns(b["close_time"])
        self.o, self.h, self.l, self.c = (b[x].to_numpy() for x in "ohlc")
        self.cls = candle_class(self.o, self.h, self.l, self.c)
        self.avg_r = rolling_avg_range(self.h, self.l)
        is_sh, is_sl = swings(self.h, self.l, k)
        # swing i, i+k mumu kapaninca bilinir
        conf = np.minimum(np.arange(len(self.h)) + k, len(self.h) - 1)
        self.sh_lvl, self.sh_conf = self.h[is_sh], self.close_ns[conf[is_sh]]
        self.sl_lvl, self.sl_conf = self.l[is_sl], self.close_ns[conf[is_sl]]

    def bar_at(self, t_ns: int) -> int:
        return int(np.searchsorted(self.open_ns, t_ns, side="right") - 1)

    def known_levels(self, t_ns: int, n: int = 30):
        """t aninda bilinen son n swing high ve swing low seviyesi."""
        a = np.searchsorted(self.sh_conf, t_ns, side="right")
        b = np.searchsorted(self.sl_conf, t_ns, side="right")
        return self.sh_lvl[max(0, a - n):a], self.sl_lvl[max(0, b - n):b]


def _extreme_minute(m1t, m1h, m1l, start_ns, end_ns, kind):
    s = np.searchsorted(m1t, start_ns, "left")
    e = np.searchsorted(m1t, end_ns, "left")
    if e <= s:
        return int(start_ns)
    seg = m1h[s:e] if kind == 1 else m1l[s:e]
    j = int(seg.argmax() if kind == 1 else seg.argmin())
    return int(m1t[s + j])


def event_features(views: dict, kind: int, price: float, t_ns: int, prev_leg: tuple | None,
                   tol: float = 0.2) -> dict:
    """kind=-1 dip (sonra yukselis), +1 tepe (sonra dusus). Ozellikler 'donus yonune' gore aynalanir."""
    f = {}
    for tf in TFS:
        v = views[tf]
        j = v.bar_at(t_ns)
        if j < 2 or j + 1 >= len(v.c) or np.isnan(v.avg_r[j]):
            return {}
        o, h, l, c = v.o, v.h, v.l, v.c
        rng = max(h[j] - l[j], 1e-12)
        cls = v.cls if kind == -1 else mirror_class(v.cls)
        f[f"bar_{tf}_cls"] = int(cls[j])
        f[f"bar_{tf}_prev_cls"] = int(cls[j - 1])
        f[f"conf_{tf}_next_cls"] = int(cls[j + 1])
        if kind == -1:
            wick = (min(o[j], c[j]) - l[j]) / rng
            close_pos = (c[j] - l[j]) / rng
            engulf = c[j] > o[j] and c[j - 1] < o[j - 1] and c[j] >= o[j - 1] and o[j] <= c[j - 1]
            conf = c[j + 1] > h[j]
            took_prev = l[j] < l[j - 1] and c[j] > l[j - 1]
        else:
            wick = (h[j] - max(o[j], c[j])) / rng
            close_pos = (h[j] - c[j]) / rng
            engulf = c[j] < o[j] and c[j - 1] > o[j - 1] and c[j] <= o[j - 1] and o[j] >= c[j - 1]
            conf = c[j + 1] < l[j]
            took_prev = h[j] > h[j - 1] and c[j] < h[j - 1]
        f[f"bar_{tf}_wick"] = round(float(wick), 3)
        f[f"bar_{tf}_closepos"] = round(float(close_pos), 3)
        f[f"bar_{tf}_long_wick"] = bool(wick >= 0.5)
        f[f"bar_{tf}_engulf"] = bool(engulf)
        f[f"bar_{tf}_sweep_prev"] = bool(took_prev)  # onceki mumun dibini alip ustunde kapatti
        f[f"bar_{tf}_size_x"] = round(float(rng / v.avg_r[j]), 2)
        f[f"conf_{tf}_next_breaks"] = bool(conf)  # sonraki mum, donus mumunun tepesinin ustunde kapatti

    for tf in LEVEL_TFS:
        v = views[tf]
        j = v.bar_at(t_ns)
        sh, sl = v.known_levels(t_ns)
        lv = np.concatenate([sh, sl])
        scale = v.avg_r[j]
        if len(lv) == 0 or np.isnan(scale):
            f[f"lvl_{tf}_dist"] = np.nan
            f[f"lvl_{tf}_near"] = False
            f[f"lvl_{tf}_sweep"] = False
            continue
        d = np.abs(lv - price) / scale
        f[f"lvl_{tf}_dist"] = round(float(d.min()), 2)
        f[f"lvl_{tf}_near"] = bool(d.min() <= tol)
        # likidite avi: ayni yondeki eski swing seviyesini fitille gecip mum gerisinde kapatti
        same = sl if kind == -1 else sh
        cj = v.c[j]
        if kind == -1:
            sw = (same > price) & (same < cj) & ((same - price) / scale <= SWEEP_DEPTH)
        else:
            sw = (same < price) & (same > cj) & ((price - same) / scale <= SWEEP_DEPTH)
        f[f"lvl_{tf}_sweep"] = bool(sw.any())
        f[f"lvl_{tf}_touches"] = int((d <= tol).sum())

    d1 = views["D1"]
    j = d1.bar_at(t_ns)
    pdh, pdl, scale = d1.h[j - 1], d1.l[j - 1], d1.avg_r[j]
    ref = pdl if kind == -1 else pdh
    f["lvl_prevday_dist"] = round(float(abs(price - ref) / scale), 3)
    f["lvl_prevday_near"] = bool(abs(price - ref) / scale <= 0.1)
    beyond = (ref - price) if kind == -1 else (price - ref)
    f["lvl_prevday_sweep"] = bool(0 < beyond / scale <= SWEEP_DEPTH)
    w1 = views["W1"]
    j = w1.bar_at(t_ns)
    ref = w1.l[j - 1] if kind == -1 else w1.h[j - 1]
    f["lvl_prevweek_dist"] = round(float(abs(price - ref) / d1.avg_r[d1.bar_at(t_ns)]), 3)
    f["lvl_prevweek_near"] = bool(f["lvl_prevweek_dist"] <= 0.15)
    beyond = (ref - price) if kind == -1 else (price - ref)
    f["lvl_prevweek_sweep"] = bool(0 < beyond / d1.avg_r[d1.bar_at(t_ns)] <= SWEEP_DEPTH)

    # onceki bacagin geri cekilme orani (fib)
    if prev_leg is not None:
        a, b = prev_leg  # a: bacak baslangici, b: bacak sonu (donusten onceki karsi uc)
        leg = abs(b - a)
        retr = abs(b - price) / leg if leg > 0 else np.nan
        f["lvl_fib_retr"] = round(float(retr), 3)
        near = [x for x in FIBS if abs(retr - x) <= 0.03]
        f["lvl_fib_near"] = f"{near[0]}" if near else ("asiri(>1)" if retr > 1 else "-")
    else:
        f["lvl_fib_retr"], f["lvl_fib_near"] = np.nan, "-"
    return f


class ZoneMemory:
    """Her %X'lik donusun bolgesi, ters hareket TAMAMLANDIGI anda hafizaya alinir.

    Bolge = donus noktasini iceren M15 mumunun high-low araligi.
    Sonraki bir dip/tepe bu bolgelerden birine gelirse:
      mem_same : ayni tip eski bolge (eski tepe bolgesi yine direnc / eski dip yine destek)
      mem_flip : ters tip eski bolge (eski dip bolgesi simdi direnc = rol degisimi)
    """

    def __init__(self, v15: "TFView", pivots: list, pad: float = 0.2):
        z = []
        for t, kind, conf_t in pivots:
            j = v15.bar_at(t)
            padv = pad * (v15.avg_r[j] if not np.isnan(v15.avg_r[j]) else 0.0)
            z.append((conf_t, v15.l[j] - padv, v15.h[j] + padv, kind, t))
        z.sort()
        self.conf = np.array([x[0] for x in z], np.int64)
        self.lo = np.array([x[1] for x in z])
        self.hi = np.array([x[2] for x in z])
        self.kind = np.array([x[3] for x in z])
        self.t = np.array([x[4] for x in z], np.int64)

    def features(self, kind: int, price: float, t_ns: int) -> dict:
        n = int(np.searchsorted(self.conf, t_ns, side="left"))  # sadece t'den ONCE onaylanmis bolgeler
        inside = (self.lo[:n] <= price) & (price <= self.hi[:n])
        same = inside & (self.kind[:n] == kind)
        flip = inside & (self.kind[:n] == -kind)
        age = (t_ns - self.t[:n][inside].max()) / 8.64e13 if inside.any() else np.nan
        return dict(mem_hit=bool(inside.any()), mem_same=bool(same.any()), mem_flip=bool(flip.any()),
                    mem_count=int(inside.sum()), mem_multi=bool(inside.sum() >= 2),
                    mem_age_days=round(float(age), 1) if not np.isnan(age) else np.nan)


def reasons_text(f: dict) -> str:
    r = []
    if f.get("mem_same"):
        r.append(f"hafizadaki eski {'tepe' if f.get('kind', 0) == 1 else 'dip'} bolgesi ({f.get('mem_count')} kez, en yakini {f.get('mem_age_days')} gun once)")
    if f.get("mem_flip"):
        r.append("hafizadaki eski ters bolge (rol degisimi: eski dip -> direnc / eski tepe -> destek)")
    for tf in LEVEL_TFS[::-1]:
        if f.get(f"lvl_{tf}_sweep"):
            r.append(f"{tf} eski swing seviyesini fitille alip geri kapatti (likidite avi)")
        elif f.get(f"lvl_{tf}_near"):
            r.append(f"{tf} eski swing seviyesi ({f.get(f'lvl_{tf}_touches', 1)} temas)")
    if f.get("lvl_prevweek_sweep"):
        r.append("onceki hafta high/low'u az farkla asilip geri donuldu")
    elif f.get("lvl_prevweek_near"):
        r.append("onceki hafta high/low'u")
    if f.get("lvl_prevday_sweep"):
        r.append("onceki gun high/low'u az farkla asilip geri donuldu")
    elif f.get("lvl_prevday_near"):
        r.append("onceki gun high/low'u")
    if f.get("lvl_fib_near", "-") not in ("-", "asiri(>1)"):
        r.append(f"onceki bacagin %{float(f['lvl_fib_near']) * 100:.1f} geri cekilmesi")
    for tf in ["D1", "H4", "H1", "M15", "M5"]:
        if f.get(f"bar_{tf}_engulf"):
            r.append(f"{tf} yutan mum")
        if f.get(f"bar_{tf}_long_wick"):
            r.append(f"{tf} uzun ret fitili")
    return "; ".join(r) if r else "belirgin mum/seviye sebebi yok"


def analyze(m1: pd.DataFrame, pair: str, threshold_pct: float = 0.5, tol: float = 0.2,
            baseline: bool = True):
    views = {tf: TFView(m1, tf) for tf in TFS + ["W1"]}
    v15 = views["M15"]
    m1t = ns(m1.index)
    m1h, m1l = m1["h"].to_numpy(), m1["l"].to_numpy()
    # ZigZag 1 dakikalik veride: ayni 15dk mumda hem dip hem tepe olsa da sira dogru olur
    zz = zigzag(m1h, m1l, threshold_pct)
    piv = [(int(m1t[i]), k, p) for i, k, p, _ in zz]
    mem = ZoneMemory(views["M15"], [(int(m1t[i]), k, int(m1t[ci])) for i, k, _, ci in zz])
    rows = []
    for n, (t, kind, price) in enumerate(piv):
        prev_leg = (piv[n - 2][2], piv[n - 1][2]) if n >= 2 else None
        f = event_features(views, kind, price, t, prev_leg, tol)
        if not f:
            continue
        f.update(mem.features(kind, price, t))
        nxt = piv[n + 1] if n + 1 < len(piv) else None
        move = abs(nxt[2] - price) / price * 100 if nxt else np.nan
        rows.append(dict(time=pd.Timestamp(t), type="DIP (yukselis basladi)" if kind == -1 else "TEPE (dusus basladi)",
                         kind=kind, price=price, sonraki_hareket_pct=round(move, 3),
                         sonraki_hareket_pip=round(abs(nxt[2] - price) / PAIRS[pair].pip, 1) if nxt else np.nan,
                         sure_saat=round((nxt[0] - t) / 3.6e12, 1) if nxt else np.nan,
                         **f))
    ev = pd.DataFrame(rows)
    if len(ev):
        ev["sebepler"] = [reasons_text(r) for r in ev.to_dict("records")]
    base = None
    if baseline:
        piv_set = {(v15.bar_at(t), k) for t, k, _ in piv}
        is_sh, is_sl = swings(v15.h, v15.l, 2)
        brow = []
        piv_t = np.array([p[0] for p in piv])
        for kind, arr in ((1, is_sh), (-1, is_sl)):
            for i in np.flatnonzero(arr):
                if (i, kind) in piv_set:
                    continue
                price = v15.h[i] if kind == 1 else v15.l[i]
                t = _extreme_minute(m1t, m1h, m1l, v15.open_ns[i], v15.close_ns[i], kind)
                # bu siradan dip/tepeden sonraki ters hareket (bir sonraki pivot yonunde degil, sadece buyukluk)
                f = event_features(views, kind, price, t, _prev_leg_for(piv_t, piv, t), tol)
                if f:
                    f.update(mem.features(kind, price, t))
                    brow.append(dict(time=pd.Timestamp(t), kind=kind, price=price, **f))
        base = pd.DataFrame(brow)
    return ev, base


def _prev_leg_for(piv_t, piv, t):
    """Siradan bir dip/tepe icin, o ana kadar tamamlanmis son ZigZag bacagi."""
    k = int(np.searchsorted(piv_t, t, side="left"))
    if k < 2:
        return None
    return (piv[k - 2][2], piv[k - 1][2])


def compare(ev: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """Her ikili ozellik icin: donuslerde gorulme %, siradan dip/tepelerde %, lift ve
    'ozellik gorulunce buyuk donus olma olasiligi'."""
    out = []
    bool_cols = [c for c in ev.columns if ev[c].dtype == bool and c in base.columns]
    for col in bool_cols:
        a = ev[col].mean()
        b = base[col].mean()
        n_ev = int(ev[col].sum())
        n_b = int(base[col].sum())
        p = n_ev / (n_ev + n_b) if (n_ev + n_b) else np.nan
        out.append(dict(ozellik=col, donuslerde_pct=round(a * 100, 1), siradanlarda_pct=round(b * 100, 1),
                        lift=round(a / b, 2) if b else np.nan, gorulunce_donus_olasiligi_pct=round(p * 100, 2),
                        donus_sayisi=n_ev, toplam_gorulme=n_ev + n_b))
    for col in ["lvl_fib_near"]:
        for val in sorted(set(ev[col]) | set(base[col])):
            a = (ev[col] == val).mean(); b = (base[col] == val).mean()
            n_ev = int((ev[col] == val).sum()); n_b = int((base[col] == val).sum())
            out.append(dict(ozellik=f"fib={val}", donuslerde_pct=round(a * 100, 1), siradanlarda_pct=round(b * 100, 1),
                            lift=round(a / b, 2) if b else np.nan,
                            gorulunce_donus_olasiligi_pct=round(n_ev / (n_ev + n_b) * 100, 2) if n_ev + n_b else np.nan,
                            donus_sayisi=n_ev, toplam_gorulme=n_ev + n_b))
    return pd.DataFrame(out).sort_values("lift", ascending=False)


def pattern_table(ev: pd.DataFrame, base: pd.DataFrame, tf: str, min_count: int = 15) -> pd.DataFrame:
    """Donus mumu + onceki mum kombinasyonlari (donus yonune aynalanmis)."""
    key = [f"bar_{tf}_prev_cls", f"bar_{tf}_cls"]
    a = ev.groupby(key).size().rename("donus")
    b = base.groupby(key).size().rename("siradan")
    t = pd.concat([a, b], axis=1).fillna(0)
    t["toplam"] = t["donus"] + t["siradan"]
    t = t[t["toplam"] >= min_count]
    base_rate = len(ev) / (len(ev) + len(base))
    t["donus_olasiligi_pct"] = (t["donus"] / t["toplam"] * 100).round(2)
    t["lift"] = (t["donus"] / t["toplam"] / base_rate).round(2)
    t = t.reset_index()
    t["formasyon"] = [f"{CANDLE_NAMES[int(x)]} -> {CANDLE_NAMES[int(y)]}" for x, y in zip(t[key[0]], t[key[1]])]
    return t[["formasyon", "donus", "toplam", "donus_olasiligi_pct", "lift"]].sort_values("lift", ascending=False)
