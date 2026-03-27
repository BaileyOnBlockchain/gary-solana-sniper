"""
Trading execution module for Solana memecoin sniper bot.
Handles buy execution and post-buy monitoring.
// SECURITY: Never log private keys. Use .env for secrets.
"""
import asyncio
import logging
import base58
from datetime import datetime
from solders.pubkey import Pubkey
from solders.keypair import Keypair
from solana.rpc.async_api import AsyncClient
from src.config import Config
from src.thread_manager import add_trade, add_log
from src.transaction_handler import TransactionHandler
from src.jito_bundle import send_jito_bundle
from src.analytics import (
    log_trade_attempt, log_trade_success, log_trade_failure,
    update_trade_pnl
)

logger = logging.getLogger(__name__)
print("[IMPORT SUCCESS] Trader module loaded.")

# Token program constants
TOKEN_PROGRAM = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
TOKEN_2022_PROGRAM = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
ASSOCIATED_TOKEN_PROGRAM = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")


def get_associated_token_address(wallet: Pubkey, mint: Pubkey, token_program: Pubkey = TOKEN_PROGRAM) -> Pubkey:
    """Derive the associated token address for a wallet and mint.
    
    Note: pump.fun tokens use Token-2022, so pass TOKEN_2022_PROGRAM for those.
    """
    seeds = [bytes(wallet), bytes(token_program), bytes(mint)]
    return Pubkey.find_program_address(seeds, ASSOCIATED_TOKEN_PROGRAM)[0]


async def execute_buy(mint_address: str, creator_address: str, launch_data: dict) -> bool:
    """
    Execute a buy transaction for a detected token launch.
    
    Args:
        mint_address: The token mint address to buy
        creator_address: The creator/deployer address
        launch_data: Additional launch metadata
        
    Returns:
        bool: True if buy was successful, False otherwise
    """
    timestamp = datetime.now().strftime("%H:%M:%S")
    name = launch_data.get("name", launch_data.get("Name", "Unknown"))
    symbol = launch_data.get("symbol", launch_data.get("Symbol", "???"))
    bonding_curve = launch_data.get("bonding_curve", "")
    
    print(f"[TRADER] ========== EXECUTE_BUY CALLED ==========")
    print(f"[TRADER] Token: {symbol} ({name})")
    print(f"[TRADER] Mint: {mint_address}")
    print(f"[TRADER] Bonding Curve: {bonding_curve}")
    print(f"[TRADER] DRY_RUN: {Config.DRY_RUN}")
    
    # Log trade attempt to analytics
    log_trade_attempt(mint_address)
    
    try:
        # Check if DRY_RUN mode
        if Config.DRY_RUN:
            add_log(f"[DRY-RUN] Would buy {symbol} at {mint_address[:12]}...")
            logger.info(f"[DRY-RUN] Would execute buy for: {mint_address}")
            print(f"[TRADER] DRY-RUN mode - simulating trade")
            
            # Log as success for DRY_RUN
            log_trade_success(
                mint_address=mint_address,
                token_amount=0,
                buy_amount_sol=Config.BUY_AMOUNT,
                entry_price=0,
                is_dry_run=True
            )
            
            trade = {
                "Mint": mint_address,
                "Name": name,
                "Symbol": symbol,
                "Amount": Config.BUY_AMOUNT,
                "Time": timestamp,
                "P/L": 0.0,
                "PnL_Status": "Dry-Run",
            }
            add_trade(trade)
            return True
        
        # Get the first private key from config
        if not Config.PRIVATE_KEYS:
            add_log("[ERROR] No private keys configured")
            print("[TRADER] ERROR: No private keys configured!")
            return False
            
        private_key = Config.PRIVATE_KEYS[0]
        
        try:
            keypair = Keypair.from_base58_string(private_key)
        except:
            # Try bytes decode
            keypair = Keypair.from_bytes(base58.b58decode(private_key))
        
        wallet_pubkey = keypair.pubkey()
        mint = Pubkey.from_string(mint_address)
        bc = Pubkey.from_string(bonding_curve) if bonding_curve else None
        
        if not bc:
            # Derive bonding curve if not provided
            bc, _ = Pubkey.find_program_address([b"bonding-curve", bytes(mint)], Config.PUMP_FUN_PROGRAM)
        
        print(f"[TRADER] Building transaction for {symbol}...")
        
        # Build transaction - detect token program first, then build instruction with correct ATA
        tx_handler = TransactionHandler()
        
        try:
            # First detect token program by checking mint owner
            client_temp = AsyncClient(Config.PRIMARY_RPC)
            mint_info = await client_temp.get_account_info(mint)
            await client_temp.close()
            
            if not mint_info.value:
                raise Exception("Mint account not found")
            
            # Determine token program from mint owner
            TOKEN_2022_PROGRAM = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
            TOKEN_PROGRAM = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
            
            if str(mint_info.value.owner) == str(TOKEN_2022_PROGRAM):
                token_program = TOKEN_2022_PROGRAM
                print(f"[TRADER] Mint uses Token-2022")
            else:
                token_program = TOKEN_PROGRAM
                print(f"[TRADER] Mint uses standard Token program")
            
            # Derive ATA with correct token program
            from spl.token.constants import ASSOCIATED_TOKEN_PROGRAM_ID
            ata = Pubkey.find_program_address(
                [bytes(wallet_pubkey), bytes(token_program), bytes(mint)],
                ASSOCIATED_TOKEN_PROGRAM_ID
            )[0]
            
            # Build buy instruction with correct ATA
            buy_ix, expected_tokens, detected_program = await tx_handler.build_pump_fun_buy_instruction(
                keypair=keypair,
                mint=mint,
                bonding_curve=bc,
                associated_token_address=ata,
                buy_amount_sol=Config.BUY_AMOUNT,
                slippage_percent=15.0  # 15% slippage for new tokens
            )
        except Exception as build_err:
            add_log(f"[TX BUILD FAILED] {str(build_err)[:50]}")
            print(f"[TX BUILD ERROR] {build_err}")
            import traceback
            traceback.print_exc()
            
            trade = {
                "Mint": mint_address,
                "Name": name,
                "Symbol": symbol,
                "Amount": Config.BUY_AMOUNT,
                "Time": timestamp,
                "P/L": 0.0,
                "PnL_Status": "Build Failed",
            }
            add_trade(trade)
            return False
        
        # Create ATA instruction
        from spl.token.instructions import create_associated_token_account
        
        add_log(f"[BUY] Attempting {symbol} - {Config.BUY_AMOUNT} SOL")
        print(f"[TRADER] Building ATA for token program: {token_program}")
        
        ata_ix = create_associated_token_account(
            payer=wallet_pubkey,
            owner=wallet_pubkey,
            mint=mint,
            token_program_id=token_program  # Use detected token program
        )
        
        print(f"[TRADER] Instruction built, expected tokens: {expected_tokens}")
        
        # Send via Jito or fallback
        client = AsyncClient(Config.PRIMARY_RPC)
        recent_blockhash = await client.get_latest_blockhash()
        
        # Send ATA creation + buy instruction via Jito bundle
        success = await send_jito_bundle(
            client=client,
            keypair=keypair,
            instructions=[ata_ix, buy_ix],  # Create ATA first, then buy
            recent_blockhash=recent_blockhash.value.blockhash
        )
        
        await client.close()
        
        if success:
            add_log(f"[SUCCESS] Bought {symbol} for {Config.BUY_AMOUNT} SOL")
            print(f"[TRADER] Successfully bought {symbol}!")
            
            # Log to analytics
            log_trade_success(
                mint_address=mint_address,
                token_amount=expected_tokens,
                buy_amount_sol=Config.BUY_AMOUNT,
                entry_price=Config.BUY_AMOUNT / (expected_tokens / 1e6) if expected_tokens > 0 else 0,
                is_dry_run=False
            )
            
            trade = {
                "Mint": mint_address,
                "Name": name,
                "Symbol": symbol,
                "Amount": Config.BUY_AMOUNT,
                "Time": timestamp,
                "P/L": 0.0,
                "PnL_Status": "Bought",
            }
            add_trade(trade)
            
            # Start post-buy monitoring
            asyncio.create_task(monitor_post_buy(mint_address, name, symbol, Config.BUY_AMOUNT))
            return True
        else:
            add_log(f"[TX FAILED] Could not complete buy for {symbol}")
            log_trade_failure(mint_address, "TX Failed")
            
            trade = {
                "Mint": mint_address,
                "Name": name,
                "Symbol": symbol,
                "Amount": Config.BUY_AMOUNT,
                "Time": timestamp,
                "P/L": 0.0,
                "PnL_Status": "TX Failed",
            }
            add_trade(trade)
            return False
            
    except Exception as e:
        logger.error(f"Buy execution failed for {mint_address}: {e}")
        add_log(f"[ERROR] Buy failed: {str(e)[:50]}")
        print(f"[TRADER ERROR] {e}")
        import traceback
        traceback.print_exc()
        
        trade = {
            "Mint": mint_address,
            "Name": name,
            "Symbol": symbol,
            "Amount": Config.BUY_AMOUNT,
            "Time": timestamp,
            "P/L": 0.0,
            "PnL_Status": "Error",
        }
        add_trade(trade)
        return False


async def monitor_post_buy(mint_address: str, name: str = "Unknown", symbol: str = "???", buy_amount: float = 0.0) -> None:
    """
    Monitor a token position after purchase for exit conditions.
    
    Args:
        mint_address: The token mint address to monitor
        name: Token name
        symbol: Token symbol  
        buy_amount: Amount of SOL spent on purchase
    """
    try:
        logger.info(f"Starting post-buy monitoring for mint: {mint_address}")
        add_log(f"[MONITOR] Watching {symbol}...")
        
        # TODO: Implement monitoring logic
        # - Track price changes via pump.fun API or DEX
        # - Check for rug pull signals (liquidity removal, etc)
        # - Execute sell on profit target or stop loss
        # - Update trade P/L in real-time
        
        # For now, just log that monitoring started
        print(f"[MONITOR] Started monitoring {symbol} ({mint_address[:12]}...)")
        
    except Exception as e:
        logger.error(f"Post-buy monitoring failed for {mint_address}: {e}")
        add_log(f"[ERROR] Monitor failed: {e}")
