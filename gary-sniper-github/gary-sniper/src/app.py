import base58
import streamlit as st
from streamlit_autorefresh import st_autorefresh
import asyncio
import threading
import time
import base64
import struct
import re
from datetime import datetime, timedelta
from dotenv import load_dotenv
import os
import pandas as pd
import plotly.graph_objects as go
from solana.rpc.async_api import AsyncClient
from solana.rpc.api import Client as SyncClient
from solana.rpc.types import TxOpts
from solana.rpc.websocket_api import connect
from solders.pubkey import Pubkey
from solders.keypair import Keypair
from solders.instruction import Instruction, AccountMeta
from solders.compute_budget import set_compute_unit_price, set_compute_unit_limit
from solders.system_program import ID as SYSTEM_PROGRAM
from solders.message import MessageV0
from solders.transaction import VersionedTransaction
from solders.token.associated import get_associated_token_address
from solders.signature import Signature
from solders.rpc.config import RpcTransactionLogsFilterMentions
from hashlib import sha256

# Import our modules
from src.config import Config
from src.thread_manager import initialize_session_state, manage_detector_thread, sync_data_to_session_state, restore_trades_to_session_state
from src.analytics import (
    get_total_pnl, get_analytics_tracker, get_winning_trades, 
    get_losing_trades, get_win_loss_ratio, get_success_rate,
    update_trade_pnl, load_trades
)
from src.config_saver import save_config_to_env
from src.solana_balance import get_pubkey_from_private_key, fetch_and_update_balance
from src.market_data import calculate_position_pnl

# Initialize
initialize_session_state(st)

# Load persisted trades on first run
if 'trades_loaded' not in st.session_state:
    load_trades()
    restore_trades_to_session_state(st)
    st.session_state.trades_loaded = True

if 'pnl_history_data' not in st.session_state:
    st.session_state.pnl_history_data = []

# Page config
st.set_page_config(page_title="Gary Sniper", page_icon="🎯", layout="wide")

# Dark theme CSS
st.markdown("""
<style>
    .stApp { background: linear-gradient(135deg, #0a0118, #1a0b2e); }
    section[data-testid="stSidebar"] { background: rgba(10,1,24,0.95); }
    .metric-card {
        background: rgba(26,11,46,0.8);
        border: 1px solid #4c1d95;
        border-radius: 10px;
        padding: 15px;
        margin: 5px 0;
    }
    .success-text { color: #10b981; }
    .danger-text { color: #ef4444; }
    .stDataFrame { background: rgba(26,11,46,0.5); }
</style>
""", unsafe_allow_html=True)

# ===== SIDEBAR =====
st.sidebar.title("🎯 Gary the Sniper")
st.sidebar.caption("SOLANA Edition")
st.sidebar.divider()

# Controls
col1, col2 = st.sidebar.columns(2)
with col1:
    if st.button("▶ START", use_container_width=True, type="primary"):
        st.session_state.running = True
        st.session_state.initial_balance = st.session_state.sol_balance
        st.toast("🚀 Bot ARMED!")
with col2:
    if st.button("⏹ STOP", use_container_width=True):
        st.session_state.running = False
        st.toast("🛑 Bot STOPPED")

# Wallet
st.sidebar.subheader("💼 Wallet")
wallet = st.sidebar.selectbox(
    "Select Wallet", 
    Config.PRIVATE_KEYS or ["None"], 
    format_func=lambda x: f"{x[:6]}...{x[-4:]}", 
    label_visibility="collapsed"
)
pubkey = get_pubkey_from_private_key(wallet) if wallet != "None" else "N/A"
st.sidebar.code(pubkey[:24] + "..." if len(pubkey) > 24 else pubkey)

# Fetch balance
fetch_and_update_balance(wallet, Config.PRIMARY_RPC)

# Balance display
balance = st.session_state.sol_balance
initial = st.session_state.initial_balance
delta = balance - initial if initial > 0 else 0
delta_str = f"{delta:+.4f}" if delta != 0 else None
st.sidebar.metric("SOL Balance", f"{balance:.4f}", delta_str)

# Mode indicator
mode_emoji = "🧪" if Config.DRY_RUN else "💰"
mode_text = "DRY-RUN" if Config.DRY_RUN else "LIVE"
st.sidebar.markdown(f"**Mode:** {mode_emoji} {mode_text}")

st.sidebar.divider()

# Settings
st.sidebar.subheader("⚙️ Settings")
buy_amt = st.sidebar.number_input("Buy Amount (SOL)", 0.001, 10.0, Config.BUY_AMOUNT, 0.01)
jito_tip = st.sidebar.number_input("Jito Tip (SOL)", 0.0, 1.0, Config.JITO_TIP, 0.001, format="%.4f")

with st.sidebar.expander("🔧 Advanced"):
    dry_run = st.checkbox("Dry-Run Mode", Config.DRY_RUN)
    jitter = st.slider("Buy Jitter (sec)", 0, 10, Config.BUY_JITTER)
    require_creator = st.checkbox("Require Creator Buy", Config.REQUIRE_CREATOR_BUY)
    max_creator = st.slider("Max Creator %", 0.0, 1.0, Config.MAX_CREATOR_SUPPLY, 0.05)

if st.sidebar.button("💾 Save Config", use_container_width=True):
    save_config_to_env(
        buy_amount=buy_amt, 
        buy_jitter=jitter, 
        jito_tip=jito_tip, 
        dry_run=dry_run, 
        require_creator_buy=require_creator,
        max_creator_supply=max_creator
    )
    st.sidebar.success("✓ Config saved! Restart to apply.")

# ===== MAIN AREA =====
st.title("🎯 Gary the SOLANA Sniper")

# Sync data from detector thread
sync_data_to_session_state(st)

# Status bar
status_emoji = "🟢" if st.session_state.running else "🔴"
status_text = "ARMED" if st.session_state.running else "STOPPED"
st.markdown(f"**Status:** {status_emoji} {status_text} | **Mode:** {mode_text} | **Uptime:** {st.session_state.uptime}s")

# Track P/L history
total_pnl = get_total_pnl()
st.session_state.pnl_history_data.append({'ts': datetime.now(), 'pnl': total_pnl})
if len(st.session_state.pnl_history_data) > 500:
    st.session_state.pnl_history_data = st.session_state.pnl_history_data[-500:]

# Metrics row
tracker = get_analytics_tracker()
wins = get_winning_trades()
losses = get_losing_trades()
detected = tracker.tokens_detected
bought = tracker.trade_successes
attempted = tracker.trade_attempts

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("🔍 Detected", detected)
c2.metric("🎯 Attempted", attempted)
c3.metric("✅ Bought", bought)
c4.metric("📊 W/L", get_win_loss_ratio())

pnl_delta = "normal" if total_pnl == 0 else ("normal" if total_pnl > 0 else "inverse")
c5.metric("💰 Total P/L", f"{total_pnl:+.4f} SOL")

# Tabs
tab1, tab2, tab3, tab4 = st.tabs(["🚀 Launches", "📈 Trades", "📊 Analytics", "📝 Log"])

with tab1:
    st.subheader("Recent Token Launches")
    
    if st.session_state.launches:
        # Create dataframe
        df_data = []
        for l in st.session_state.launches[:30]:
            status = l.get("Status", "Detected")
            if "Bought" in status:
                status_emoji = "✅"
            elif "Skip" in status:
                status_emoji = "⏭️"
            else:
                status_emoji = "🔍"
            
            df_data.append({
                "Time": l.get("Time", ""),
                "Token": f"{l.get('Symbol', '???')}",
                "Name": l.get("Name", "Unknown")[:20],
                "MC": l.get("MC", "$0"),
                "Status": f"{status_emoji} {status}",
            })
        
        df = pd.DataFrame(df_data)
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("⏳ Waiting for token launches... Start the bot to begin detection.")

with tab2:
    st.subheader("Trade History")
    
    if st.session_state.trades:
        df_data = []
        for t in st.session_state.trades[:30]:
            pnl = t.get("P/L", 0)
            if pnl > 0:
                pnl_str = f"✅ +{pnl:.4f}"
            elif pnl < 0:
                pnl_str = f"❌ {pnl:.4f}"
            else:
                pnl_str = f"⏳ {pnl:.4f}"
            
            df_data.append({
                "Time": t.get("Time", ""),
                "Token": t.get("Symbol", "???"),
                "Amount": f"{t.get('Amount', 0)} SOL",
                "P/L": pnl_str,
                "Status": t.get("Status", ""),
            })
        
        df = pd.DataFrame(df_data)
        st.dataframe(df, use_container_width=True, hide_index=True)
        
        # Summary
        total_invested = sum(t.get("Amount", 0) for t in st.session_state.trades if not Config.DRY_RUN)
        st.caption(f"Total trades: {len(st.session_state.trades)} | Total P/L: {total_pnl:+.4f} SOL")
    else:
        st.info("📊 No trades yet. Trades will appear here after successful buys.")

with tab3:
    st.subheader("Performance Analytics")
    
    # Time filter
    col1, col2 = st.columns([3, 1])
    with col2:
        period = st.selectbox("Period", ["1H", "1D", "7D", "ALL"], index=1)
    
    hours_map = {"1H": 1, "1D": 24, "7D": 168, "ALL": 99999}
    cutoff = datetime.now() - timedelta(hours=hours_map[period])
    filtered = [d for d in st.session_state.pnl_history_data if d['ts'] >= cutoff]
    
    # Stats
    win_rate = (wins / max(wins + losses, 1)) * 100
    success_rate = get_success_rate()
    
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Win Rate", f"{win_rate:.1f}%")
    c2.metric("Success Rate", f"{success_rate:.1f}%")
    c3.metric("Wins", wins)
    c4.metric("Losses", losses)
    
    # P/L breakdown
    if tracker.trade_pnl:
        profits = sum(p for p in tracker.trade_pnl.values() if p > 0)
        losses_total = abs(sum(p for p in tracker.trade_pnl.values() if p < 0))
        profit_factor = profits / max(losses_total, 0.0001)
        
        c1, c2, c3 = st.columns(3)
        c1.metric("Gross Profit", f"+{profits:.4f} SOL")
        c2.metric("Gross Loss", f"-{losses_total:.4f} SOL")
        c3.metric("Profit Factor", f"{profit_factor:.2f}x")
    
    # Chart
    st.markdown("#### Cumulative P/L Over Time")
    if len(filtered) > 2:
        df = pd.DataFrame(filtered)
        df['ts'] = pd.to_datetime(df['ts'])
        df = df.set_index('ts')
        st.line_chart(df['pnl'], use_container_width=True)
    else:
        st.info("Chart will populate as trades are executed.")
    
    # Trade details
    if tracker.trade_pnl:
        st.markdown("#### Individual Trade P/L")
        rows = []
        for mint, pnl in list(tracker.trade_pnl.items())[-20:]:
            trade = next((t for t in st.session_state.trades if mint[:8] in t.get("Mint", "")), None)
            result = "✅ Win" if pnl > 0 else ("❌ Loss" if pnl < 0 else "➖ Break-even")
            rows.append({
                "Token": trade.get("Symbol", mint[:8]) if trade else mint[:8],
                "P/L (SOL)": f"{pnl:+.4f}",
                "Result": result,
            })
        
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

with tab4:
    st.subheader("Activity Log")
    
    if st.session_state.activity_log:
        # Show last 100 lines
        log_text = "\n".join(st.session_state.activity_log[-100:])
        st.code(log_text, language="text")
        
        if st.button("Clear Log"):
            st.session_state.activity_log = ["Log cleared"]
            st.rerun()
    else:
        st.info("Activity log will appear here...")

# Footer
st.divider()
mode_warning = "⚠️ DRY-RUN MODE - No real trades" if Config.DRY_RUN else "💰 LIVE MODE - Real SOL at risk!"
st.caption(f"{mode_warning} | Never share your private keys")

# Auto-refresh every second
st_autorefresh(interval=1000, key="auto_refresh")

# Update counters
if st.session_state.running:
    st.session_state.uptime += 1

# Manage detector thread
manage_detector_thread(st)