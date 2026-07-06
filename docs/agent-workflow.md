# VT-OCS — Agent Workflow (as built)

The brief specified seven agents as independent processes. The implementation maps
each to a **module** orchestrated by one scheduler (`engine.py` → `Session`), because
on a solo budget separate always-on processes add failure modes without adding edge.
The kill switch keeps unconditional authority as an in-loop gate, which is *stronger*
than an inter-process veto — no code path can open a position while it is halted.

**Paper only — no order is ever sent to any broker.** The 5% monthly target is
aspirational, not guaranteed; the CPPI floor limits but cannot eliminate a >5% monthly
loss under gap-downs, lower circuits, or broker/exchange outages.

```mermaid
flowchart TD
    classDef agent fill:#1f2a44,stroke:#4a5a80,color:#e8ecf5
    classDef gate fill:#4a2b12,stroke:#a8632a,color:#ffe8d0
    classDef data fill:#12312a,stroke:#2a8a6a,color:#d0ffe8
    classDef stop fill:#4a1220,stroke:#c03050,color:#ffd0dc

    START([daemon: weekday 08:55 IST]):::data

    subgraph PRE[Pre-market · runs once ~09:15]
        DI["Data Ingestion Agent<br/>Nifty 500 → liquidity filter → ~150 by ADV<br/>ATR20 · 20d volume · time-of-day curves"]:::agent
        FEED{"Feed?"}:::gate
        KITE["Zerodha Kite Connect<br/>(dormant until .env creds)"]:::data
        YF["Yahoo fallback<br/>delayed · unofficial"]:::data
        COMP["Compliance Agent<br/>Algo-ID · static IP · 2FA checklist<br/>white-box · paper"]:::agent
        ARM["Arm summary → Telegram<br/>universe · NAV · CPPI cushion · ceiling"]:::agent
    end

    subgraph LOOP["Intraday loop · every closed candle · 09:30 → 15:15"]
        MANAGE["Execution Agent — manage open book<br/>gap-aware stops · pyramiding +2 · trail"]:::agent
        KILL{"Kill-Switch Agent<br/>day P&L ≤ −1.5%?"}:::gate
        FLAT{"≥ 15:10 candle?"}:::gate
        WINDOW{"09:30–14:00<br/>& not expiry day?"}:::gate
        SCAN["Signal Scanner Agent · Layer 1<br/>ORB break + 2-of-3 confluence<br/>(VWAP · MA20 · relvol) → ranked"]:::agent
        SIZE["Position Sizing Agent · Layer 2<br/>N-based size · 0.5% risk<br/>stop 1.5N"]:::agent
        CAPS{"Exposure caps<br/>8% stock · 25% sector<br/>· max 6 positions"}:::gate
        CPPI{"CPPI overlay · Layer 3<br/>open risk ≤ mult×cushion/div?<br/>cushion>0?"}:::gate
        OPEN["Execution Agent — open paper position<br/>slippage-adjusted fill · log"]:::agent
    end

    HALT["HALT: flatten all · block new entries<br/>notify → Telegram"]:::stop
    ENDFLAT["Force-flat all @ 15:15<br/>no overnight carry"]:::stop
    EOD["Portfolio Review Agent<br/>EOD: net P&L · signal funnel · NAV<br/>floor · cushion → Telegram + logs/"]:::agent

    START --> DI --> FEED
    FEED -->|creds| KITE --> COMP
    FEED -->|else| YF --> COMP
    COMP --> ARM --> MANAGE

    MANAGE --> KILL
    KILL -->|yes| HALT --> EOD
    KILL -->|no| FLAT
    FLAT -->|yes| ENDFLAT --> EOD
    FLAT -->|no| WINDOW
    WINDOW -->|no| MANAGE
    WINDOW -->|yes| SCAN --> SIZE --> CAPS
    CAPS -->|breach| MANAGE
    CAPS -->|ok| CPPI
    CPPI -->|reject / preservation| MANAGE
    CPPI -->|ok| OPEN --> MANAGE
```

## Agent → module map

| Brief agent | Module(s) | Layer |
|---|---|---|
| Data Ingestion | `data/universe.py`, `data/feed.py` | — |
| Signal Scanner | `signals/scanner.py` | 1 |
| Position Sizing | `risk/manager.py` (`size`, `admit`) | 2 |
| Risk & Kill-Switch | `risk/manager.py` (`check_kill`, `preservation_mode`) | 3 |
| Execution | `execution/paper.py`, `engine.py` (`Session.step`) | 2 |
| Portfolio Review | `reporting/eod.py` | — |
| Compliance & Connectivity | pre-market checklist (design; paper phase informational) | — |

Order of gates each candle is deliberate: **manage existing book → kill switch →
force-flat → entry window → signal → size → exposure caps → CPPI → open**. The kill
switch and force-flat are evaluated *before* any new-entry logic, so a halt or the
15:15 cutoff always wins over a fresh signal.
