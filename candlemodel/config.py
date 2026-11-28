"""Parite ozellikleri, zaman dilimleri ve varsayilan parametreler."""
from dataclasses import dataclass, field

# Zaman dilimleri (dakika). En dusuk M15, en yuksek W1.
TF_MINUTES = {"M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440, "W1": 10080}

# Islem zaman dilimi -> trendin belirlendigi BUYUK zaman dilimi
HTF_MAP = {"M15": "H4", "M30": "H4", "H1": "D1", "H4": "D1", "D1": "W1"}


@dataclass(frozen=True)
class PairSpec:
    pip: float          # 1 pip'in fiyat karsiligi
    spread_pips: float  # ortalama spread (histdata BID verisi -> ASK = BID + spread)
    comm_pips: float    # gidis-donus komisyonun pip karsiligi


PAIRS = {
    "EURUSD": PairSpec(pip=0.0001, spread_pips=0.6, comm_pips=0.6),
    "USDCAD": PairSpec(pip=0.0001, spread_pips=1.0, comm_pips=0.6),
    "CADJPY": PairSpec(pip=0.01,   spread_pips=1.5, comm_pips=0.6),
    "GBPUSD": PairSpec(pip=0.0001, spread_pips=0.9, comm_pips=0.6),
    "AUDUSD": PairSpec(pip=0.0001, spread_pips=0.8, comm_pips=0.6),
    "NZDUSD": PairSpec(pip=0.0001, spread_pips=1.2, comm_pips=0.6),
    "USDJPY": PairSpec(pip=0.01,   spread_pips=0.8, comm_pips=0.6),
    "USDCHF": PairSpec(pip=0.0001, spread_pips=1.2, comm_pips=0.6),
    "EURJPY": PairSpec(pip=0.01,   spread_pips=1.2, comm_pips=0.6),
    "GBPJPY": PairSpec(pip=0.01,   spread_pips=2.0, comm_pips=0.6),
    "EURGBP": PairSpec(pip=0.0001, spread_pips=1.0, comm_pips=0.6),
    "AUDJPY": PairSpec(pip=0.01,   spread_pips=1.5, comm_pips=0.6),
    "EURCAD": PairSpec(pip=0.0001, spread_pips=1.8, comm_pips=0.6),
    "EURAUD": PairSpec(pip=0.0001, spread_pips=1.8, comm_pips=0.6),
    "GBPCAD": PairSpec(pip=0.0001, spread_pips=2.5, comm_pips=0.6),
    # kilitli test grubu (data/holdout)
    "AUDCAD": PairSpec(pip=0.0001, spread_pips=1.5, comm_pips=0.6),
    "NZDJPY": PairSpec(pip=0.01,   spread_pips=1.8, comm_pips=0.6),
    "CHFJPY": PairSpec(pip=0.01,   spread_pips=2.0, comm_pips=0.6),
    "GBPAUD": PairSpec(pip=0.0001, spread_pips=2.2, comm_pips=0.6),
    "AUDNZD": PairSpec(pip=0.0001, spread_pips=1.8, comm_pips=0.6),
    "EURNZD": PairSpec(pip=0.0001, spread_pips=2.5, comm_pips=0.6),
    "GBPCHF": PairSpec(pip=0.0001, spread_pips=2.0, comm_pips=0.6),
    "EURCHF": PairSpec(pip=0.0001, spread_pips=1.2, comm_pips=0.6),
}
HOLDOUT = ["AUDCAD", "NZDJPY", "CHFJPY", "GBPAUD", "AUDNZD", "EURNZD", "GBPCHF", "EURCHF"]


@dataclass
class Params:
    setup: str = "fib"           # fib | candle | breakout  (bkz. setups.py). Testlerde en iyi: fib
    fib: float = 0.382           # fib kurulumu: itki bacaginin geri cekilme orani
    fib_expiry_bars: int = 20    # fib/breakout limit emrinin gecerlilik suresi (mum)
    breakout_n: int = 20         # breakout kurulumu: kac mumluk tepe/dip kirilimi
    # --- giris / cikis (hepsi mum high-low'larina gore) ---
    entry_retrace: float = 0.5   # limit giris: sinyal mumunun high'indan (long) range*bu oran kadar asagi
    sl_bars: int = 2             # SL: son N mumun en dusuk low'u (long) / en yuksek high'i (short)
    sl_buffer_pips: float = 1.0  # SL'in o seviyenin ne kadar otesine konacagi
    rr: float = 2.0              # TP = giris + rr * (giris - SL)
    expiry_bars: int = 3         # limit emir kac mum gecerli
    max_hold_bars: int = 120     # pozisyon en fazla kac mum tasinir (sonra piyasadan kapanir)
    min_risk_atr: float = 0.25   # cok dar stoplari ele: risk >= ortalama mum boyu * bu oran
    min_risk_cost_mult: float = 4.0  # risk >= toplam maliyet * bu kat
    # --- trend (buyuk zaman dilimi) ---
    swing_k: int = 3             # swing (fraktal) icin her iki yanda kac mum
    # --- olasilik motoru ---
    prior_strength: float = 30.0  # kucuk orneklemlerde ust seviyeye cekme (shrinkage) gucu
    min_samples: int = 30         # en ayrintili formasyon icin en az gecmis ornek
    min_edge_r: float = 0.10      # beklenen kazanc (R) bu degerin ustundeyse islem acilir
    # Formasyon filtresi: testlerde ornek-disi deger KATMADI (bkz. README). Varsayilan kapali;
    # motor yine de her sinyal icin "gecmiste bu durumda ne oldu" istatistigini raporlar.
    use_pattern_filter: bool = False
    # --- risk ---
    risk_pct: float = 1.0         # her islemde hesabin %'si
    max_open: int = 6             # portfoyde ayni anda en fazla bekleyen emir + acik pozisyon (toplam risk <= max_open * risk_pct)
