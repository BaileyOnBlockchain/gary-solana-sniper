"""
Enhanced transaction handler for Solana memecoin sniper bot.
Handles transaction building with accurate slippage, DEX routing, simulation, and retry logic.
"""
import asyncio
import base64
import struct
import hashlib
from solders.pubkey import Pubkey
from solders.keypair import Keypair
from solders.transaction import VersionedTransaction
from solders.message import MessageV0
from solders.instruction import Instruction, AccountMeta
from solders.system_program import transfer, TransferParams
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solana.rpc.async_api import AsyncClient
from solana.rpc.types import TxOpts
from src.config import Config
from src.jito_bundle import send_jito_bundle
import logging

# DEX Program IDs
RAYDIUM_AMM_PROGRAM_ID = Pubkey.from_string("675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8")
ORCA_AMM_PROGRAM_ID = Pubkey.from_string("DjVE6JNiYqPL2QXyCUUh6vnpvEjpaq9L7KvHX8UQqEe4")
PHOENIX_PROGRAM_ID = Pubkey.from_string("PhoeNiXZ8ByJGLkxNfZRnkUfjvmuYqLR89jjFHGqdXY")

# Common addresses
TOKEN_PROGRAM = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
TOKEN_2022_PROGRAM = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
ASSOCIATED_TOKEN_PROGRAM = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
SYSTEM_PROGRAM = Pubkey.from_string("11111111111111111111111111111111")

class TransactionHandler:
    def __init__(self):
        self.client = AsyncClient(Config.PRIMARY_RPC)
        self.dex_router = DexRouter()
    
    async def build_pump_fun_buy_instruction(self, keypair, mint, bonding_curve, associated_token_address, 
                                             buy_amount_sol, slippage_percent=0.5):
        """
        Build a pump.fun buy instruction (not full transaction).
        
        Args:
            keypair: Wallet keypair for signing
            mint: Token mint address
            bonding_curve: Bonding curve address
            associated_token_address: Associated token account address
            buy_amount_sol: Amount of SOL to spend
            slippage_percent: Slippage tolerance percentage
            
        Returns:
            tuple: (buy_instruction, expected_token_amount, token_program)
        """
        try:
            # Detect which token program this mint uses
            mint_info = await self.client.get_account_info(mint)
            if not mint_info.value:
                raise Exception("Mint account not found")
            
            mint_owner = str(mint_info.value.owner)
            if mint_owner == str(TOKEN_2022_PROGRAM):
                token_program = TOKEN_2022_PROGRAM
                print(f"[TX] Mint uses Token-2022")
            else:
                token_program = TOKEN_PROGRAM
                print(f"[TX] Mint uses standard Token program")
            
            # Calculate expected token amount with slippage
            account_info = await self.client.get_account_info(bonding_curve)
            if not account_info.value or not account_info.value.data:
                raise Exception("Bonding curve account not found or empty")
            
            data_bytes = account_info.value.data
            virtual_token_reserves, virtual_sol_reserves, _, _, token_total_supply, complete = struct.unpack("<QQQQQ?", data_bytes[:41])
            
            if complete:
                raise Exception("Bonding curve is complete - token already graduated")
            
            buy_lamports = int(buy_amount_sol * 1e9)
            k = virtual_token_reserves * virtual_sol_reserves
            expected_token_amount = virtual_token_reserves - (k // (virtual_sol_reserves + buy_lamports))
            
            # Apply slippage tolerance
            min_token_amount = int(expected_token_amount * (1 - slippage_percent / 100))
            
            # Create buy instruction
            disc = hashlib.sha256(b"global:buy").digest()[:8]
            ix_data = disc + struct.pack("<QQ", min_token_amount, buy_lamports)
            
            # Pump.fun constants (updated for new program version)
            GLOBAL_ACC = Pubkey.from_string("4wTV1YmiEkRvAtNtsSGPtUrqRYQMe5SKy2uB4Jjaxnjf")
            EVENT_AUTHORITY = Pubkey.from_string("Ce6TQqeHC9p8KetsN6JsjHK7UTZk7nasjjnr7XxXp9F1")
            FEE_PROGRAM = Pubkey.from_string("pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ")
            
            # Get fee recipient from global config (at offset 41)
            global_info = await self.client.get_account_info(GLOBAL_ACC)
            if global_info.value and len(global_info.value.data) >= 73:
                fee_recipient = Pubkey.from_bytes(global_info.value.data[41:73])
                print(f"[TX] Fee recipient from global: {fee_recipient}")
            else:
                # Fallback to known fee recipient
                fee_recipient = Pubkey.from_string("62qc2CNXwrYqQScmEdiZFFAnJR262PxWEuNQtxfafNgV")
                print(f"[TX] Using fallback fee recipient: {fee_recipient}")
            
            # Derive bonding curve's ATA (using appropriate token program)
            assoc_bc = Pubkey.find_program_address(
                [bytes(bonding_curve), bytes(token_program), bytes(mint)], 
                ASSOCIATED_TOKEN_PROGRAM
            )[0]
            
            # Extract creator from bonding curve data (at offset 49, 32 bytes)
            # Structure: 8 (disc) + 40 (5 u64s) + 1 (bool) = 49 bytes before creator
            creator = Pubkey.from_bytes(data_bytes[49:81])
            print(f"[TX] Creator from BC data: {creator}")
            
            # Derive creator_vault PDA (position 9 is creator_vault, not creator wallet!)
            creator_vault, _ = Pubkey.find_program_address(
                [b"creator-vault", bytes(creator)],
                Config.PUMP_FUN_PROGRAM
            )
            print(f"[TX] Creator vault: {creator_vault}")
            
            # Global fee accounts (constant across all transactions)
            GLOBAL_FEE_ACCOUNT = Pubkey.from_string("Hq2wp8uJ9jCPsYgNHex8RtqdvMPfVGoYwjvF1ATiwn2Y")
            FEE_CONFIG = Pubkey.from_string("8Wf5TiAheLUqBrKXeYg2JtAFFMWtKdG2BSFgqUcPVwTt")
            
            # User-specific volume accumulator PDA (derived from user's wallet)
            user_volume_accumulator, _ = Pubkey.find_program_address(
                [b"user_volume_accumulator", bytes(keypair.pubkey())],
                Config.PUMP_FUN_PROGRAM
            )
            print(f"[TX] User volume accumulator: {user_volume_accumulator}")
            
            # New 16-account format for pump.fun buy (verified from successful txs)
            # Key insight: Position 5 = buyer's ATA, Position 6 = buyer wallet (signer!)
            accounts = [
                AccountMeta(GLOBAL_ACC, False, False),                          # 0: Global config
                AccountMeta(fee_recipient, False, True),                        # 1: Fee recipient
                AccountMeta(mint, False, False),                                # 2: Mint
                AccountMeta(bonding_curve, False, True),                        # 3: Bonding curve
                AccountMeta(assoc_bc, False, True),                             # 4: Bonding curve's ATA
                AccountMeta(associated_token_address, False, True),             # 5: Buyer's ATA
                AccountMeta(keypair.pubkey(), True, True),                      # 6: Buyer wallet (SIGNER!)
                AccountMeta(SYSTEM_PROGRAM, False, False),                      # 7: System program
                AccountMeta(token_program, False, False),                       # 8: Token program
                AccountMeta(creator_vault, False, True),                        # 9: Creator vault (PDA!)
                AccountMeta(EVENT_AUTHORITY, False, False),                     # 10: Event authority
                AccountMeta(Config.PUMP_FUN_PROGRAM, False, False),             # 11: Pump.fun program
                AccountMeta(GLOBAL_FEE_ACCOUNT, False, True),                   # 12: Global fee account
                AccountMeta(user_volume_accumulator, False, True),              # 13: User volume accumulator (PDA)
                AccountMeta(FEE_CONFIG, False, False),                          # 14: Fee config
                AccountMeta(FEE_PROGRAM, False, False),                         # 15: Fee program
            ]
            
            buy_ix = Instruction(Config.PUMP_FUN_PROGRAM, ix_data, accounts)
            
            print(f"[TX] Built buy instruction: {expected_token_amount} tokens for {buy_amount_sol} SOL")
            return buy_ix, expected_token_amount, token_program
            
        except Exception as e:
            print(f"[TX BUILD ERROR] Error building pump.fun buy instruction: {e}")
            raise
    
    async def build_pump_fun_buy_transaction(self, keypair, mint, bonding_curve, associated_token_address, 
                                           buy_amount_sol, slippage_percent=0.5):
        """
        Build a pump.fun buy transaction with accurate slippage.
        
        Args:
            keypair: Wallet keypair for signing
            mint: Token mint address
            bonding_curve: Bonding curve address
            associated_token_address: Associated token account address
            buy_amount_sol: Amount of SOL to spend
            slippage_percent: Slippage tolerance percentage
        """
        try:
            # Calculate expected token amount with slippage
            account_info = await self.client.get_account_info(bonding_curve)
            if not account_info.value or not account_info.value.data:
                raise Exception("Bonding curve account not found or empty")
            
            data_bytes = account_info.value.data
            virtual_token_reserves, virtual_sol_reserves, _, _, token_total_supply, complete = struct.unpack("<QQQQQ?", data_bytes[:41])
            
            if complete:
                raise Exception("Bonding curve is complete")
            
            buy_lamports = int(buy_amount_sol * 1e9)
            k = virtual_token_reserves * virtual_sol_reserves
            expected_token_amount = virtual_token_reserves - (k // (virtual_sol_reserves + buy_lamports))
            
            # Apply slippage tolerance
            min_token_amount = int(expected_token_amount * (1 - slippage_percent / 100))
            
            # Create buy instruction
            disc = hashlib.sha256(b"global:buy").digest()[:8]
            ix_data = disc + struct.pack("<QQ", min_token_amount, buy_lamports)
            
            # Constants for pump.fun
            GLOBAL_ACC = Pubkey.from_string("4wTV1YmiEkRvAtNtsSGPtUrqRYQMe5SKy2uB4Jjaxnjf")
            FEE_RECIPIENT = Pubkey.from_string("CebN5WGQ4jvKzbpqMr2YZvqu1pMDU4VbTWaZChc4r2F3")
            EVENT_AUTHORITY = Pubkey.from_string("Ce6TQqeRov3iEJaXZNbosKPtfgvp6c6tBs1FUpr9c2MX")

            # pump.fun uses Token-2022 program
            assoc_bc = Pubkey.find_program_address([bytes(bonding_curve), bytes(TOKEN_2022_PROGRAM), bytes(mint)], ASSOCIATED_TOKEN_PROGRAM)[0]

            accounts = [
                AccountMeta(GLOBAL_ACC, False, True),
                AccountMeta(FEE_RECIPIENT, False, True),
                AccountMeta(mint, False, False),
                AccountMeta(bonding_curve, False, True),
                AccountMeta(assoc_bc, False, True),
                AccountMeta(associated_token_address, False, True),  # Use pre-calculated associated token account
                AccountMeta(keypair.pubkey(), True, True),
                AccountMeta(SYSTEM_PROGRAM, False, False),
                AccountMeta(TOKEN_2022_PROGRAM, False, False),  # Use Token-2022 for pump.fun
                AccountMeta(EVENT_AUTHORITY, False, False),
                AccountMeta(Config.PUMP_FUN_PROGRAM, False, False),
            ]
            
            buy_ix = Instruction(Config.PUMP_FUN_PROGRAM, ix_data, accounts)
            
            # Get recent blockhash
            recent_blockhash = await self.client.get_latest_blockhash()
            
            # Create transaction with compute budget instructions if needed
            instructions = []
            
            if Config.PRIORITY_FEE_ENABLED:
                # Set compute unit limit
                cu_limit_ix = set_compute_unit_limit(Config.COMPUTE_UNITS)
                instructions.append(cu_limit_ix)
                
                # Calculate priority fee based on current network conditions
                micro_lamports_per_cu = int((Config.PRIORITY_FEE_CAP * 1e9) / (Config.COMPUTE_UNITS / 1000000))
                micro_lamports_per_cu = min(micro_lamports_per_cu, 10000)  # Cap at 10,000 micro lamports per CU
                
                cu_price_ix = set_compute_unit_price(micro_lamports_per_cu)
                instructions.append(cu_price_ix)
            
            instructions.append(buy_ix)
            
            # Create message - fix the address lookup table issue
            message = MessageV0.try_compile(
                keypair.pubkey(),
                instructions,
                [],  # Empty address lookup table list to avoid conversion issues
                recent_blockhash.value.blockhash
            )

            # Create transaction
            transaction = VersionedTransaction(message, [keypair])

            return transaction, expected_token_amount
            
        except Exception as e:
            print(f"[TX BUILD ERROR] Error building pump.fun buy transaction: {e}")
            raise
    
    async def build_dex_swap_transaction(self, keypair, input_mint, output_mint, amount_in, dex='raydium'):
        """
        Build a DEX swap transaction (Raydium, Orca, Phoenix, etc.).
        
        Args:
            keypair: Wallet keypair for signing
            input_mint: Input token mint (SOL or token)
            output_mint: Output token mint (token or SOL)
            amount_in: Amount of input token to swap
            dex: Target DEX ('raydium', 'orca', 'phoenix')
        """
        try:
            # Determine the appropriate program based on DEX
            program_id = self.dex_router.get_program_id(dex)
            
            # This is a simplified implementation - in a real scenario, you'd need to:
            # 1. Find the appropriate pool/account for the token pair
            # 2. Construct the correct swap instruction for the specific DEX
            # 3. Include all required accounts for the swap
            
            # For now, we'll return a placeholder transaction
            recent_blockhash = await self.client.get_latest_blockhash()
            
            # Create a dummy transaction (this would be replaced with actual DEX swap logic)
            instructions = []
            
            if Config.PRIORITY_FEE_ENABLED:
                cu_limit_ix = set_compute_unit_limit(Config.COMPUTE_UNITS)
                instructions.append(cu_limit_ix)
                
                micro_lamports_per_cu = int((Config.PRIORITY_FEE_CAP * 1e9) / (Config.COMPUTE_UNITS / 1000000))
                micro_lamports_per_cu = min(micro_lamports_per_cu, 10000)
                
                cu_price_ix = set_compute_unit_price(micro_lamports_per_cu)
                instructions.append(cu_price_ix)
            
            # Placeholder instruction - would be replaced with actual DEX swap instruction
            # This is just to demonstrate the structure
            placeholder_ix = Instruction(
                program_id,
                b'',  # Actual swap data would go here
                [AccountMeta(keypair.pubkey(), True, True)]  # Placeholder accounts
            )
            instructions.append(placeholder_ix)
            
            message = MessageV0.try_compile(
                keypair.pubkey(),
                instructions,
                [],  # Address lookup table addresses
                recent_blockhash.value.blockhash
            )
            
            transaction = VersionedTransaction(message, [keypair])
            
            return transaction
            
        except Exception as e:
            print(f"[DEX TX BUILD ERROR] Error building {dex} swap transaction: {e}")
            raise
    
    async def simulate_transaction(self, transaction):
        """
        Simulate a transaction via RPC to catch failures before sending.
        
        Args:
            transaction: The transaction to simulate
            
        Returns:
            dict: Simulation result
        """
        try:
            # Serialize the transaction
            serialized_tx = base64.b64encode(bytes(transaction)).decode('utf-8')
            
            # Perform simulation
            result = await self.client.simulate_transaction(
                transaction,
                sig_verify=True,
                commitment="processed"
            )
            
            return result.value
            
        except Exception as e:
            print(f"[SIMULATION ERROR] Error simulating transaction: {e}")
            return None
    
    async def send_transaction_with_retry(self, transaction, priority_fee_lamports=None, max_retries=3):
        """
        Send a transaction with retry logic and optional priority fee.

        Args:
            transaction: Transaction to send
            priority_fee_lamports: Optional priority fee in lamports
            max_retries: Maximum number of retry attempts

        Returns:
            bool: Success status
        """
        for attempt in range(max_retries):
            try:
                print(f"[TX SEND] Attempt {attempt + 1}/{max_retries}")

                # Send via Jito bundle (if available) or regular RPC
                try:
                    # Try to send via Jito bundle first
                    # Note: This is a simplified approach - in reality, you'd need to extract the proper keypair
                    # For now, we'll use the keypair from the transaction
                    # We'll just try to send via regular RPC for now since we don't have the keypair object
                    result = await self.client.send_raw_transaction(
                        bytes(transaction),
                        opts=TxOpts(skip_confirmation=False, preflight_commitment="processed")
                    )

                    tx_sig = result.value
                    print(f"[TX SENT] Transaction signature: {tx_sig}")
                    return True
                except Exception as rpc_error:
                    print(f"[RPC SEND ERROR] {rpc_error}")
                    # If regular RPC fails, we'll return False
                    raise

            except Exception as e:
                print(f"[TX SEND ERROR] Attempt {attempt + 1} failed: {e}")

                if attempt < max_retries - 1:
                    # Wait before retry with exponential backoff
                    wait_time = 0.5 * (2 ** attempt)  # 0.5s, 1s, 2s, etc.
                    print(f"[TX SEND] Waiting {wait_time}s before retry...")
                    await asyncio.sleep(wait_time)
                else:
                    print("[TX SEND] All retry attempts failed")
                    return False

        return False


class DexRouter:
    """Handles routing between different DEXes."""
    
    def __init__(self):
        self.dex_programs = {
            'raydium': RAYDIUM_AMM_PROGRAM_ID,
            'orca': ORCA_AMM_PROGRAM_ID,
            'phoenix': PHOENIX_PROGRAM_ID
        }
    
    def get_program_id(self, dex_name):
        """Get the program ID for a specific DEX."""
        return self.dex_programs.get(dex_name.lower())
    
    def get_best_route(self, input_mint, output_mint, amount_in):
        """
        Determine the best route for a swap based on liquidity and fees.
        
        Args:
            input_mint: Input token mint
            output_mint: Output token mint
            amount_in: Amount to swap
            
        Returns:
            dict: Best route information
        """
        # This would implement actual routing logic in a real implementation
        # For now, we'll return a simple default
        return {
            'dex': 'raydium',  # Default to Raydium
            'program_id': self.dex_programs['raydium'],
            'estimated_output': amount_in * 0.99,  # Assume 1% slippage
            'fee': amount_in * 0.0025  # Assume 0.25% fee
        }


# Global transaction handler instance
transaction_handler = TransactionHandler()


async def build_and_send_pump_fun_buy(mint, bonding_curve, buy_amount_sol, slippage_percent=0.5):
    """
    Convenience function to build and send a pump.fun buy transaction.

    Args:
        mint: Token mint address
        bonding_curve: Bonding curve address
        buy_amount_sol: Amount of SOL to spend
        slippage_percent: Slippage tolerance percentage

    Returns:
        bool: Success status
    """
    try:
        # Load the keypair
        keypair = Keypair.from_base58_string(Config.PRIVATE_KEYS[0])

        # Derive associated token address
        associated_token_address = Pubkey.find_program_address(
            [bytes(keypair.pubkey()), bytes(TOKEN_PROGRAM), bytes(mint)],
            ASSOCIATED_TOKEN_PROGRAM
        )[0]

        # Build the transaction
        transaction, expected_tokens = await transaction_handler.build_pump_fun_buy_transaction(
            keypair, mint, bonding_curve, associated_token_address, buy_amount_sol, slippage_percent
        )

        # Simulate the transaction
        simulation_result = await transaction_handler.simulate_transaction(transaction)

        if simulation_result and not simulation_result.err:
            print(f"[SIMULATION] Success - estimated {expected_tokens/1e9:.2f} tokens received")

            # Send the transaction with retry logic
            success = await transaction_handler.send_transaction_with_retry(transaction)
            return success
        else:
            print(f"[SIMULATION] Failed: {simulation_result.err if simulation_result else 'No result'}")
            return False

    except Exception as e:
        print(f"[BUILD_SEND ERROR] {e}")
        import traceback
        traceback.print_exc()
        return False


async def build_and_send_dex_swap(input_mint, output_mint, amount_in, dex='raydium'):
    """
    Convenience function to build and send a DEX swap transaction.
    
    Args:
        input_mint: Input token mint
        output_mint: Output token mint
        amount_in: Amount to swap
        dex: Target DEX ('raydium', 'orca', 'phoenix')
        
    Returns:
        bool: Success status
    """
    try:
        # Load the keypair
        keypair = Keypair.from_base58_string(Config.PRIVATE_KEYS[0])
        
        # Build the transaction
        transaction = await transaction_handler.build_dex_swap_transaction(
            keypair, input_mint, output_mint, amount_in, dex
        )
        
        # Simulate the transaction
        simulation_result = await transaction_handler.simulate_transaction(transaction)
        
        if simulation_result and not simulation_result.err:
            print("[SIMULATION] DEX swap simulation successful")
            
            # Send the transaction with retry logic
            success = await transaction_handler.send_transaction_with_retry(transaction)
            return success
        else:
            print(f"[SIMULATION] DEX swap failed: {simulation_result.err if simulation_result else 'No result'}")
            return False
            
    except Exception as e:
        print(f"[DEX SWAP ERROR] {e}")
        return False