# src/thread_manager.py
"""
Thread management utilities for the Streamlit app
"""
import threading
import asyncio
from datetime import datetime
import random
import time
from src.config import Config
from src.analytics import (
    log_token_detection,
    get_skip_reasons,
    get_analytics_summary,
    get_success_rate,
    get_total_successful,
    get_total_attempted,
    get_total_skipped,
    get_analytics_tracker,
    update_trade_pnl
)

# Global state with locks
launches_lock = threading.Lock()
global_launches = []

log_lock = threading.Lock()
global_log = []

trades_lock = threading.Lock()
global_trades = []

recently_processed = set()
recently_processed_lock = threading.Lock()

skip_reasons_cache = {}
skip_reasons_lock = threading.Lock()

bot_running = False


def initialize_session_state(st):
    """Initialize session state variables."""
    defaults = {
        'authenticated': True,
        'launches': [],
        'trades': [],
        'pnl_history': [0],
        'activity_log': ["Bot initialized"],
        'running': False,
        'detector_started': False,
        'detector_thread': None,
        'sol_balance': 0.0,
        'portfolio_value': 0.0,
        'block': 0,
        'uptime': 0,
        'jito_tip': Config.JITO_TIP,
        'initial_balance': 0.0,
        'last_balance_check': 0.0,
        'actual_invested': 0.0,
    }
    
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def restore_trades_to_session_state(st):
    """Restore trades from analytics tracker to session state."""
    tracker = get_analytics_tracker()
    
    if not tracker.trades:
        return
    
    existing_mints = {t.get("Mint") for t in st.session_state.trades}
    
    for mint, trade in tracker.trades.items():
        if mint not in existing_mints:
            st.session_state.trades.append({
                "Time": trade.entry_time.strftime("%H:%M:%S"),
                "Symbol": f"{mint[:4]}...{mint[-4:]}",
                "Mint": mint,
                "Amount": trade.buy_amount_sol,
                "Status": "✅ Bought" if not trade.is_dry_run else "🧪 Simulated",
                "P/L": trade.pnl_sol,
                "is_dry_run": trade.is_dry_run
            })


def add_launch(launch_dict: dict):
    """Thread-safe append to global launches"""
    with launches_lock:
        global_launches.append(launch_dict)
        if len(global_launches) > 300:  # Tighter cap for speed
            global_launches.pop(0)


def add_trade(trade_dict: dict):
    """Thread-safe append to global trades"""
    with trades_lock:
        global_trades.append(trade_dict)
        if len(global_trades) > 300:
            global_trades.pop(0)


def add_log(message: str):
    """Thread-safe append to global log"""
    with log_lock:
        timestamp = datetime.now().strftime("%H:%M:%S")
        global_log.append(f"[{timestamp}] {message}")
        if len(global_log) > 400:
            global_log.pop(0)


def set_skip_reason(mint: str, reason: str):
    with skip_reasons_lock:
        skip_reasons_cache[mint] = reason
        if len(skip_reasons_cache) > 500:
            # Drop oldest
            keys = list(skip_reasons_cache.keys())[:200]
            for k in keys:
                del skip_reasons_cache[k]


def manage_detector_thread(st):
    """Start/stop the detector thread based on running state"""
    if st.session_state.running and not st.session_state.detector_started:
        st.session_state.detector_started = True
        print("[MANAGER] Starting detector thread")
        add_log("[MANAGER] Starting detector thread")

        def run_detector():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            # Import here to avoid circular import
            from src.detector import monitor_launches
            from src.trader import execute_buy

            async def launch_callback(mint_address: str, creator_address: str, launch_data: dict):
                # Execute buy (monitoring auto-starts on success)
                await execute_buy(mint_address, creator_address, launch_data)

            try:
                loop.run_until_complete(monitor_launches(launch_callback))
            except Exception as e:
                print(f"[DETECTOR THREAD ERROR] {e}")
                add_log(f"[DETECTOR THREAD ERROR] {e}")
                import traceback
                traceback.print_exc()

        thread = threading.Thread(target=run_detector, daemon=True)
        thread.start()
        st.session_state.detector_thread = thread

    elif not st.session_state.running and st.session_state.detector_started:
        print("[MANAGER] Stopping detector thread")
        add_log("[MANAGER] Stopping detector thread")
        
        # Signal the detector to stop
        from src.detector import stop_detector
        stop_detector()
        
        st.session_state.detector_started = False
        st.session_state.detector_thread = None


def sync_data_to_session_state(st):
    """Sync global buffers to Streamlit session_state - called every refresh"""
    # Import detector buffers here to avoid circular import
    from src.detector import get_detector_launches, get_detector_logs
    from src.analytics import get_analytics_summary
    
    # Pull from detector buffers first
    detector_launches = get_detector_launches()
    detector_logs = get_detector_logs()
    
    # Add detector data to global buffers
    with launches_lock:
        global_launches.extend(detector_launches)
    with log_lock:
        global_log.extend(detector_logs)
    
    # Sync launches
    with launches_lock:
        if global_launches:
            for launch in reversed(global_launches):  # Newest first
                st.session_state.launches.insert(0, launch)
            global_launches.clear()
            st.session_state.launches = st.session_state.launches[:150]

    # Sync trades
    with trades_lock:
        if global_trades:
            for trade in reversed(global_trades):
                # Update or insert
                matched = False
                for existing in st.session_state.trades:
                    if existing.get("Mint") == trade.get("Mint"):
                        existing.update(trade)
                        matched = True
                        break
                if not matched:
                    st.session_state.trades.insert(0, trade)
            global_trades.clear()
            st.session_state.trades = st.session_state.trades[:150]

    # Sync logs
    with log_lock:
        if global_log:
            st.session_state.activity_log.extend(global_log)
            global_log.clear()
            st.session_state.activity_log = st.session_state.activity_log[-400:]
    
    # Update P/L for open positions (every 5 refreshes to avoid rate limits)
    if 'pnl_update_counter' not in st.session_state:
        st.session_state.pnl_update_counter = 0
    st.session_state.pnl_update_counter += 1
    
    if st.session_state.pnl_update_counter >= 5:
        st.session_state.pnl_update_counter = 0
        update_positions_pnl_sync(st)
    
    # Sync analytics summary to session state
    analytics = get_analytics_summary()
    st.session_state.analytics = analytics


def update_positions_pnl_sync(st):
    """Update P/L for all positions synchronously"""
    try:
        tracker = get_analytics_tracker()
        if not tracker.trades:
            return
        
        # Run async update in a new event loop
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        try:
            loop.run_until_complete(update_positions_pnl_async(st, tracker))
        finally:
            loop.close()
            
    except Exception as e:
        print(f"[PNL UPDATE ERROR] {e}")


async def update_positions_pnl_async(st, tracker):
    """Async P/L update for all positions"""
    from solana.rpc.async_api import AsyncClient
    from solders.pubkey import Pubkey
    from solders.keypair import Keypair
    from src.market_data import calculate_position_pnl
    
    try:
        client = AsyncClient(Config.PRIMARY_RPC)
        
        # Get wallet
        keypair = Keypair.from_base58_string(Config.PRIVATE_KEYS[0])
        wallet = keypair.pubkey()
        
        total_pnl = 0.0
        
        for mint_address, trade in tracker.trades.items():
            try:
                mint = Pubkey.from_string(mint_address)
                pnl, current_value, token_balance = await calculate_position_pnl(
                    client, mint, wallet, trade.buy_amount_sol
                )
                
                # Update analytics
                update_trade_pnl(mint_address, pnl)
                total_pnl += pnl
                
                # Also update the trade in session state
                for t in st.session_state.trades:
                    if t.get("Mint") == mint_address:
                        t["P/L"] = pnl
                        if pnl > 0:
                            t["PnL_Status"] = "Profit"
                        elif pnl < 0:
                            t["PnL_Status"] = "Loss"
                        break
                        
            except Exception as e:
                print(f"[PNL] Error for {mint_address[:8]}: {e}")
        
        await client.close()
        
    except Exception as e:
        print(f"[PNL ASYNC ERROR] {e}")