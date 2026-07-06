"""Layers 2+3 — Turtle-derived sizing, exposure caps, CPPI overlay, daily kill switch.

Standing disclosure: the 5% monthly target is aspirational; the CPPI floor limits
but cannot eliminate losses beyond 5% (gap risk, lower circuits, outages).
"""
import math


class RiskManager:
    def __init__(self, params, nav, month_start_nav):
        self.p = params
        self.nav = nav
        self.month_start_nav = month_start_nav
        self.day_start_nav = nav
        self.halted = None  # reason string once halted; never un-halts intraday

    # --- CPPI overlay ---
    @property
    def floor(self):
        return self.month_start_nav * self.p["cppi"]["monthly_floor_pct"] / 100.0

    @property
    def cushion(self):
        return max(0.0, self.nav - self.floor)

    @property
    def risk_ceiling(self):
        c = self.p["cppi"]
        return c["multiplier"] * self.cushion / c["deployment_risk_divisor"]

    def preservation_mode(self):
        return self.cushion <= 0

    # --- Layer 2 sizing ---
    def size(self, cand, atr):
        r = self.p["risk"]
        stop_dist = r["stop_atr_multiple"] * atr
        if stop_dist <= 0:
            return None
        risk_rs = self.nav * r["risk_per_trade_pct"] / 100.0
        shares = math.floor(risk_rs / stop_dist)
        max_notional = self.nav * self.p["exposure"]["single_stock_cap_pct"] / 100.0
        shares = min(shares, math.floor(max_notional / cand["price"]))
        if shares < 1:
            return None
        stop = cand["price"] - stop_dist if cand["side"] == "LONG" else cand["price"] + stop_dist
        return {"shares": shares, "stop": stop, "stop_dist": stop_dist,
                "risk_rs": shares * stop_dist}

    def admit(self, cand, sized, book, sector):
        """(ok, reason) — every rejection reason is counted in the EOD report."""
        e = self.p["exposure"]
        if self.halted:
            return False, "halted"
        if self.preservation_mode():
            return False, "cppi_preservation"
        if len(book.positions) >= e["max_concurrent_positions"]:
            return False, "max_positions"
        if book.open_risk() + sized["risk_rs"] > self.risk_ceiling:
            return False, "cppi_ceiling"
        sec_notional = book.sector_notional(sector) + sized["shares"] * cand["price"]
        if sec_notional > self.nav * e["single_sector_cap_pct"] / 100.0:
            return False, "sector_cap"
        return True, ""

    def can_add(self, book, pos):
        """Pyramid adds obey the same halt / preservation / ceiling rules."""
        add_risk = pos["unit_shares"] * abs(pos["last"] - pos["stop"])
        return (not self.halted and not self.preservation_mode()
                and book.open_risk() + add_risk <= self.risk_ceiling)

    # --- Kill-Switch Agent ---
    def check_kill(self, realized_today, unrealized):
        lim = self.day_start_nav * self.p["risk"]["daily_loss_limit_pct"] / 100.0
        if realized_today + unrealized <= -lim and not self.halted:
            self.halted = "daily_loss_limit"
        return self.halted
