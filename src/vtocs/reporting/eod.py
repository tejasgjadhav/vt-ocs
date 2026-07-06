"""Portfolio Review Agent, step 1 — end-of-day report."""

DISCLAIMER = ("PAPER TRADING — no orders were sent to any broker. The 5% monthly "
              "upside is a calibrated target, not a guarantee; the CPPI floor limits "
              "but cannot eliminate a >5% monthly loss (gap risk, lower circuits, "
              "exchange/broker outages). Spread/price-band filters inactive on the "
              "fallback feed. Cost rates unverified against current Zerodha charges.")


def render(day, feed_name, universe_n, session, risk, nav_after):
    book = session.book
    gross = sum(t["gross"] for t in book.closed)
    costs = sum(t["costs"] for t in book.closed)
    wins = [t for t in book.closed if t["net"] > 0]
    lines = [
        f"# VT-OCS EOD — {day}", "",
        f"- Feed: **{feed_name}**",
        f"- Universe: {universe_n} symbols",
        f"- Signals: {session.signals_seen} generated · {len(session.taken)} taken · "
        f"{sum(book.rejections.values())} rejected {dict(book.rejections) or ''}",
        f"- Trades closed: {len(book.closed)} ({len(wins)} wins)",
        f"- Gross P&L: ₹{gross:,.0f}   Costs: ₹{costs:,.0f}   **Net: ₹{book.realized:,.0f}**",
        f"- NAV: ₹{nav_after:,.0f} · floor ₹{risk.floor:,.0f} · "
        f"cushion ₹{max(0.0, nav_after - risk.floor):,.0f}",
        f"- Halt: {risk.halted or 'none'}", "",
    ]
    if book.closed:
        lines.append("| time | symbol | side | units | shares | entry | exit | net ₹ | reason |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for t in book.closed:
            lines.append(f"| {t['time']} | {t['symbol']} | {t['side']} | {t['units']} "
                         f"| {t['shares']} | {t['avg_entry']} | {t['exit']} "
                         f"| {t['net']} | {t['reason']} |")
        lines.append("")
    lines += ["---", DISCLAIMER, ""]
    return "\n".join(lines)
