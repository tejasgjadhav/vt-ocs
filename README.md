# VT-OCS — Volatility-Targeted ORB-CPPI System

**Status: DESIGN PHASE. No code, no backtest, no live capital. Nothing below is a verified result.**

First response to the SCMHRD brief (Vipul Khandekar, 2026-07-05), acting as Chief
Quantitative Strategist. Everything marked *unverified* must be confirmed before live
deployment. The 5% monthly upside target is an aspirational design goal, not a
probabilistic certainty; the CPPI floor structurally limits — but cannot mathematically
eliminate — monthly losses beyond 5% in gap-down, lower-circuit, or outage scenarios.

---

## 1. Architecture confirmation + Nifty 500 microstructure refinements

The three-layer design (ORB signals → Turtle sizing → CPPI overlay) is coherent and I
confirm it, with these refinements. Each one comes from NSE-specific microstructure:

1. **The tradable universe is not really 500 stocks.** Roughly the bottom half of the
   Nifty 500 fails any honest intraday liquidity filter (average daily traded value too
   low, spreads too wide, 5%/10% price bands). Recommend a hard pre-filter: ADV ≥ ₹25 crore
   and no price band tighter than 20%. Expect a working universe of ~150–250 names. This
   also solves the practical problem that broker websocket feeds cap the number of
   subscribed instruments (*cap per broker unverified — confirm on the chosen broker's
   API docs before assuming 500 simultaneous 1-min streams*).

2. **The "20-period MA" filter is under-specified at 9:30 AM.** On 5-min candles there
   are only 3 intraday periods by 9:30. Define it as a 20-period MA on 5-min candles
   *including the prior session's candles* (rolling across days), or replace it with a
   daily-timeframe trend filter (price vs previous day's close/VWAP). Must be pinned down
   before backtesting — it changes signal counts materially.

3. **"Relative volume vs 20-day average at that time of day"** requires building per-stock
   time-of-day volume curves from 20 days of minute data. That is a real data-engineering
   deliverable, not a one-liner — budget for it in the roadmap (it lives in
   `src/vtocs/data/volume_curves.py`).

4. **Short signals are constrained by the broker's intraday (MIS) list.** Not every
   Nifty 500 stock is shortable intraday; the list changes. The scanner must check the
   broker's MIS-eligible list daily, or short signals will be generated that cannot be
   executed.

5. **Price bands are the CPPI overlay's blind spot.** Many mid-caps in the universe have
   5% or 10% circuit bands. A long position in a stock that hits lower circuit cannot be
   exited at the stop — this is precisely the tail scenario in which the monthly loss can
   exceed 5%. Mitigation (not elimination): cap aggregate exposure to sub-20%-band stocks,
   and treat the 8% single-stock cap as the true worst-case loss unit for those names.

6. **Expiry-day rule needs a current calendar.** Weekly index expiry days and schedules
   have changed more than once (*current weekly expiry schedule unverified — confirm the
   live NSE calendar at build time, do not hardcode a weekday*).

7. **CPPI multiplier semantics must be defined as risk, not notional.** With a 5% cushion
   and multiplier 4, "deployment = 4 × cushion" = 20% of NAV. If that is *notional*
   exposure, the system is nearly idle; if it is *aggregate open risk*, it is far too
   aggressive. Recommended definition: **maximum aggregate stop-loss risk open at any time
   = multiplier × cushion ÷ 20** (i.e., start of month: 4 × 5% / 20 = 1.0% aggregate
   risk-at-stops, shrinking with the cushion). This is a design proposal — the backtest
   calibrates the divisor and multiplier; do not assume equity-CPPI multipliers transfer.

8. **Honest prior evidence from this desk (must not be ignored):** our existing NSE
   intraday system (`~/files/institutional-trader`) forward-paper-tested an ORB/confluence
   family and found a thin ~52–61% directional edge that is roughly breakeven after
   costs, and an earlier index-fade strategy **failed out-of-sample** on 2019–24 data.
   ORB is a widely known, heavily arbitraged pattern. The backtest phase below is a
   genuine go/no-go gate, not a formality. Expect the most likely honest outcome to be
   "edge too thin after costs" and design the process to detect that cheaply.

---

## 2. Prioritized build roadmap (solo builder, part-time honest estimates)

| Phase | Deliverable | Est. | Gate to next phase |
|---|---|---|---|
| 0 | **Data foundation**: 3+ yrs Nifty 500 1-min OHLCV acquired, cleaned, gap-flagged; time-of-day volume curves; corporate-action adjustment | 3–4 wks | Data completeness report ≥ 99% for the filtered universe |
| 1 | **Layer-1 backtest**: ORB + confluence signal engine, event-driven, costs included from day one | 2 wks | Signal counts and gross/net expectancy per trade reported |
| 2 | **Layers 2+3 in backtest**: N-based sizing, pyramiding, exposure caps, CPPI cushion scaling, daily loss limit | 2 wks | Full-system equity curve; worst month/week/drawdown reported |
| 3 | **Robustness**: walk-forward, high-vol + low-vol regime slices, cost/slippage sensitivity (±2× slippage), CPPI multiplier calibration | 2 wks | **GO/NO-GO decision.** Net edge must survive 2× slippage |
| 4 | **Paper trading live loop**: real-time feed, live signals, simulated fills — reuse institutional-trader engine/viewer pattern | 2–3 wks | ≥ 8 weeks of paper results tracking backtest within tolerance |
| 5 | **Execution + compliance**: broker order API, retry logic, kill switch, SEBI algo registration via broker (Algo ID, static IP, 2FA) | 2–4 wks | Broker confirms algo approval; kill-switch fire-drill passes |
| 6 | **Cloud deploy + supervised live**: Mumbai-region VPS, pre-market arm checkpoint, notifications, tiny capital | 1–2 wks | One clean month at minimum size before any scale-up |

Realistic wall-clock for a solo part-time builder: **4–6 months to supervised live**,
of which the paper-trading gate alone is 2 months by design. Phases 0 and 3 are where
projects die honestly; do not compress them.

---

## 3. Repository structure

```
vt-ocs/
├── README.md                  # this document
├── config/
│   ├── params.yaml            # every risk number in one file (see §5)
│   └── universe.csv           # filtered tradable universe, regenerated daily
├── src/vtocs/
│   ├── data/                  # Data Ingestion Agent
│   │   ├── feed.py            #   live websocket 1-min OHLCV
│   │   ├── historical.py      #   daily bars, ATR(20), 20d volume
│   │   ├── volume_curves.py   #   time-of-day relative-volume baselines
│   │   ├── validate.py        #   gap detection, universe admission
│   │   └── liquidity.py       #   ADV / spread / price-band filter
│   ├── signals/               # Signal Scanner Agent
│   │   ├── orb.py             #   opening-range computation
│   │   ├── confluence.py      #   VWAP / MA / rel-volume filters
│   │   └── scanner.py         #   ranked candidate output, 2 PM cutoff
│   ├── risk/                  # Position Sizing + Kill-Switch Agents
│   │   ├── sizing.py          #   N-based size, 0.5–1% risk per trade
│   │   ├── exposure.py        #   8% stock / 25% sector caps
│   │   ├── cppi.py            #   floor, cushion, deployment ceiling
│   │   └── killswitch.py      #   daily loss limit, halt authority
│   ├── execution/             # Execution Agent
│   │   ├── broker.py          #   broker API adapter (single interface)
│   │   ├── orders.py          #   limit orders, retries, fill logging
│   │   └── manager.py         #   pyramiding, trailing stops, 3:15 flat
│   ├── reporting/             # Portfolio Review Agent
│   │   ├── eod.py             #   daily P&L, slippage, signal funnel
│   │   ├── walkforward.py     #   weekly decay check vs backtest
│   │   └── monthly.py         #   NAV curve, Sharpe/Sortino, cost drag
│   └── compliance/            # Compliance Agent
│       └── checks.py          #   pre-market Algo-ID / IP / 2FA checklist
├── backtest/
│   ├── engine.py              # event-driven, all three layers together
│   ├── costs.py               # brokerage, STT, exchange, GST, stamp, slippage
│   └── regimes.py             # high-vol / low-vol period slicing
├── studies/                   # every experiment written up, pass or fail
├── tests/
├── deploy/                    # VPS provisioning notes, service files
└── logs/
```

The seven "agents" in the brief map to modules orchestrated by one scheduler process —
on a solo budget, separate always-on agent processes add failure modes without adding
edge. The kill switch is a module with unconditional authority inside the single event
loop, which is *stronger* than inter-process veto. Engine/viewer separation follows the
proven institutional-trader pattern. The full as-built agent workflow (gate order,
override semantics, agent→module map) is diagrammed in
[docs/agent-workflow.md](docs/agent-workflow.md).

---

## 4. Connector and API setup, in order

1. **Broker + market data: Upstox** (recommended — this desk already runs an Upstox
   data integration and token workflow in institutional-trader; switching brokers throws
   that away). Create an Upstox developer app → API key/secret → OAuth redirect.
   *Alternative: Zerodha Kite Connect (paid subscription). Decision is Open Question #1.*
   ⚠️ Broker API tokens on Indian brokers typically expire daily and require an
   interactive morning login; fully-headless token refresh may violate broker terms
   (*unverified — confirm on the broker's API terms; this materially affects the
   "autonomous cloud" design and may force a manual 8:45 AM arm step, which the
   pre-market confirmation checkpoint conveniently already requires*).
2. **Historical minute data** for the backtest: first test the broker's own historical
   1-min API for depth of lookback (*Upstox/Kite lookback limits unverified — measure,
   don't assume*). If it cannot serve 3 years × Nifty 500, a paid vendor (e.g. TrueData,
   Global Datafeeds) is required — this is a real budget line, Open Question #3.
3. **Live feed test**: subscribe the filtered universe on the broker websocket for a full
   session; measure dropped ticks, reconnect behavior, and the actual instrument cap.
4. **Order API in paper mode first**: build `broker.py` against the order endpoints but
   route to a simulated fill engine until Phase 5. The software should not hold a live
   trading token before then.
5. **SEBI algo compliance via the broker**: register the strategy for an Exchange Algo ID
   through the broker's process, whitelist the static IP, confirm 2FA. Classified
   **white-box** (personal, transparent rules). Offering signals to anyone else — including
   classmates — would require reclassification and Exchange empanelment. *Confirm current
   requirements on the broker's compliance page before every go-live; do not rely on my
   knowledge of SEBI circulars being current.*
6. **Cloud**: AWS ap-south-1 (Mumbai) small instance + Elastic IP (static, for
   whitelisting). But **Phases 0–4 should run on the local Mac at zero cost** — cloud
   spend before a passing backtest is money spent on an unvalidated idea.
7. **Notifications: Telegram bot** — the institutional-trader Telegram alert code is
   directly reusable. Wire halt events, fills, EOD and monthly reports to it.

---

## 5. Risk parameter table (initial — backtest calibrates, config/params.yaml is canonical)

| Parameter | Initial value | Notes |
|---|---|---|
| Risk per trade | **0.5%** of deployed capital | Brief allows up to 1%; earn 1% only after 3 consecutive green months |
| Stop distance | **1.5 N** (N = ATR20) | Backtest 1N–2N; wider stop = smaller size, same rupee risk |
| Pyramiding | Max **+2 units**, each after **+0.5 N** move | All stops to breakeven-or-better once unit 3 is on |
| Single-stock exposure cap | **8%** of capital | Also the honest worst-case loss unit for circuit-band names |
| Single-sector exposure cap | **25%** of capital | Sector map from NSE industry classification |
| Max concurrent positions | **6** | Implied by caps but enforce explicitly; solo operator can't supervise more |
| Entry window | **9:30 AM – 2:00 PM** IST | No new entries after cutoff or on weekly index expiry days |
| Force-flat | **3:15 PM** IST | No overnight carry, no exceptions in v1 |
| Daily loss limit | **1.5%** of capital | Breach → flatten all, block entries, notify — rest of day |
| CPPI monthly floor | **95%** of start-of-month NAV | Reset on the 1st trading day of each month |
| CPPI multiplier | **4** (test 3–5) | Deployment ceiling = multiplier × cushion ÷ 20 as aggregate open risk (see §1.7) |
| Capital preservation mode | NAV ≤ floor → no new positions, tightest stops | Kill-switch authority, notify immediately |
| Liquidity filter | ADV ≥ **₹25 crore**, spread ≤ **10 bps** | Calibrate in Phase 0; excludes ~half the index |
| Backtest slippage assumption | **10 bps/side** large caps, **20 bps/side** mid caps | Plus full Indian cost stack: brokerage, STT, exchange charges, GST, stamp duty. Report gross AND net always |

**Standing disclosure with every performance number:** the 5% monthly target is a
calibrated design goal, not a guarantee; the CPPI floor limits but cannot eliminate
losses beyond 5% under gap-downs, lower circuits, or broker/exchange outages.

---

## 6. Open questions (architecture-changing only)

1. **Broker**: Upstox (reuse existing desk infrastructure) or Zerodha Kite? Determines
   every API adapter, the data feed, and the historical-data fallback.
2. **Starting capital**: the number matters structurally. Below roughly ₹5–10 lakh,
   0.5% risk per trade is ₹2,500–5,000, and fixed costs + slippage consume a thin edge;
   position sizes also interact with the liquidity filter. What is the intended size?
3. **Historical data budget**: if the broker API cannot serve 3 years of Nifty 500
   minute data, is there budget (order of ₹15–30k/yr, *pricing unverified*) for a data
   vendor, or do we shorten the backtest window and say so honestly in every report?
4. **Whose account and whose capital?** Personal single account (white-box, as designed)
   — confirmed? Anything involving other people's money or distributing signals changes
   the compliance architecture entirely.
5. **Paper-trading gate**: I propose hard gates — backtest must survive 2× slippage, then
   ≥ 8 weeks paper tracking backtest within tolerance, before any live rupee. Agreed, or
   do you want different gate criteria? (I will not recommend skipping them.)
