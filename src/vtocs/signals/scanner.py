"""Layer 1 / Signal Scanner Agent — Opening Range Breakout with confluence.

Confluence: need >= 2 of (VWAP side, cross-session MA20 on 5m closes, relative
volume vs 20-session time-of-day average). The MA20 is defined cross-session
per README §1.2 — at 9:30 there are not 20 intraday periods.
"""
import datetime as dt

OR_STARTS = {dt.time(9, 15), dt.time(9, 20), dt.time(9, 25)}


class DayScanner:
    def __init__(self, params, history):
        """history: {sym: 5m dataframe of PRIOR sessions only (today excluded)}"""
        self.p = params
        self.vol_curve = {}
        self.prior_closes = {}
        for sym, df in history.items():
            dates = sorted({ts.date() for ts in df.index})[-20:]
            keep = set(dates)
            sub = df[[ts.date() in keep for ts in df.index]]
            if sub.empty:
                continue
            self.vol_curve[sym] = sub.groupby(sub.index.time)["volume"].mean().to_dict()
            self.prior_closes[sym] = list(sub["close"].tail(19))

    @staticmethod
    def opening_range(today_df):
        orb = today_df[[ts.time() in OR_STARTS for ts in today_df.index]]
        if len(orb) < 3:
            return None
        return float(orb["high"].max()), float(orb["low"].min())

    def scan_candle(self, sym, today_df, t):
        """Evaluate the (closed) candle starting at t. Returns a candidate or None."""
        upto = today_df[today_df.index <= t]
        if upto.empty or upto.index[-1] != t:
            return None
        rng = self.opening_range(today_df[today_df.index <= t])
        if rng is None:
            return None
        orh, orl = rng
        c = upto.iloc[-1]
        close = float(c["close"])
        if close > orh:
            side = "LONG"
        elif close < orl:
            side = "SHORT"
        else:
            return None

        tp = (upto["high"] + upto["low"] + upto["close"]) / 3
        cumv = float(upto["volume"].sum())
        vwap = float((tp * upto["volume"]).sum() / cumv) if cumv > 0 else close
        closes = self.prior_closes.get(sym, []) + [float(x) for x in upto["close"]]
        ma20 = sum(closes[-20:]) / min(len(closes), 20)
        slot_avg = self.vol_curve.get(sym, {}).get(t.time(), 0)
        relvol = float(c["volume"]) / slot_avg if slot_avg else 0.0

        f_vwap = close > vwap if side == "LONG" else close < vwap
        f_ma = close > ma20 if side == "LONG" else close < ma20
        f_vol = relvol >= self.p["signals"]["min_relvol"]
        passed = int(f_vwap) + int(f_ma) + int(f_vol)
        if passed < 2:
            return None
        return {"symbol": sym, "side": side, "price": close, "time": t,
                "filters": passed, "relvol": round(relvol, 2),
                "confidence": passed + min(relvol / self.p["signals"]["min_relvol"], 2.0)}
