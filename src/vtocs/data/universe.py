"""Data Ingestion Agent (steps 2-4): daily data, ATR(20), ADV, liquidity filter.

Bid-ask spread and price-band filters need a broker feed (Kite) and are NOT applied
on the Yahoo fallback — this limitation is flagged in every report.
"""
import math
import time

import pandas as pd

from ..config import ROOT, load_params

CONSTITUENTS = ROOT / "data" / "ind_nifty500list.csv"
UNIVERSE_CSV = ROOT / "config" / "universe.csv"


def _frames_from_download(df, tickers):
    out = {}
    for t in tickers:
        if isinstance(df.columns, pd.MultiIndex):
            if t not in df.columns.get_level_values(0):
                continue
            sub = df[t].dropna(how="all")
        else:  # single-ticker chunk returns flat columns
            sub = df.dropna(how="all")
        if not sub.empty:
            out[t] = sub
    return out


def _yf_daily(tickers, period="3mo", chunk=100):
    import yfinance as yf
    frames = {}
    pending = list(tickers)
    for attempt in range(3):  # Yahoo intermittently fails ~1 chunk per sweep
        if not pending:
            break
        if attempt:
            time.sleep(30)
        for i in range(0, len(pending), chunk):
            part = pending[i:i + chunk]
            df = yf.download(part, period=period, interval="1d", group_by="ticker",
                             auto_adjust=False, progress=False, threads=True)
            frames.update(_frames_from_download(df, part))
            if i + chunk < len(pending):
                time.sleep(1)
        pending = [t for t in pending if t not in frames]
    if pending:
        print(f"[universe] {len(pending)} tickers still missing after retries")
    return frames


def build_universe():
    p = load_params()
    cons = pd.read_csv(CONSTITUENTS)
    cons = cons[cons["Series"] == "EQ"]
    sectors = dict(zip(cons["Symbol"], cons["Industry"]))
    tickers = [s + ".NS" for s in cons["Symbol"]]
    daily = _yf_daily(tickers)
    rows = []
    for t, df in daily.items():
        if len(df) < 25:
            continue
        sym = t[:-3]
        close = float(df["Close"].iloc[-1])
        adv = float((df["Close"] * df["Volume"]).tail(20).mean())  # rupees/day
        hi, lo, cl = df["High"], df["Low"], df["Close"]
        prev = cl.shift(1)
        tr = pd.concat([hi - lo, (hi - prev).abs(), (lo - prev).abs()], axis=1).max(axis=1)
        atr = float(tr.tail(20).mean())
        if math.isnan(atr) or math.isnan(adv) or close <= 0 or atr <= 0:
            continue
        rows.append({"symbol": sym, "sector": sectors.get(sym, "Unknown"),
                     "close": round(close, 2), "atr20": round(atr, 2),
                     "adv_cr": round(adv / 1e7, 1)})
    uni = pd.DataFrame(rows)
    uni = uni[uni["adv_cr"] >= p["universe"]["min_adv_crore"]]
    uni = uni.sort_values("adv_cr", ascending=False).head(p["universe"]["max_symbols"])
    uni["slip_bps"] = [p["backtest_costs"]["slippage_bps_large"] if a >= 100
                       else p["backtest_costs"]["slippage_bps_mid"] for a in uni["adv_cr"]]
    uni.to_csv(UNIVERSE_CSV, index=False)
    return uni.reset_index(drop=True)


def load_universe():
    return pd.read_csv(UNIVERSE_CSV)
