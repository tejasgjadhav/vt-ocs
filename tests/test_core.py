"""Exercise the branches Friday's replay didn't hit: stop-out, gap-through-stop,
pyramiding + breakeven + trail, kill switch, CPPI ceiling. Run:
    PYTHONPATH=src .venv/bin/python tests/test_core.py
"""
import datetime as dt

import pandas as pd

from vtocs.config import IST, load_params
from vtocs.execution.paper import PaperBook
from vtocs.risk.manager import RiskManager

P = load_params()
UNI = pd.DataFrame([{"symbol": "X", "sector": "S", "close": 100.0, "atr20": 2.0,
                     "adv_cr": 200.0, "slip_bps": 10}])
TS = dt.datetime(2026, 7, 3, 10, 0, tzinfo=IST)
LOG = __import__("pathlib").Path("/tmp/vtocs_test_trades.csv")


def candle(o, h, l, c, v=1000):
    return pd.Series({"open": o, "high": h, "low": l, "close": c, "volume": v})


def new_book_pos(side="LONG"):
    book = PaperBook(P, UNI, LOG)
    risk = RiskManager(P, 1_000_000, 1_000_000)
    cand = {"symbol": "X", "side": side, "price": 100.0, "time": TS}
    sized = risk.size(cand, atr=2.0)  # stop_dist = 3.0
    assert sized and sized["shares"] >= 1
    book.open_position(cand, sized, "S", 2.0)
    return book, risk, sized


# 1) stop-out: long from ~100, stop ~97; candle low pierces stop → exit at stop
book, risk, sized = new_book_pos()
assert abs(book.positions["X"]["stop"] - 97.0) < 0.01
book.on_candle("X", TS, candle(99, 99.5, 96.5, 96.8), risk)
assert "X" not in book.positions and book.closed[-1]["reason"] == "stop"
assert book.closed[-1]["exit"] < 97.01  # at/below stop after slippage

# 2) gap through stop fills at the open, not the stop
book, risk, _ = new_book_pos()
book.on_candle("X", TS, candle(95, 96, 94, 95.5), risk)
assert book.closed[-1]["exit"] < 95.01, "gap must fill at open, not stop"

# 3) pyramiding: +1 (add trigger = entry+0.5*atr), second add, breakeven, trail
book, risk, _ = new_book_pos()
pos = book.positions["X"]
e0 = pos["units"][0]["entry"]
book.on_candle("X", TS, candle(100.5, 101.3, 100.4, e0 + 1.1), risk)   # ≥ e0+1.0 → add 1
assert pos["adds"] == 1 and len(pos["units"]) == 2
e1 = pos["units"][1]["entry"]
book.on_candle("X", TS, candle(101.2, 102.5, 101.1, e1 + 1.1), risk)   # add 2 → breakeven+
assert pos["adds"] == 2 and len(pos["units"]) == 3
assert pos["stop"] >= pos["avg_entry"] - 1e-9, "stop must be breakeven or better"
old_stop = pos["stop"]
book.on_candle("X", TS, candle(103, 108, 103, 107.5), risk)            # trail from best
assert pos["stop"] >= old_stop and pos["stop"] >= 108 - 3.0 - 1e-9

# 4) kill switch: big unrealized loss halts and blocks admits
risk2 = RiskManager(P, 1_000_000, 1_000_000)
assert risk2.check_kill(0, -20_000) == "daily_loss_limit"
cand = {"symbol": "X", "side": "LONG", "price": 100.0, "time": TS}
sized2 = risk2.size(cand, 2.0)
ok, why = risk2.admit(cand, sized2, PaperBook(P, UNI, LOG), "S")
assert not ok and why == "halted"

# 5) CPPI: at floor → preservation mode; ceiling blocks risk beyond mult*cushion/div
risk3 = RiskManager(P, 950_000, 1_000_000)
assert risk3.preservation_mode()
risk4 = RiskManager(P, 1_000_000, 1_000_000)
assert abs(risk4.risk_ceiling - 4 * 50_000 / 10) < 1e-6  # ₹20,000

print("all core branch tests passed")
