"""Paper execution book. NO ORDERS ARE EVER SENT TO ANY BROKER.

Fills are simulated at candle prices with per-symbol slippage plus the full Indian
intraday-equity cost stack. Cost rates below are UNVERIFIED — confirm on Zerodha's
charges page before trusting net numbers in any report.
"""
import csv

from ..config import ROOT

TRADE_LOG = ROOT / "logs" / "trades.csv"

# Zerodha intraday equity cost model (verify current rates before live phase)
BROKERAGE_PCT, BROKERAGE_CAP = 0.0003, 20.0   # 0.03% or ₹20 per order, whichever lower
STT_SELL = 0.00025                            # intraday STT, sell side only
EXCH = 0.0000297                              # NSE transaction charge
SEBI = 0.000001
STAMP_BUY = 0.00003                           # buy side only
GST = 0.18                                    # on brokerage + exchange charges


def _costs(buy_notional, sell_notional):
    brok = (min(buy_notional * BROKERAGE_PCT, BROKERAGE_CAP)
            + min(sell_notional * BROKERAGE_PCT, BROKERAGE_CAP))
    exch = (buy_notional + sell_notional) * EXCH
    return ((brok + exch) * (1 + GST) + sell_notional * STT_SELL
            + (buy_notional + sell_notional) * SEBI + buy_notional * STAMP_BUY)


class PaperBook:
    def __init__(self, params, universe, log_path=TRADE_LOG):
        self.p = params
        self.uni = {r["symbol"]: r for _, r in universe.iterrows()}
        self.log_path = log_path
        self.positions = {}
        self.closed = []
        self.realized = 0.0
        self.rejections = {}

    def _slip(self, sym, price, is_buy):
        bps = float(self.uni[sym]["slip_bps"]) / 10000.0
        return price * (1 + bps) if is_buy else price * (1 - bps)

    def open_risk(self):
        return sum(sum(u["shares"] for u in p["units"]) * abs(p["avg_entry"] - p["stop"])
                   for p in self.positions.values())

    def sector_notional(self, sector):
        return sum(sum(u["shares"] for u in p["units"]) * p["last"]
                   for p in self.positions.values() if p["sector"] == sector)

    def open_position(self, cand, sized, sector, atr):
        sym = cand["symbol"]
        entry = self._slip(sym, cand["price"], cand["side"] == "LONG")
        self.positions[sym] = {
            "symbol": sym, "side": cand["side"], "sector": sector, "atr": atr,
            "units": [{"shares": sized["shares"], "entry": entry}],
            "unit_shares": sized["shares"], "stop": sized["stop"],
            "avg_entry": entry, "last": entry, "best": entry,
            "opened": cand["time"], "adds": 0}

    def on_candle(self, sym, ts, candle, risk):
        pos = self.positions.get(sym)
        if not pos:
            return
        o, h, l, c = (float(candle[k]) for k in ("open", "high", "low", "close"))
        long = pos["side"] == "LONG"
        pos["last"] = c
        pos["best"] = max(pos["best"], h) if long else min(pos["best"], l)

        # 1) stop check — a gap through the stop fills at the open (honest gap risk)
        stop = pos["stop"]
        if long and (o <= stop or l <= stop):
            self._close(pos, ts, min(o, stop), "stop")
            return
        if not long and (o >= stop or h >= stop):
            self._close(pos, ts, max(o, stop), "stop")
            return

        # 2) pyramiding: add after each 0.5N favorable move from the last unit's entry
        if pos["adds"] < self.p["pyramiding"]["max_add_units"]:
            step = self.p["pyramiding"]["add_trigger_atr"] * pos["atr"]
            trigger = pos["units"][-1]["entry"] + (step if long else -step)
            if ((long and c >= trigger) or (not long and c <= trigger)) and risk.can_add(self, pos):
                entry = self._slip(sym, c, long)
                pos["units"].append({"shares": pos["unit_shares"], "entry": entry})
                pos["adds"] += 1
                tot = sum(u["shares"] for u in pos["units"])
                pos["avg_entry"] = sum(u["shares"] * u["entry"] for u in pos["units"]) / tot
                if pos["adds"] >= 2:
                    # all stops to breakeven-or-better once the 2nd add is on
                    pos["stop"] = (max(pos["stop"], pos["avg_entry"]) if long
                                   else min(pos["stop"], pos["avg_entry"]))

        # 3) trail 1.5N from best price once the breakeven rule is armed
        if pos["adds"] >= 2:
            trail = (pos["best"] - 1.5 * pos["atr"]) if long else (pos["best"] + 1.5 * pos["atr"])
            pos["stop"] = max(pos["stop"], trail) if long else min(pos["stop"], trail)

    def unrealized(self):
        tot = 0.0
        for p in self.positions.values():
            sgn = 1 if p["side"] == "LONG" else -1
            tot += sgn * sum(u["shares"] * (p["last"] - u["entry"]) for u in p["units"])
        return tot

    def flatten_all(self, ts, reason):
        for sym in list(self.positions):
            pos = self.positions[sym]
            self._close(pos, ts, pos["last"], reason)

    def _close(self, pos, ts, price, reason):
        sym = pos["symbol"]
        long = pos["side"] == "LONG"
        exit_px = self._slip(sym, price, not long)
        shares = sum(u["shares"] for u in pos["units"])
        sgn = 1 if long else -1
        gross = sgn * sum(u["shares"] * (exit_px - u["entry"]) for u in pos["units"])
        buy_notional = shares * (pos["avg_entry"] if long else exit_px)
        sell_notional = shares * (exit_px if long else pos["avg_entry"])
        cost = _costs(buy_notional, sell_notional)
        net = gross - cost
        self.realized += net
        rec = {"date": str(ts.date()), "time": str(ts.time()), "symbol": sym,
               "side": pos["side"], "units": len(pos["units"]), "shares": shares,
               "avg_entry": round(pos["avg_entry"], 2), "exit": round(exit_px, 2),
               "gross": round(gross, 2), "costs": round(cost, 2), "net": round(net, 2),
               "reason": reason}
        self.closed.append(rec)
        self._log(rec)
        del self.positions[sym]

    def _log(self, rec):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.log_path.exists()
        with open(self.log_path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rec))
            if new:
                w.writeheader()
            w.writerow(rec)
