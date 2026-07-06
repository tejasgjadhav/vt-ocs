"""Market data feed: Zerodha Kite Connect when credentials exist, Yahoo fallback otherwise.

Every report names the feed in use. The Yahoo NSE feed may be delayed and is
unofficial — acceptable for paper evidence collection, never for live execution.
"""
import os
import time

import pandas as pd

from ..config import IST, load_env
from .universe import _frames_from_download


def get_feed():
    load_env()
    if os.environ.get("KITE_API_KEY") and os.environ.get("KITE_ACCESS_TOKEN"):
        try:
            return KiteFeed()
        except Exception as e:  # bad/expired token must not kill the paper day
            print(f"[feed] Kite init failed ({e}); falling back to Yahoo")
    return YahooFeed()


class YahooFeed:
    name = "yahoo (delayed, unofficial fallback)"

    def get_5m(self, symbols, days, retries=2):
        import yfinance as yf
        period = f"{min(days, 59)}d"
        out, chunk = {}, 50
        pending = [s + ".NS" for s in symbols]
        for attempt in range(retries + 1):
            if not pending:
                break
            if attempt:
                time.sleep(20)
            for i in range(0, len(pending), chunk):
                part = pending[i:i + chunk]
                df = yf.download(part, period=period, interval="5m", group_by="ticker",
                                 auto_adjust=False, progress=False, threads=True)
                for t, sub in _frames_from_download(df, part).items():
                    sub = sub.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
                    sub.index = sub.index.tz_convert(IST)
                    out[t[:-3]] = sub
                if i + chunk < len(pending):
                    time.sleep(1)
            pending = [t for t in pending if t[:-3] not in out]
        if pending:
            print(f"[feed] {len(pending)} symbols missing after retries")
        return out


class KiteFeed:
    """Zerodha Kite Connect. UNVERIFIED LIVE — written without credentials. On the
    first session with a real access token, compare its candles against the Yahoo
    feed before trusting signals. Access token expires daily (manual morning login)."""
    name = "zerodha kite connect"

    def __init__(self):
        from kiteconnect import KiteConnect
        self.kite = KiteConnect(api_key=os.environ["KITE_API_KEY"])
        self.kite.set_access_token(os.environ["KITE_ACCESS_TOKEN"])
        ins = self.kite.instruments("NSE")
        self.tokens = {i["tradingsymbol"]: i["instrument_token"] for i in ins}

    def get_5m(self, symbols, days):
        import datetime as dt
        out = {}
        to = dt.datetime.now(IST)
        frm = to - dt.timedelta(days=days)
        for s in symbols:
            tok = self.tokens.get(s)
            if not tok:
                continue
            try:
                candles = self.kite.historical_data(tok, frm, to, "5minute")
            except Exception as e:
                print(f"[kite] {s}: {e}")
                continue
            if not candles:
                continue
            df = pd.DataFrame(candles).set_index("date")
            df.index = pd.DatetimeIndex(df.index).tz_convert(IST)
            out[s] = df[["open", "high", "low", "close", "volume"]]
            time.sleep(0.35)  # historical API rate limit ~3 req/s
        return out
