"""
Token metadata fetcher - PRODUCTION OPTIMIZED
Reliable metadata fetching with multiple fallbacks and caching
"""
import asyncio
import logging
import httpx
from typing import Optional, Dict
from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed
from solders.pubkey import Pubkey
import struct

# Global HTTP client for connection pooling
_http_client: Optional[httpx.AsyncClient] = None
_client_lock = asyncio.Lock()
_metadata_cache: Dict[str, Dict] = {}


async def get_http_client() -> httpx.AsyncClient:
    """Get or create shared HTTP client"""
    global _http_client
    async with _client_lock:
        if _http_client is None or _http_client.is_closed:
            _http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(5.0, connect=3.0),
                limits=httpx.Limits(max_keepalive_connections=30, max_connections=100),
                follow_redirects=True,
                http2=True
            )
        return _http_client


async def close_http_client():
    """Close shared HTTP client"""
    global _http_client
    async with _client_lock:
        if _http_client is not None:
            await _http_client.aclose()
            _http_client = None


async def fetch_metadata_from_chain(mint_address: str, rpc_url: str) -> Dict:
    """
    Fetch metadata directly from blockchain (Token Metadata Program)
    Most reliable for brand new tokens
    """
    try:
        async with AsyncClient(rpc_url, timeout=5.0) as client:
            mint_pubkey = Pubkey.from_string(mint_address)
            
            # Token Metadata Program
            TOKEN_METADATA_PROGRAM = Pubkey.from_string("metaqbxxUerdq8pPCY969PS5dQrCn8YcYNYcQeSEYwc")
            
            # Derive metadata PDA
            metadata_pda, _ = Pubkey.find_program_address(
                [b"metadata", bytes(TOKEN_METADATA_PROGRAM), bytes(mint_pubkey)],
                TOKEN_METADATA_PROGRAM
            )
            
            # Fetch metadata account
            resp = await client.get_account_info(metadata_pda, commitment=Confirmed)
            if not resp.value or not resp.value.data:
                return {}
            
            data = resp.value.data
            
            # Parse metadata (simplified - extract name and symbol)
            if len(data) > 69:
                try:
                    # Name is at offset 69 with 32 byte max length
                    name_len_bytes = data[65:69]
                    name_len = int.from_bytes(name_len_bytes, 'little')
                    
                    if 0 < name_len < 200 and len(data) > 69 + name_len:
                        name = data[69:69+name_len].decode('utf-8', errors='ignore').strip('\x00').strip()
                        
                        # Try to extract symbol (usually follows name)
                        symbol_offset = 69 + name_len + 4
                        if len(data) > symbol_offset + 10:
                            symbol_len_bytes = data[symbol_offset-4:symbol_offset]
                            symbol_len = int.from_bytes(symbol_len_bytes, 'little')
                            if 0 < symbol_len < 50:
                                symbol = data[symbol_offset:symbol_offset+symbol_len].decode('utf-8', errors='ignore').strip('\x00').strip()
                                
                                if name and symbol:
                                    print(f"[CHAIN] âœ“ {symbol} - {name}")
                                    return {
                                        "name": name,
                                        "symbol": symbol,
                                        "decimals": 9,
                                        "success": True,
                                        "source": "chain"
                                    }
                        
                        # If we only got name
                        if name and not name.startswith("Token_"):
                            print(f"[CHAIN] âœ“ Name: {name}")
                            return {
                                "name": name,
                                "decimals": 9,
                                "success": True,
                                "source": "chain"
                            }
                except Exception as e:
                    logging.debug(f"[CHAIN] Parse error: {e}")
            
            return {}
    except Exception as e:
        logging.debug(f"[CHAIN] Error: {e}")
        return {}


async def try_pumpfun_api(mint_address: str, client: httpx.AsyncClient) -> Optional[Dict]:
    """Fetch from pump.fun API - best for brand new tokens"""
    try:
        response = await client.get(
            f"https://frontend-api.pump.fun/coins/{mint_address}",
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            timeout=3.0
        )
        if response.status_code == 200:
            data = response.json()
            if data:
                name = data.get("name", "").strip()
                symbol = data.get("symbol", "").strip()
                if name and symbol and not name.startswith("Token_"):
                    print(f"[PUMP.FUN] âœ“ {symbol} - {name}")
                    return {
                        "name": name,
                        "symbol": symbol,
                        "decimals": 6,
                        "uri": data.get("image_uri", ""),
                        "success": True,
                        "source": "pumpfun"
                    }
    except Exception as e:
        logging.debug(f"[PUMP.FUN] {type(e).__name__}")
    return None


async def try_solscan_api(mint_address: str, client: httpx.AsyncClient) -> Optional[Dict]:
    """Fetch from Solscan API"""
    try:
        response = await client.get(
            f"https://public-api.solscan.io/token/meta?tokenAddress={mint_address}",
            headers={"accept": "application/json"},
            timeout=3.0
        )
        if response.status_code == 200:
            data = response.json()
            if data and isinstance(data, dict):
                name = data.get("name", "").strip()
                symbol = data.get("symbol", "").strip()
                if name and symbol and not name.startswith("Token_"):
                    # Try to extract market cap if present
                    market_cap = None
                    for key in ("marketCapUsd", "market_cap", "marketCap", "market_cap_usd", "liquidityUsd"):
                        if key in data and isinstance(data.get(key), (int, float)):
                            market_cap = float(data.get(key))
                            break

                    print(f"[SOLSCAN] âœ“ {symbol} - {name}")
                    return {
                        "name": name,
                        "symbol": symbol,
                        "decimals": data.get("decimals", 9),
                        "uri": data.get("logoURI", ""),
                        "market_cap": market_cap or 0,
                        "success": True,
                        "source": "solscan"
                    }
    except Exception as e:
        logging.debug(f"[SOLSCAN] {type(e).__name__}")
    return None


async def try_dexscreener_api(mint_address: str, client: httpx.AsyncClient) -> Optional[Dict]:
    """Fetch from Dexscreener API"""
    try:
        response = await client.get(
            f"https://api.dexscreener.com/latest/dex/tokens/{mint_address}",
            timeout=3.0
        )
        if response.status_code == 200:
            data = response.json()
            pairs = data.get("pairs", [])
            if pairs:
                pair = max(pairs, key=lambda p: p.get("liquidity", {}).get("usd", 0))
                base_token = pair.get("baseToken", {})
                name = base_token.get("name", "").strip()
                symbol = base_token.get("symbol", "").strip()
                if name and symbol and not name.startswith("Token_"):
                    # Attempt to find liquidity / approximate market cap
                    liquidity = 0
                    try:
                        liquidity = float(pair.get("liquidity", {}).get("usd", 0) or 0)
                    except Exception:
                        liquidity = 0

                    market_cap = liquidity if liquidity > 0 else 0

                    print(f"[DEXSCREENER] âœ“ {symbol} - {name} (liquidity=${market_cap:.2f})")
                    return {
                        "name": name,
                        "symbol": symbol,
                        "decimals": base_token.get("decimals", 9),
                        "market_cap": market_cap,
                        "success": True,
                        "source": "dexscreener"
                    }
    except Exception as e:
        logging.debug(f"[DEXSCREENER] {type(e).__name__}")
    return None


async def fetch_token_metadata_from_api(mint_address: str) -> Dict:
    """Fetch metadata from multiple APIs in parallel"""
    result = {
        "name": f"Token_{mint_address[:8]}",
        "symbol": mint_address[:6].upper(),
        "decimals": 9,
        "uri": "",
        "success": False,
        "source": "fallback"
    }
    
    try:
        client = await get_http_client()
        
        # Run all APIs in parallel
        results = await asyncio.gather(
            try_pumpfun_api(mint_address, client),
            try_solscan_api(mint_address, client),
            try_dexscreener_api(mint_address, client),
            return_exceptions=True
        )
        
        # Return first successful result
        for res in results:
            if isinstance(res, dict) and res.get("success"):
                result.update(res)
                return result
    except Exception as e:
        logging.debug(f"[API] Error: {e}")
    
    return result


async def get_token_info_async(mint_address: str, rpc_url: str = None) -> Dict:
    """
    Main function: fetch complete token metadata
    Priority: Chain metadata -> APIs -> Fallback
    """
    # Check cache first
    if mint_address in _metadata_cache:
        cached = _metadata_cache[mint_address]
        if cached.get("success"):
            print(f"[CACHE] Using cached metadata for {mint_address[:8]}")
            return cached
    
    result = {
        "name": f"Token_{mint_address[:8]}",
        "symbol": mint_address[:6].upper(),
        "decimals": 9,
        "uri": "",
        "success": False,
        "source": "fallback"
    }
    
    # Try chain metadata first (most reliable for new tokens)
    if rpc_url:
        chain_data = await fetch_metadata_from_chain(mint_address, rpc_url)
        if chain_data and chain_data.get("success"):
            result.update(chain_data)
            _metadata_cache[mint_address] = result
            return result
    
    # Try APIs in parallel
    api_data = await fetch_token_metadata_from_api(mint_address)
    if api_data and api_data.get("success"):
        result.update(api_data)
        _metadata_cache[mint_address] = result
        return result
    
    # Fallback: at least get decimals from mint account
    if rpc_url:
        try:
            async with AsyncClient(rpc_url, timeout=3.0) as client:
                mint_pubkey = Pubkey.from_string(mint_address)
                resp = await client.get_account_info(mint_pubkey, commitment=Confirmed)
                if resp.value and resp.value.data:
                    data = resp.value.data
                    if len(data) >= 45:
                        result["decimals"] = data[44]
                        print(f"[MINT] Got decimals: {result['decimals']}")
        except Exception as e:
            logging.debug(f"[MINT] Error: {e}")
    
    # Cache even fallback results to avoid repeated failures
    _metadata_cache[mint_address] = result
    
    # Limit cache size
    if len(_metadata_cache) > 1000:
        # Remove oldest 500 entries
        keys = list(_metadata_cache.keys())
        for key in keys[:500]:
            del _metadata_cache[key]
    
    return result


async def cleanup():
    """Cleanup on shutdown"""
    await close_http_client()