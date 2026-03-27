# 🎯 Gary — Solana Memecoin Sniper Bot

A production-grade Solana sniper bot with a live Streamlit dashboard, built to detect and trade new pump.fun token launches in real time.

> Built by [@BlockchainBail](https://x.com/BlockchainBail)

---

## What It Does

Gary monitors the Solana blockchain for new pump.fun token launches, applies anti-rug filters, executes buys via Jito MEV bundles, and tracks P/L across all positions — all surfaced through a live Streamlit dashboard.

---

## Architecture

```
Blockchain (Solana / pump.fun)
        ↓
   detector.py          ← polls getSignaturesForAddress, verifies pump tokens
        ↓
   filters.py           ← anti-rug checks (creator supply, blacklist, dev wallet)
        ↓
   trader.py            ← builds + sends buy instruction
        ↓
   jito_bundle.py       ← submits via Jito MEV bundle (5 endpoints, RPC fallback)
        ↓
   analytics.py         ← tracks P/L, win rate, trade history (persisted to JSON)
        ↓
   app.py               ← Streamlit dashboard, live refresh, config editor
```

---

## Key Modules

### `detector.py`
- Polls pump.fun program via `getSignaturesForAddress` RPC
- Verifies tokens via bonding curve PDA derivation
- Falls back through pump.fun API → DexScreener → on-chain metadata
- Thread-safe launch buffers for UI sync
- Configurable stop/reset signals

### `trader.py`
- Detects token program (Token vs Token-2022) from mint account owner
- Derives ATA with correct program ID
- Builds pump.fun buy instruction with slippage control
- Sends via Jito bundle with ATA creation bundled
- Dry-run mode — full simulation without spending SOL

### `jito_bundle.py`
- Dynamic tip calculation — max(config tip, 1.5× network average)
- Rotates across 5 Jito block engine endpoints globally
- Polls bundle status for confirmation
- Auto-falls back to direct RPC send on Jito failure

### `analytics.py`
- Full trade lifecycle tracking: detected → attempted → bought → P/L
- Persists trade history to `trades.json` across restarts
- Win/loss ratio, profit factor, per-position P/L
- Global singleton tracker, thread-safe updates

### `advanced_detection.py`
- Raydium AMM pool monitoring (Initialize instruction parsing)
- Serum InitializeMarket instruction decoder
- Jupiter routing update monitor
- Orca Whirlpool event listener
- Geyser subscription framework

### `streaming.py`
- ShredStream / SlotStream WebSocket connections
- Sub-slot data feeds for early detection
- Graceful fallback to polling if streams unavailable

### `token_metadata.py`
- Parallel metadata fetch: pump.fun API + Solscan + DexScreener
- On-chain Token Metadata Program parsing as primary source
- HTTP/2 connection pooling via shared `httpx.AsyncClient`
- In-memory cache with size management

### `app.py` (Streamlit Dashboard)
- Live SOL balance with delta from session start
- Tabs: Launches / Trades / Analytics / Log
- Cumulative P/L chart over time
- Profit factor, win rate, gross profit/loss breakdown
- Config editor — buy amount, jitter, Jito tip, dry-run toggle
- Auto-refresh every 1 second

---

## Stack

| Layer | Tech |
|---|---|
| Language | Python 3.11+ |
| Blockchain | Solana (pump.fun, Jito, Raydium) |
| RPC | solana-py, solders |
| MEV | Jito block engine bundles |
| Dashboard | Streamlit + Plotly |
| HTTP | httpx (HTTP/2, connection pooling) |
| Async | asyncio + threading |

---

## Configuration

All settings loaded from `.env`:

```env
PRIMARY_RPC=https://...
FALLBACK_RPC=https://...
PRIVATE_KEYS=your_base58_key
BUY_AMOUNT=0.05
JITO_TIP=0.01
BUY_JITTER=0
TAKE_PROFIT_TIERS=2,5,10
TRAILING_STOP_PCT=20
MAX_CREATOR_SUPPLY=0.10
REQUIRE_CREATOR_BUY=false
DRY_RUN=true
LOG_LEVEL=INFO
```

**Start in dry-run mode first. Never trade with funds you can't afford to lose.**

---

## Running

```bash
pip install -r requirements.txt

# CLI mode
python main.py

# Dashboard mode
streamlit run app.py
```

---

## Security

- Private keys loaded from `.env` only — never hardcoded
- `.env` is gitignored
- Dry-run mode enabled by default
- Reentrancy not applicable (off-chain), but all RPC calls are async-safe

---

## Author

Built by [@BlockchainBail](https://x.com/BlockchainBail) — part of the Cheshire Whales / OdenNetworkXR ecosystem.
