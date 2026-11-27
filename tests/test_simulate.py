"""Limit emir simulatoru ve trend icin birim testleri:  python3 -m pytest -q"""
import numpy as np
import pandas as pd

from candlemodel.backtest import bars_ahead_ns
from candlemodel.simulate import CANCELLED, FILLED, M1, UNFILLED, simulate_order
from candlemodel.structure import align_htf, bos_trend

MIN = 60_000_000_000


def mk(bars):
    """bars: [(o,h,l,c), ...] dakikalik."""
    a = np.array(bars, float)
    t = np.arange(len(a), dtype=np.int64) * MIN
    return M1(t, a[:, 0], a[:, 1], a[:, 2], a[:, 3])


def run(m, d, e, sl, tp, spread=0.0, comm=0.0, exp=10, hold=100):
    return simulate_order(m, 0, exp * MIN, hold * MIN, d, e, sl, tp, spread, comm)


def test_long_tp():
    m = mk([(1.10, 1.10, 1.09, 1.095), (1.095, 1.12, 1.095, 1.12), (1.12, 1.13, 1.12, 1.13)])
    st, r, *_ , kind, fill, ex = run(m, 1, 1.09, 1.08, 1.11)
    assert st == FILLED and kind == 1 and abs(r - 2.0) < 1e-9


def test_long_sl_same_minute_is_loss():
    # dolum dakikasinda hem giris hem SL'e degiyor -> SL sayilir (muhafazakar)
    m = mk([(1.10, 1.10, 1.07, 1.09), (1.09, 1.20, 1.09, 1.20)])
    st, r, *_ , kind, fill, ex = run(m, 1, 1.09, 1.08, 1.11)
    assert st == FILLED and kind == 2 and abs(r + 1.0) < 1e-9


def test_cancel_when_tp_first():
    m = mk([(1.10, 1.12, 1.10, 1.12), (1.12, 1.12, 1.08, 1.08)])
    st, *_ = run(m, 1, 1.09, 1.08, 1.11)
    assert st == CANCELLED


def test_unfilled_expiry():
    m = mk([(1.10, 1.105, 1.095, 1.10)] * 20)
    st, *_ = run(m, 1, 1.09, 1.08, 1.11, exp=10)
    assert st == UNFILLED


def test_short_with_spread():
    # BID verisi; short SL/TP ASK ile kontrol edilir
    m = mk([(1.10, 1.11, 1.10, 1.105), (1.105, 1.105, 1.0905, 1.091), (1.091, 1.091, 1.0895, 1.09)])
    st, r, *_ , kind, fill, ex = run(m, -1, 1.11, 1.12, 1.09, spread=0.0005)
    assert st == FILLED and kind == 1  # ASK low = 1.0895+0.0005 = 1.09 <= TP
    assert abs(ex - 1.09) < 1e-9


def test_gap_stop_fills_worse():
    m = mk([(1.10, 1.10, 1.09, 1.095), (1.07, 1.075, 1.06, 1.07)])
    st, r, *_ , kind, fill, ex = run(m, 1, 1.09, 1.08, 1.11)
    assert kind == 2 and ex == 1.07 and r < -1.0


def test_trend_no_lookahead():
    h = np.array([1, 2, 3, 5, 3, 2, 1, 2, 6, 7], float)
    l = h - 0.5
    c = h - 0.2
    tr, sh, _ = bos_trend(h, l, c, k=2)
    # swing high (5) index 3'te; ancak index 5 kapandiginda bilinir
    assert np.isnan(sh[4]) and sh[5] == 5
    assert tr[8] == 1  # kapanis 5.8 > 5


def test_align_htf_uses_closed_bar_only():
    ltf_close = np.array([10, 20, 30, 40])
    htf_close = np.array([20, 40])
    v, _ = align_htf(ltf_close, htf_close, np.array([1, -1], np.int8))
    assert list(v) == [0, 1, 1, -1]


def test_weekend_skip():
    tf = 4 * 3600 * 10**9
    c = np.array([pd.Timestamp("2026-11-13 17:00").value])  # Cuma kapanis
    assert pd.Timestamp(bars_ahead_ns(c, 0, 1, tf)) == pd.Timestamp("2026-11-15 21:00")
