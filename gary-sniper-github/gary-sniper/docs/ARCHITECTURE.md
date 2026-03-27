# Architecture — Gary Sniper

## Detection Pipeline

```
getSignaturesForAddress (pump.fun program)
    → filter seen sigs
    → getTransaction (jsonParsed)
    → check postTokenBalances for new mints
    → skip non-pump / known addresses
    → verify_pump_token() — bonding curve PDA check
    → fetch metadata: pump.fun API → DexScreener → on-chain fallback
    → callback → execute_buy()
```

## Transaction Execution

```
execute_buy()
    → get mint account info → detect token program (Token / Token-2022)
    → derive ATA with correct program ID
    → build_pump_fun_buy_instruction() — slippage-adjusted
    → create_associated_token_account()
    → send_jito_bundle([ata_ix, buy_ix])
        → dynamic tip: max(config, 1.5× network avg)
        → try 3 Jito endpoints (random rotation)
        → confirm_bundle() — poll getBundleStatuses
        → fallback: send_via_rpc() with skip_preflight
```

## Thread Model

```
Main thread (Streamlit)
    → manages session state
    → calls manage_detector_thread()
    → calls sync_data_to_session_state() every 1s

Detector thread (daemon)
    → runs asyncio event loop
    → monitor_launches_polling() → launch_callback() → execute_buy()
    → writes to thread-safe global buffers (launches, trades, logs)

Streamlit refresh (1s interval)
    → drains detector buffers into session_state
    → updates P/L every 5 refreshes (rate limit protection)
```

## P/L Tracking

```
log_trade_success() → TradeEntry created, saved to trades.json
    ↓
update_trade_pnl() → called on each position monitor refresh
    → win/loss counter updates on sign change (0 crossing)
    → saves to disk if delta > 0.0001 SOL
    ↓
get_analytics_summary() → pulled into Streamlit every refresh
```

## Metadata Fetch Priority

```
1. on-chain Token Metadata Program PDA
2. pump.fun frontend API
3. Solscan public API
4. DexScreener API
5. Fallback: mint address truncated
```
All fetched in parallel via asyncio.gather() with shared httpx client (HTTP/2, connection pooling).

## Config System

```
.env file → Config class (loaded at import)
    ↓
app.py sidebar sliders → save_config_to_env()
    → reads existing .env, updates only changed keys
    → restart required to apply (Streamlit limitation)
```
