"""VT-OCS engine — one Session code path shared by replay validation and the live
paper daemon, so a passing replay genuinely exercises the code that trades Monday.

Modes:
  python -m vtocs.engine --build-universe
  python -m vtocs.engine --replay 2026-07-03
  python -m vtocs.engine --daemon          (launchd runs this)
"""
import argparse
import datetime as dt
import json
import sys
import time
import traceback

from .config import IST, ROOT, load_params
from .data.feed import get_feed
from .data.universe import UNIVERSE_CSV, build_universe, load_universe
from .execution.paper import PaperBook
from .notify import telegram
from .reporting import eod
from .risk.manager import RiskManager
from .signals.scanner import DayScanner

STATE = ROOT / "data" / "state" / "state.json"
ENTRY_FIRST = dt.time(9, 30)   # candle starting 9:30 closes 9:35 — first eligible
ENTRY_LAST = dt.time(13, 55)   # candle must CLOSE by the 14:00 cutoff
FLAT_TIME = dt.time(15, 10)    # candle starting 15:10 closes 15:15 — force flat


def load_state(params):
    if STATE.exists():
        return json.loads(STATE.read_text())
    nav = params["capital"]["paper_start_nav"]
    return {"nav": nav, "month": None, "month_start_nav": nav}


def save_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=2))


def month_rollover(st, day):
    m = day.strftime("%Y-%m")
    if st["month"] != m:
        st["month"] = m
        st["month_start_nav"] = st["nav"]


def expiry_days():
    f = ROOT / "config" / "expiry_days.txt"
    if not f.exists():
        return set()
    return {l.strip() for l in f.read_text().splitlines()
            if l.strip() and not l.startswith("#")}


class Session:
    """One trading day, driven candle-close by candle-close."""

    def __init__(self, params, universe, history, risk, log_path=None):
        self.p = params
        self.meta = {r["symbol"]: r for _, r in universe.iterrows()}
        self.scanner = DayScanner(params, history)
        self.risk = risk
        self.book = PaperBook(params, universe, log_path) if log_path \
            else PaperBook(params, universe)
        self.signals_seen = 0
        self.taken = []
        self.attempted = set()   # one entry attempt per symbol per day
        self.no_entries = False  # expiry-day block

    def step(self, today, t):
        """Process the candle starting at t (must be fully closed)."""
        for sym in list(self.book.positions):
            df = today.get(sym)
            if df is not None and t in df.index:
                self.book.on_candle(sym, t, df.loc[t], self.risk)

        if self.risk.check_kill(self.book.realized, self.book.unrealized()):
            if self.book.positions:
                self.book.flatten_all(t, "kill_switch")
            return

        if t.time() >= FLAT_TIME:
            if self.book.positions:
                self.book.flatten_all(t, "eod_flat")
            return

        if self.no_entries or not (ENTRY_FIRST <= t.time() <= ENTRY_LAST):
            return

        cands = []
        for sym, df in today.items():
            if sym in self.attempted or sym in self.book.positions or t not in df.index:
                continue
            c = self.scanner.scan_candle(sym, df, t)
            if c:
                cands.append(c)
        self.signals_seen += len(cands)
        for cand in sorted(cands, key=lambda x: -x["confidence"]):
            sym = cand["symbol"]
            self.attempted.add(sym)
            atr = float(self.meta[sym]["atr20"])
            sized = self.risk.size(cand, atr)
            if not sized:
                self.book.rejections["size_zero"] = self.book.rejections.get("size_zero", 0) + 1
                continue
            ok, why = self.risk.admit(cand, sized, self.book, self.meta[sym]["sector"])
            if not ok:
                self.book.rejections[why] = self.book.rejections.get(why, 0) + 1
                continue
            self.book.open_position(cand, sized, self.meta[sym]["sector"], atr)
            self.taken.append(cand)


def _split_day(data, day):
    history, today = {}, {}
    for s, df in data.items():
        tmask = [ts.date() == day for ts in df.index]
        hmask = [ts.date() < day for ts in df.index]
        tdf, hdf = df[tmask], df[hmask]
        if len(tdf) >= 4:
            today[s] = tdf
        if not hdf.empty:
            history[s] = hdf
    return history, today


def run_replay(date_str):
    params = load_params()
    day = dt.date.fromisoformat(date_str)
    if not UNIVERSE_CSV.exists():
        print("[replay] no universe.csv — building…")
        build_universe()
    universe = load_universe()
    feed = get_feed()
    syms = list(universe["symbol"])
    print(f"[replay] fetching 5m data for {len(syms)} symbols via {feed.name}…")
    data = feed.get_5m(syms, days=35)
    history, today = _split_day(data, day)
    if not today:
        sys.exit(f"[replay] no candles for {day} — holiday, weekend, or feed problem")
    st = load_state(params)  # replay never saves state
    month_rollover(st, day)
    risk = RiskManager(params, st["nav"], st["month_start_nav"])
    sess = Session(params, universe, history, risk,
                   log_path=ROOT / "studies" / f"replay_{day}_trades.csv")
    for t in sorted({ts for df in today.values() for ts in df.index}):
        sess.step(today, t)
    if sess.book.positions:
        sess.book.flatten_all(sorted({ts for df in today.values() for ts in df.index})[-1],
                              "eod_safety")
    nav_after = st["nav"] + sess.book.realized
    rep = eod.render(day, feed.name + " [REPLAY]", len(today), sess, risk, nav_after)
    out = ROOT / "studies" / f"replay_{day}.md"
    out.write_text(rep)
    print(rep)
    print(f"[replay] saved {out}")


def run_live_day(params):
    now = dt.datetime.now(IST)
    day = now.date()
    st = load_state(params)
    month_rollover(st, day)
    save_state(st)

    print(f"[{now:%F %H:%M}] premarket: building universe…", flush=True)
    try:
        universe = build_universe()
    except Exception as e:
        print(f"[premarket] universe build failed ({e}); using last universe.csv")
        universe = load_universe()
    feed = get_feed()
    syms = list(universe["symbol"])
    hist_raw = feed.get_5m(syms, days=30)
    history = {s: df[[ts.date() < day for ts in df.index]] for s, df in hist_raw.items()}

    risk = RiskManager(params, st["nav"], st["month_start_nav"])
    sess = Session(params, universe, history, risk)
    if str(day) in expiry_days():
        sess.no_entries = True

    pre = (f"VT-OCS armed (PAPER) {day}\n"
           f"feed: {feed.name}\nuniverse: {len(syms)} symbols\n"
           f"NAV ₹{st['nav']:,.0f} · floor ₹{risk.floor:,.0f} · cushion ₹{risk.cushion:,.0f}\n"
           f"risk ceiling ₹{risk.risk_ceiling:,.0f} · entries blocked: {sess.no_entries}\n"
           f"(paper mode auto-arms; a live-capital build must gate on explicit confirmation)")
    print(pre, flush=True)
    telegram(pre)

    done = set()
    halt_notified = False
    today = {}
    while True:
        now = dt.datetime.now(IST)
        if now.time() >= dt.time(15, 25):
            break
        if now.time() < dt.time(9, 21):
            time.sleep(60)
            continue
        try:
            data = feed.get_5m(syms, days=1)
            today = {s: df[[ts.date() == day for ts in df.index]] for s, df in data.items()}
        except Exception as e:
            print(f"[live] fetch error: {e}", flush=True)
            time.sleep(60)
            continue
        new_times = sorted({ts for df in today.values() for ts in df.index
                            if ts not in done
                            and ts + dt.timedelta(minutes=5, seconds=15) <= now})
        for t in new_times:
            sess.step(today, t)
            done.add(t)
        if risk.halted and not halt_notified:
            halt_notified = True
            msg = f"VT-OCS HALT: {risk.halted} — all paper positions flattened, no new entries today"
            print(msg, flush=True)
            telegram(msg)
        time.sleep(90)

    if sess.book.positions:  # safety net if the 15:10 candle never arrived
        sess.book.flatten_all(dt.datetime.now(IST), "eod_safety")
    st["nav"] += sess.book.realized
    save_state(st)
    rep = eod.render(day, feed.name, len(today) or len(syms), sess, risk, st["nav"])
    (ROOT / "logs" / f"eod_{day}.md").write_text(rep)
    print(rep, flush=True)
    telegram(rep[:3500])


def run_daemon():
    params = load_params()
    print(f"[daemon] VT-OCS paper engine up, {dt.datetime.now(IST):%F %H:%M} IST", flush=True)
    last_done = None
    while True:
        now = dt.datetime.now(IST)
        in_window = dt.time(8, 55) <= now.time() <= dt.time(15, 25)
        if now.weekday() >= 5 or last_done == now.date() or not in_window:
            time.sleep(300)
            continue
        try:
            run_live_day(params)
            last_done = now.date()
        except Exception as e:
            traceback.print_exc()
            telegram(f"VT-OCS engine error: {e} — retrying in 15 min")
            time.sleep(900)


def main():
    ap = argparse.ArgumentParser(description="VT-OCS paper trading engine")
    ap.add_argument("--replay", metavar="YYYY-MM-DD", help="simulate a past session")
    ap.add_argument("--daemon", action="store_true", help="live paper loop (launchd)")
    ap.add_argument("--build-universe", action="store_true")
    a = ap.parse_args()
    if a.build_universe:
        u = build_universe()
        print(u.head(15).to_string())
        print(f"{len(u)} symbols in universe")
    elif a.replay:
        run_replay(a.replay)
    elif a.daemon:
        run_daemon()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
