import asyncio
import streamlit as st
from src.solana_balance import fetch_sol_balance
from src.config import Config
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solana.rpc.async_api import AsyncClient

# --- Async balance fetcher for Streamlit ---
def get_pubkey_from_private_key(privkey_str):
    try:
        kp = Keypair.from_base58_string(privkey_str)
        return str(kp.pubkey())
    except Exception:
        return None

def fetch_and_update_balance(selected_privkey, rpc_url, state_key='sol_balance'):
    pubkey = get_pubkey_from_private_key(selected_privkey)
    if not pubkey:
        st.session_state[state_key] = 0.0
        return
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        sol = None
        resp = None
        try:
            async def get_balance_with_resp(rpc_url, pubkey):
                async with AsyncClient(rpc_url, timeout=10) as client:
                    resp = await client.get_balance(Pubkey.from_string(pubkey))
                    return resp
            resp = loop.run_until_complete(get_balance_with_resp(rpc_url, pubkey))
            sol = resp.value / 1e9 if hasattr(resp, 'value') and resp.value is not None else 0.0
        except Exception:
            sol = 0.0
        st.session_state[state_key] = sol
    except Exception as e:
        st.session_state[state_key] = 0.0
        st.sidebar.warning(f"Failed to fetch SOL balance: {e}")