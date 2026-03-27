"""
detector.py - Fixed with pump.fun token filtering
"""
import asyncio
import logging
import requests
import struct
import threading
from solders.pubkey import Pubkey
from src.config import Config
from src.analytics import log_token_detection

PUMP_FUN_PROGRAM = Config.PUMP_FUN_PROGRAM
METADATA_PROGRAM = Pubkey.from_string("metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s")
seen_mints = set()

# Detector buffers for UI sync
_detector_launches = []
_detector_launches_lock = threading.Lock()
_detector_logs = []
_detector_logs_lock = threading.Lock()

# Stop signal for detector
_stop_signal = False
_stop_lock = threading.Lock()


def stop_detector():
    """Signal the detector to stop."""
    global _stop_signal
    with _stop_lock:
        _stop_signal = True
        print("[DETECTOR] Stop signal received")


def reset_detector():
    """Reset the detector stop signal."""
    global _stop_signal
    with _stop_lock:
        _stop_signal = False


def is_detector_stopped():
    """Check if detector should stop."""
    with _stop_lock:
        return _stop_signal


def get_detector_launches():
    """Return and clear buffered launches for UI consumption."""
    global _detector_launches
    with _detector_launches_lock:
        launches = _detector_launches.copy()
        _detector_launches.clear()
        return launches


def get_detector_logs():
    """Return and clear buffered logs for UI consumption."""
    global _detector_logs
    with _detector_logs_lock:
        logs = _detector_logs.copy()
        _detector_logs.clear()
        return logs


def _add_detector_launch(launch_data):
    """Add a launch to the detector buffer."""
    with _detector_launches_lock:
        _detector_launches.append(launch_data)


def _add_detector_log(message):
    """Add a log message to the detector buffer."""
    with _detector_logs_lock:
        _detector_logs.append(message)

SKIP_ADDRESSES = {
    "So11111111111111111111111111111111111111112",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}


async def fetch_pump_api(mint_str: str) -> dict:
    result = {"name": None, "symbol": None, "uri": None, "mc": "$0", "found": False, "creator": None}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            url = f"https://frontend-api.pump.fun/coins/{mint_str}"
            resp = await client.get(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
            
            if resp.status_code == 200:
                data = resp.json()
                if data and (data.get("mint") or data.get("name")):
                    result["found"] = True
                    result["name"] = data.get("name", "").strip() or None
                    result["symbol"] = data.get("symbol", "").strip() or None
                    result["uri"] = data.get("image_uri", "") or data.get("uri", "") or None
                    result["creator"] = data.get("creator", "") or None
                    
                    mc = data.get("usd_market_cap") or data.get("market_cap", 0)
                    if mc:
                        mc = float(mc)
                        if mc >= 1_000_000:
                            result["mc"] = f"${mc/1_000_000:.1f}M"
                        elif mc >= 1_000:
                            result["mc"] = f"${mc/1_000:.1f}K"
                        elif mc > 0:
                            result["mc"] = f"${mc:.0f}"
                    
                    print(f"[PUMP API] OK: {result['symbol']} - {result['name']}")
    except Exception as e:
        print(f"[PUMP API] {type(e).__name__}")
    return result


async def fetch_dexscreener(mint_str: str) -> dict:
    result = {"name": None, "symbol": None, "mc": "$0"}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"https://api.dexscreener.com/latest/dex/tokens/{mint_str}")
            if resp.status_code == 200:
                data = resp.json()
                pairs = data.get("pairs", [])
                if pairs:
                    pair = pairs[0]
                    token = pair.get("baseToken", {})
                    result["name"] = token.get("name")
                    result["symbol"] = token.get("symbol")
                    mc = pair.get("marketCap", 0) or pair.get("fdv", 0)
                    if mc:
                        if mc >= 1_000_000:
                            result["mc"] = f"${mc/1_000_000:.1f}M"
                        elif mc >= 1_000:
                            result["mc"] = f"${mc/1_000:.1f}K"
                        elif mc > 0:
                            result["mc"] = f"${mc:.0f}"
                    if result["name"]:
                        print(f"[DEXSCR] OK: {result['symbol']} - {result['name']}")
    except Exception as e:
        print(f"[DEXSCR] {type(e).__name__}")
    return result


async def verify_pump_token(mint_str: str, rpc_url: str) -> bool:
    try:
        mint_pk = Pubkey.from_string(mint_str)
        bc, _ = Pubkey.find_program_address([b"bonding-curve", bytes(mint_pk)], PUMP_FUN_PROGRAM)
        payload = {"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
                   "params": [str(bc), {"encoding": "base64"}]}
        resp = requests.post(rpc_url, json=payload, timeout=5)
        data = resp.json()
        return bool(data.get('result') and data['result'].get('value'))
    except:
        return False


async def monitor_launches(callback):
    await monitor_launches_polling(callback)


async def monitor_launches_polling(callback):
    rpc_url = Config.PRIMARY_RPC
    seen_sigs = set()
    poll_count = 0

    print("[DETECTOR] Starting pump.fun monitoring...")
    print("[DETECTOR] Sources: pump.fun API -> DexScreener -> On-chain")
    reset_detector()  # Reset stop signal on start

    while not is_detector_stopped():
        try:
            poll_count += 1

            payload = {"jsonrpc": "2.0", "id": 1, "method": "getSignaturesForAddress",
                       "params": [str(PUMP_FUN_PROGRAM), {"limit": 50}]}
            resp = requests.post(rpc_url, json=payload, timeout=10)
            data = resp.json()

            if 'result' not in data:
                await asyncio.sleep(1)
                continue

            for sig_info in data['result']:
                sig = sig_info['signature']
                if sig in seen_sigs:
                    continue
                seen_sigs.add(sig)
                if len(seen_sigs) > 3000:
                    seen_sigs.clear()

                tx_payload = {"jsonrpc": "2.0", "id": 1, "method": "getTransaction",
                              "params": [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}]}
                tx_resp = requests.post(rpc_url, json=tx_payload, timeout=10)
                tx_data = tx_resp.json()

                if 'result' not in tx_data or not tx_data['result']:
                    continue
                
                meta = tx_data['result'].get('meta', {})
                if meta.get('err'):
                    continue

                for bal in meta.get('postTokenBalances', []):
                    mint_str = bal.get('mint')
                    if not mint_str or mint_str in seen_mints:
                        continue
                    
                    if mint_str in SKIP_ADDRESSES:
                        seen_mints.add(mint_str)
                        continue
                    
                    if not mint_str.endswith("pump"):
                        seen_mints.add(mint_str)
                        continue
                    
                    is_pump = await verify_pump_token(mint_str, rpc_url)
                    if not is_pump:
                        seen_mints.add(mint_str)
                        continue
                    
                    seen_mints.add(mint_str)
                    if len(seen_mints) > 5000:
                        for m in list(seen_mints)[:2500]:
                            seen_mints.discard(m)
                    
                    print(f"\n{'='*50}")
                    print(f"[NEW TOKEN] {mint_str}")
                    
                    name, symbol, uri, virtual_mc, creator = None, None, "", "$0", ""
                    
                    api = await fetch_pump_api(mint_str)
                    if api.get("found"):
                        name = api.get("name")
                        symbol = api.get("symbol")
                        uri = api.get("uri") or ""
                        virtual_mc = api.get("mc", "$0")
                        creator = api.get("creator") or ""
                    
                    if not name or not symbol:
                        print("[FALLBACK] DexScreener...")
                        dex = await fetch_dexscreener(mint_str)
                        name = name or dex.get("name")
                        symbol = symbol or dex.get("symbol")
                        if dex.get("mc") != "$0":
                            virtual_mc = dex.get("mc")
                    
                    if not name:
                        name = f"Token_{mint_str[:8]}"
                    if not symbol:
                        symbol = mint_str[:6].upper()

                    mint_pk = Pubkey.from_string(mint_str)
                    bc, _ = Pubkey.find_program_address([b"bonding-curve", bytes(mint_pk)], PUMP_FUN_PROGRAM)

                    from datetime import datetime
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    
                    launch_data = {
                        "mint": mint_str, "creator": creator, "bonding_curve": str(bc),
                        "name": name, "symbol": symbol, "decimals": 6, "uri": uri, "virtual_mc": virtual_mc,
                    }
                    
                    # UI-formatted launch data
                    ui_launch = {
                        "Mint": mint_str,
                        "Name": name,
                        "Symbol": symbol,
                        "MC": virtual_mc,
                        "Creator": creator,
                        "Time": timestamp,
                        "Status": "Detected",
                    }

                    print(f"[RESULT] {symbol} - {name} | MC: {virtual_mc}")
                    print(f"{'='*50}\n")
                    
                    # Buffer for UI sync
                    _add_detector_launch(ui_launch)
                    _add_detector_log(f"[NEW] {symbol} - {name} | MC: {virtual_mc}")
                    
                    log_token_detection(mint_str)
                    await callback(mint_str, creator, launch_data)

            if poll_count % 60 == 0:
                print(f"[STATS] Poll #{poll_count}, {len(seen_mints)} mints tracked")

            await asyncio.sleep(0.5)

        except Exception as e:
            logging.error(f"Error: {e}")
            import traceback
            traceback.print_exc()
            await asyncio.sleep(3)