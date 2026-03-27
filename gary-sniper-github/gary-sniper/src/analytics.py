# src/analytics.py
"""
Analytics tracker for trade performance monitoring - FULL RESTORED + OPTIMIZED
"""
import logging
import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional
from datetime import datetime

# Path for trade persistence
TRADES_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "trades.json")

@dataclass
class TradeEntry:
    """Represents a single trade."""
    mint_address: str
    entry_time: datetime
    buy_amount_sol: float
    token_amount: float
    entry_price: float
    status: str = "open"
    pnl_sol: float = 0.0
    is_dry_run: bool = False
    decimals: int = 6

@dataclass
class AnalyticsTracker:
    """Tracks trading analytics and performance metrics."""
    tokens_detected: int = 0
    
    trade_attempts: int = 0
    trade_successes: int = 0
    trade_failures: int = 0
    trade_skipped: int = 0
    
    trade_pnl: Dict[str, float] = field(default_factory=dict)  # Unrealized/realized P/L per mint
    winning_trades: int = 0
    losing_trades: int = 0
    
    trades: Dict[str, TradeEntry] = field(default_factory=dict)
    skip_reasons: Dict[str, str] = field(default_factory=dict)  # mint -> reason
    retry_reasons: Dict[str, List[str]] = field(default_factory=dict)

# Global tracker - single source of truth
_tracker = AnalyticsTracker()

def get_analytics_tracker() -> AnalyticsTracker:
    return _tracker

def log_token_detection(mint_address: str):
    _tracker.tokens_detected += 1
    logging.info(f"[ANALYTICS] Token detected: {mint_address[:8]}")

def log_trade_attempt(mint_address: str):
    _tracker.trade_attempts += 1

def log_trade_success(
    mint_address: str,
    token_amount: float,
    buy_amount_sol: float,
    entry_price: float,
    is_dry_run: bool = False
):
    _tracker.trade_successes += 1
    _tracker.trades[mint_address] = TradeEntry(
        mint_address=mint_address,
        entry_time=datetime.now(),
        buy_amount_sol=buy_amount_sol,
        token_amount=token_amount,
        entry_price=entry_price,
        is_dry_run=is_dry_run
    )
    update_trade_pnl(mint_address, 0.0)  # Start at zero
    save_trades()  # Persist to disk
    logging.info(f"[ANALYTICS] Success: {mint_address[:8]} (+1 buy)")

def log_trade_failure(mint_address: str, reason: str = "Unknown"):
    _tracker.trade_failures += 1
    logging.warning(f"[ANALYTICS] Failure: {mint_address[:8]} - {reason}")

def log_trade_skip(mint_address: str, reason: str):
    _tracker.trade_skipped += 1
    _tracker.skip_reasons[mint_address] = reason
    # Cap dict size
    if len(_tracker.skip_reasons) > 1000:
        # Drop oldest half
        keys = list(_tracker.skip_reasons.keys())[:500]
        for k in keys:
            del _tracker.skip_reasons[k]
    logging.info(f"[ANALYTICS] Skipped: {mint_address[:8]} - {reason}")

def log_retry_reason(mint_address: str, reason: str):
    if mint_address not in _tracker.retry_reasons:
        _tracker.retry_reasons[mint_address] = []
    _tracker.retry_reasons[mint_address].append(reason)
    if len(_tracker.retry_reasons[mint_address]) > 50:
        _tracker.retry_reasons[mint_address] = _tracker.retry_reasons[mint_address][-50:]

def update_trade_pnl(mint_address: str, pnl_sol: float):
    """Update unrealized P/L - called by monitor_position"""
    old_pnl = _tracker.trade_pnl.get(mint_address, 0.0)
    _tracker.trade_pnl[mint_address] = pnl_sol
    
    # Win/loss count only on change from zero (avoid double-count)
    if old_pnl <= 0 < pnl_sol:
        _tracker.winning_trades += 1
    elif old_pnl >= 0 > pnl_sol:
        _tracker.losing_trades += 1
    
    if mint_address in _tracker.trades:
        _tracker.trades[mint_address].pnl_sol = pnl_sol
    
    # Periodically save (only if significant change)
    if abs(pnl_sol - old_pnl) > 0.0001:
        save_trades()
    
    logging.debug(f"[P/L UPDATE] {mint_address[:8]} -> {pnl_sol:+.4f} SOL")

def get_winning_trades() -> int:
    return _tracker.winning_trades

def get_losing_trades() -> int:
    return _tracker.losing_trades

def get_total_pnl() -> float:
    return sum(_tracker.trade_pnl.values())

def get_win_loss_ratio() -> str:
    wins = _tracker.winning_trades
    losses = _tracker.losing_trades
    return f"{wins}/{losses}" if wins + losses > 0 else "0/0"

def get_success_rate() -> float:
    if _tracker.trade_attempts == 0:
        return 0.0
    return round((_tracker.trade_successes / _tracker.trade_attempts) * 100, 2)

def get_total_successful() -> int:
    return _tracker.trade_successes

def get_total_attempted() -> int:
    return _tracker.trade_attempts

def get_total_skipped() -> int:
    return _tracker.trade_skipped

def get_skip_reasons() -> Dict[str, str]:
    return _tracker.skip_reasons.copy()

def get_retry_reasons() -> Dict[str, List[str]]:
    return {k: v[:] for k, v in _tracker.retry_reasons.items()}

def get_win_rate() -> float:
    total = _tracker.winning_trades + _tracker.losing_trades
    if total == 0:
        return 0.0
    return round((_tracker.winning_trades / total) * 100, 2)

def get_analytics_summary() -> Dict[str, Any]:
    return {
        'tokens_detected': _tracker.tokens_detected,
        'trade_attempts': _tracker.trade_attempts,
        'trade_successes': _tracker.trade_successes,
        'trade_failures': _tracker.trade_failures,
        'trade_skipped': _tracker.trade_skipped,
        'winning_trades': _tracker.winning_trades,
        'losing_trades': _tracker.losing_trades,
        'total_pnl': get_total_pnl(),
        'success_rate': get_success_rate(),
        'win_loss_ratio': get_win_loss_ratio(),
        'win_rate': get_win_rate(),
    }

def reset_analytics():
    global _tracker
    _tracker = AnalyticsTracker()
    logging.info("[ANALYTICS] Reset complete")


def save_trades():
    """Save trades to JSON file for persistence across restarts."""
    try:
        trades_data = []
        for mint, trade in _tracker.trades.items():
            trades_data.append({
                'mint_address': trade.mint_address,
                'entry_time': trade.entry_time.isoformat(),
                'buy_amount_sol': trade.buy_amount_sol,
                'token_amount': trade.token_amount,
                'entry_price': trade.entry_price,
                'status': trade.status,
                'pnl_sol': trade.pnl_sol,
                'is_dry_run': trade.is_dry_run,
                'decimals': trade.decimals
            })
        
        with open(TRADES_FILE, 'w') as f:
            json.dump({
                'trades': trades_data,
                'trade_pnl': _tracker.trade_pnl,
                'trade_successes': _tracker.trade_successes,
                'winning_trades': _tracker.winning_trades,
                'losing_trades': _tracker.losing_trades,
            }, f, indent=2)
        
        logging.info(f"[ANALYTICS] Saved {len(trades_data)} trades to {TRADES_FILE}")
        
    except Exception as e:
        logging.error(f"[ANALYTICS] Failed to save trades: {e}")


def load_trades():
    """Load trades from JSON file on startup."""
    global _tracker
    
    if not os.path.exists(TRADES_FILE):
        logging.info("[ANALYTICS] No saved trades found")
        return
    
    try:
        with open(TRADES_FILE, 'r') as f:
            data = json.load(f)
        
        # Restore trades
        for trade_data in data.get('trades', []):
            try:
                trade = TradeEntry(
                    mint_address=trade_data['mint_address'],
                    entry_time=datetime.fromisoformat(trade_data['entry_time']),
                    buy_amount_sol=trade_data['buy_amount_sol'],
                    token_amount=trade_data['token_amount'],
                    entry_price=trade_data['entry_price'],
                    status=trade_data.get('status', 'open'),
                    pnl_sol=trade_data.get('pnl_sol', 0.0),
                    is_dry_run=trade_data.get('is_dry_run', False),
                    decimals=trade_data.get('decimals', 6)
                )
                _tracker.trades[trade.mint_address] = trade
            except Exception as e:
                logging.warning(f"[ANALYTICS] Failed to load trade: {e}")
        
        # Restore P/L data
        _tracker.trade_pnl = data.get('trade_pnl', {})
        _tracker.trade_successes = data.get('trade_successes', 0)
        _tracker.winning_trades = data.get('winning_trades', 0)
        _tracker.losing_trades = data.get('losing_trades', 0)
        
        logging.info(f"[ANALYTICS] Loaded {len(_tracker.trades)} trades from {TRADES_FILE}")
        
    except Exception as e:
        logging.error(f"[ANALYTICS] Failed to load trades: {e}")