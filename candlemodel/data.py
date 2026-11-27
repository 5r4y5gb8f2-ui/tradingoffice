"""histdata.com M1 verisini okur ve ust zaman dilimlerine donusturur.

histdata ASCII M1 formati:  20240101 170000;1.104270;1.104290;1.104250;1.104290;0
Saatler EST (UTC-5, yaz saati uygulanmaz). Forex gunu 17:00 EST'de baslar.
Fiyatlar BID fiyatidir.
"""
from __future__ import annotations

import glob
import io
import os
import zipfile

import numpy as np
import pandas as pd

from .config import TF_MINUTES

# 17:00 EST -> 00:00 "islem saati". Boylece H4/D1/W1 mumlari forex gunune hizalanir.
SESSION_SHIFT = pd.Timedelta(hours=7)
WEEK_ORIGIN = pd.Timestamp("2000-01-03")  # bir Pazartesi (kaydirilmis zamanda = Pazar 17:00 EST)


def _read_csv_bytes(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), sep=";", header=None,
                     names=["t", "o", "h", "l", "c", "v"], dtype={"t": str})
    df["t"] = pd.to_datetime(df["t"], format="%Y%m%d %H%M%S").astype("datetime64[ns]")
    return df.drop(columns="v").set_index("t")


def load_m1(pair: str, raw_dir: str = "data/raw", cache_dir: str = "data/cache") -> pd.DataFrame:
    """Bir paritenin tum histdata zip dosyalarini okur (cache'li). Index: EST zaman (mumun acilisi)."""
    pair = pair.upper()
    files = sorted(glob.glob(os.path.join(raw_dir, f"{pair}_*.zip")))
    files += sorted(glob.glob(os.path.join(raw_dir, f"DAT_ASCII_{pair}_M1_*.csv")))
    if not files:
        raise FileNotFoundError(f"{raw_dir} icinde {pair} verisi yok. tools/histdata_download.sh ile indirin.")
    os.makedirs(cache_dir, exist_ok=True)
    stamp = "|".join(f"{os.path.basename(f)}:{os.path.getsize(f)}" for f in files)
    cache = os.path.join(cache_dir, f"{pair}_M1.pkl")
    if os.path.exists(cache):
        obj = pd.read_pickle(cache)
        if obj.attrs.get("stamp") == stamp and str(obj.index.dtype) == "datetime64[ns]":
            return obj
    parts = []
    for f in files:
        if f.endswith(".zip"):
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if n.lower().endswith(".csv"):
                        parts.append(_read_csv_bytes(z.read(n)))
        else:
            with open(f, "rb") as fh:
                parts.append(_read_csv_bytes(fh.read()))
    df = pd.concat(parts).sort_index()
    df = df[~df.index.duplicated(keep="last")].astype("float64")
    df.index = df.index.astype("datetime64[ns]")
    df.attrs["stamp"] = stamp
    df.to_pickle(cache)
    return df


def resample(m1: pd.DataFrame, tf: str) -> pd.DataFrame:
    """M1 -> tf. Donen tablo: index = mum acilis zamani (EST), 'close_time' = mumun kapanis zamani."""
    minutes = TF_MINUTES[tf]
    shifted = m1.copy()
    shifted.index = shifted.index + SESSION_SHIFT
    agg = {"o": "first", "h": "max", "l": "min", "c": "last"}
    out = shifted.resample(f"{minutes}min", origin=WEEK_ORIGIN).agg(agg).dropna()
    out.index = out.index - SESSION_SHIFT
    # Haftalik mum Pazar 17:00'de acilir, Cuma 17:00'de kapanir.
    dur = pd.Timedelta(days=5) if tf == "W1" else pd.Timedelta(minutes=minutes)
    out.index = out.index.astype("datetime64[ns]")
    out["close_time"] = (out.index + dur).astype("datetime64[ns]")
    return out


def load_ohlc_csv(path: str) -> pd.DataFrame:
    """Genel OHLC CSV'si (ornegin MT4/MT5 disa aktarimi) -> o,h,l,c tablo.

    Desteklenen basliklar: time/date(+time), open, high, low, close (buyuk/kucuk harf fark etmez).
    """
    df = pd.read_csv(path, sep=None, engine="python")
    cols = {c.lower().strip("<>"): c for c in df.columns}
    if "date" in cols and "time" in cols:
        t = pd.to_datetime(df[cols["date"]].astype(str) + " " + df[cols["time"]].astype(str))
    else:
        t = pd.to_datetime(df[cols.get("time", cols.get("date", df.columns[0]))])
    out = pd.DataFrame({"o": df[cols["open"]].values, "h": df[cols["high"]].values,
                        "l": df[cols["low"]].values, "c": df[cols["close"]].values},
                       index=pd.DatetimeIndex(t)).astype(float).sort_index()
    return out


def to_arrays(df: pd.DataFrame):
    return (df["o"].to_numpy(), df["h"].to_numpy(), df["l"].to_numpy(), df["c"].to_numpy())


def ns(x) -> np.ndarray:
    """Zaman dizisini int64 nanosaniyeye cevirir (pandas 3 varsayilan cozunurlugunden bagimsiz)."""
    return np.asarray(pd.DatetimeIndex(x).astype("datetime64[ns]").asi8)
