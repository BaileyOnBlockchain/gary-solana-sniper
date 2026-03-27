# src/jito_bundle.py
import logging
import random
import asyncio
import aiohttp
import base58
import time
from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction
from solders.message import MessageV0
from solders.system_program import transfer, TransferParams
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from src.config import Config
from solana.rpc.async_api import AsyncClient

JITO_TIP_ACCOUNTS = [
    Pubkey.from_string("96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5"),
    Pubkey.from_string("HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe"),
    Pubkey.from_string("Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY"),
    Pubkey.from_string("ADaUMid9yfUytqMBgopwjb2DTLSokTSzL1zt6iGPaS49"),
    Pubkey.from_string("DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh"),
]

JITO_ENDPOINTS = [
    "https://mainnet.block-engine.jito.wtf/api/v1/bundles",
    "https://frankfurt.mainnet.block-engine.jito.wtf/api/v1/bundles",
    "https://amsterdam.mainnet.block-engine.jito.wtf/api/v1/bundles",
    "https://ny.mainnet.block-engine.jito.wtf/api/v1/bundles",
    "https://tokyo.mainnet.block-engine.jito.wtf/api/v1/bundles",
]

JITO_STATUS_ENDPOINT = "https://mainnet.block-engine.jito.wtf/api/v1/bundle_statuses"

async def get_dynamic_tip(client: AsyncClient) -> float:
    try:
        resp = await client.get_recent_prioritization_fees([])
        if resp.value:
            avg = sum(f.micro_lamports for f in resp.value) / len(resp.value)
            # Use higher of config tip or 1.5x network average, minimum 0.001 SOL
            return max(Config.JITO_TIP, avg / 1e9 * 1.5, 0.001)
    except:
        pass
    return max(Config.JITO_TIP, 0.001)  # Minimum 0.001 SOL tip

async def send_jito_bundle(client, keypair, instructions, recent_blockhash):
    """Send transaction via Jito bundle for MEV protection.
    
    Args:
        client: Solana RPC client
        keypair: Wallet keypair
        instructions: List of instructions OR single instruction
        recent_blockhash: Recent blockhash
    """
    if Config.DRY_RUN:
        print("[DRY-RUN] Skipping Jito bundle")
        return True

    # Handle single instruction or list
    if not isinstance(instructions, list):
        instructions = [instructions]

    tip_amount = await get_dynamic_tip(client)
    tip_account = random.choice(JITO_TIP_ACCOUNTS)

    tip_ix = transfer(TransferParams(
        from_pubkey=keypair.pubkey(),
        to_pubkey=tip_account,
        lamports=int(tip_amount * 1e9)
    ))

    compute_ix = set_compute_unit_limit(400000)  # Higher CU for ATA + buy
    price_ix = set_compute_unit_price(int(tip_amount * 1e9 * 2))  # 2x tip as priority

    # Build instruction list: compute budget + tip + user instructions
    all_ixs = [compute_ix, price_ix, tip_ix] + instructions

    message = MessageV0.try_compile(
        payer=keypair.pubkey(),
        instructions=all_ixs,
        address_lookup_table_accounts=[],
        recent_blockhash=recent_blockhash,
    )

    tx = VersionedTransaction(message, [keypair])
    serialized = base58.b58encode(bytes(tx)).decode()

    bundle = {"jsonrpc": "2.0", "id": 1, "method": "sendBundle", "params": [[serialized]]}

    print(f"[JITO] Sending bundle with {tip_amount:.4f} SOL tip")

    jito_confirmed = False
    
    async with aiohttp.ClientSession() as session:
        # Try to submit the bundle via Jito
        for attempt in range(3):  # Reduce attempts, go to RPC faster
            endpoint = random.choice(JITO_ENDPOINTS)
            try:
                async with session.post(endpoint, json=bundle, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if "result" in data:
                            bundle_id = data["result"]
                            print(f"[JITO] Bundle accepted - ID: {bundle_id}")
                            
                            # Wait for confirmation
                            confirmed, sig = await confirm_bundle(session, bundle_id, client)
                            if confirmed:
                                print(f"[JITO CONFIRMED] Sig: {sig}")
                                return True
                            else:
                                print(f"[JITO] Bundle {bundle_id[:16]}... not confirmed, trying RPC")
                                break  # Go to RPC fallback
                    elif resp.status == 429:
                        print(f"[JITO] 429 rate limited (attempt {attempt+1}/3)")
            except Exception as e:
                print(f"[JITO] Error: {e}")
            await asyncio.sleep(0.2)

    # Always try RPC as fallback
    print("[JITO] Trying RPC fallback...")
    return await send_via_rpc(client, tx)

async def confirm_bundle(session, bundle_id, client):
    start = time.time()
    while time.time() - start < 12:
        try:
            payload = {"jsonrpc": "2.0", "id": 1, "method": "getBundleStatuses", "params": [[bundle_id]]}
            async with session.post(JITO_STATUS_ENDPOINT, json=payload) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data.get("result", {}).get("value"):
                        status = data["result"]["value"][0]
                        if status.get("confirmationStatus") in ["processed", "confirmed", "finalized"]:
                            txs = status.get("transactions", [])
                            if txs:
                                sig = txs[0]
                                confirm = await client.get_signature_statuses([sig])
                                if confirm.value[0] and confirm.value[0].confirmation_status in ["processed", "confirmed", "finalized"]:
                                    return True, sig
        except:
            pass
        await asyncio.sleep(0.6)
    return False, None

async def send_via_rpc(client, transaction):
    try:
        print("[RPC] Sending transaction...")
        from solana.rpc.types import TxOpts
        
        # Try with skip_preflight=True for speed
        resp = await client.send_transaction(
            transaction, 
            opts=TxOpts(skip_preflight=True, max_retries=5)
        )
        
        if resp.value:
            sig = str(resp.value)
            print(f"[RPC] TX sent: {sig[:30]}...")
            
            # Wait for confirmation
            for i in range(20):  # Wait up to 10 seconds
                await asyncio.sleep(0.5)
                status = await client.get_signature_statuses([resp.value])
                if status.value[0]:
                    conf_status = status.value[0].confirmation_status
                    if conf_status in ["confirmed", "finalized"]:
                        print(f"[RPC CONFIRMED] {sig[:30]}... status={conf_status}")
                        return True
                    elif status.value[0].err:
                        print(f"[RPC FAILED] TX error: {status.value[0].err}")
                        return False
            
            print(f"[RPC] TX sent but not confirmed in 10s: {sig[:30]}...")
            return True  # Sent, may still confirm
            
    except Exception as e:
        err_str = str(e)
        if "already been processed" in err_str.lower() or "already processed" in err_str.lower():
            print("[RPC] Transaction already processed (success)")
            return True
        print(f"[RPC ERROR] {e}")
    return False