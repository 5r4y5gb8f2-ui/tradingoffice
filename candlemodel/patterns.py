"""Mum formasyonlari ve gecmise dayali olasilik motoru.

Her mum sadece OHLC ile 7 sinifa ayrilir. Son iki mum + fiyatin son 20 mumluk araliktaki
konumu + sinyal mumunun buyuklugu + kucuk TF yapisi bir "durum" olusturur.
Motor, gecmiste ayni durumdan sonra ayni kurallarla acilan limit emirlerin sonucunu sayar:
  "Bu durum gecmiste N kez olustu, %X'i TP'ye ulasti, ortalama sonuc +Y R."
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

CANDLE_NAMES = {
    0: "guclu yukselen", 1: "yukselen", 2: "doji/kararsiz", 3: "dusen",
    4: "guclu dusen", 5: "cekic (uzun alt fitil)", 6: "ters cekic (uzun ust fitil)",
}
POS_NAMES = {0: "araligin dibinde", 1: "araligin ortasinda", 2: "araligin tepesinde"}
RNG_NAMES = {0: "kucuk mum", 1: "normal mum", 2: "buyuk mum"}
LTF_NAMES = {-1: "kucuk TF ters yonde (geri cekilme)", 0: "kucuk TF belirsiz", 1: "kucuk TF ayni yonde"}

LOOKBACK = 20


def candle_class(o, h, l, c):
    rng = np.maximum(h - l, 1e-12)
    body = np.abs(c - o) / rng
    up_w = (h - np.maximum(o, c)) / rng
    lo_w = (np.minimum(o, c) - l) / rng
    cls = np.where(c >= o, np.where(body >= 0.6, 0, 1), np.where(body >= 0.6, 4, 3))
    cls = np.where(body < 0.25, 2, cls)
    cls = np.where(up_w >= 0.55, 6, cls)
    cls = np.where(lo_w >= 0.55, 5, cls)
    return cls.astype(np.int8)


def mirror_class(cls):
    """Short yonu icin sinifi aynala (yukselen<->dusen, cekic<->ters cekic)."""
    m = np.array([4, 3, 2, 1, 0, 6, 5], np.int8)
    return m[cls]


def rolling_avg_range(h, l, n=LOOKBACK):
    r = h - l
    cs = np.concatenate([[0.0], np.cumsum(r)])
    out = np.full(len(r), np.nan)
    # t mumunda, t-n .. t-1 mumlarinin ortalama boyu (t dahil degil)
    out[n:] = (cs[n:-1] - cs[:-n - 1]) / n
    return out


def rolling_minmax(h, l, n=LOOKBACK):
    from numpy.lib.stride_tricks import sliding_window_view as swv
    mx = np.full(len(h), np.nan)
    mn = np.full(len(l), np.nan)
    mx[n - 1:] = swv(h, n).max(axis=1)
    mn[n - 1:] = swv(l, n).min(axis=1)
    return mn, mx


def features(o, h, l, c, ltf_trend):
    """Her mum icin (long bakisiyla) ham ozellikler. Short icin backtest tarafinda aynalanir."""
    cls = candle_class(o, h, l, c)
    avg_r = rolling_avg_range(h, l)
    mn, mx = rolling_minmax(h, l)
    pos = (c - mn) / np.maximum(mx - mn, 1e-12)
    rel = (h - l) / np.maximum(avg_r, 1e-12)
    return dict(cls=cls, avg_r=avg_r, pos=pos, rel=rel, ltf_trend=ltf_trend)


def bucket_pos(p):
    return np.where(p < 1 / 3, 0, np.where(p < 2 / 3, 1, 2)).astype(np.int8)


def bucket_rel(r):
    return np.where(r < 0.7, 0, np.where(r < 1.4, 1, 2)).astype(np.int8)


def state_keys(direction, c1, c0, pos_b, rel_b, ltf_al):
    """Hiyerarsik anahtarlar: ayrintili -> kaba. (Hepsi yon-aynalanmis degerler.)"""
    k0 = ("L0", direction, c1, c0, pos_b, rel_b, ltf_al)
    k1 = ("L1", c0, pos_b, ltf_al)
    k2 = ("L2",)
    return k2, k1, k0


class ProbTable:
    """Gecmis sonuclari sayan ve kucuk orneklemleri ust seviyeye cekerek (shrinkage) tahmin yapan tablo."""

    def __init__(self, prior_strength: float = 30.0):
        self.m = prior_strength
        self.n = defaultdict(int)
        self.wins = defaultdict(int)
        self.sum_r = defaultdict(float)

    def add(self, keys, r: float, win: bool):
        for k in keys:
            self.n[k] += 1
            self.wins[k] += int(win)
            self.sum_r[k] += r

    def estimate(self, keys):
        """keys: kaba -> ayrintili. Donen: (beklenen_R, kazanma_olasiligi, ayrintili n, her seviye n)."""
        ev, pw = 0.0, 0.0  # en ust seviyede onsel: kenar yok
        ns = []
        first = True
        for k in keys:
            n = self.n.get(k, 0)
            ns.append(n)
            if first:
                pw_prior = 0.4
                ev = (self.sum_r.get(k, 0.0) + self.m * 0.0) / (n + self.m)
                pw = (self.wins.get(k, 0) + self.m * pw_prior) / (n + self.m)
                first = False
            else:
                ev = (self.sum_r.get(k, 0.0) + self.m * ev) / (n + self.m)
                pw = (self.wins.get(k, 0) + self.m * pw) / (n + self.m)
        return ev, pw, ns[-1], ns


def describe_state(cls_prev, cls_last, pos, rel, ltf_al):
    return (f"onceki mum: {CANDLE_NAMES[int(cls_prev)]}, son mum: {CANDLE_NAMES[int(cls_last)]}, "
            f"fiyat son {LOOKBACK} mumun {POS_NAMES[int(pos)]}, {RNG_NAMES[int(rel)]}, {LTF_NAMES[int(ltf_al)]}")
