"""
Market data and P/L calculation utilities for Solana memecoin sniper bot.
Tracks token prices, calculates profit/loss, and monitors market conditions.
"""
import logging
import struct
from typing import Dict, Optional, Tuple
from solders.pubkey import Pubkey
from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed


def calculate_trade_pnl(entry_price: float, exit_price: float, position_size_sol: float) -> Dict:
    """
    Calculate profit/loss for a trade.
    
    Args:
        entry_price: Price at entry (in SOL per token)
        exit_price: Price at exit (in SOL per token)
        position_size_sol: Position size in SOL
    
    Returns:
        dict: Contains pnl_sol, pnl_percent, is_win
    """
    try:
        # Calculate percentage change
        if entry_price == 0:
            return {
                'pnl_sol': 0.0,
                'pnl_percent': 0.0,
                'is_win': False
            }
        
        price_change_percent = ((exit_price - entry_price) / entry_price) * 100
        
        # Calculate P/L in SOL
        # If price goes up 50%, you make 50% of your position size
        # If price goes down 50%, you lose 50% of your position size
        pnl_sol = position_size_sol * (price_change_percent / 100)
        
        # Determine if it's a winning trade (any profit > 0)
        is_win = pnl_sol > 0
        
        return {
            'pnl_sol': pnl_sol,
            'pnl_percent': price_change_percent,
            'is_win': is_win
        }
    except Exception as e:
        logging.error(f"Error calculating P/L: {e}")
        return {
            'pnl_sol': 0.0,
            'pnl_percent': 0.0,
            'is_win': False
        }


def calculate_token_price(virtual_token_reserves: int, virtual_sol_reserves: int, decimals: int = 9) -> float:
    """
    Calculate current token price from bonding curve reserves.
    
    Args:
        virtual_token_reserves: Token reserves in the bonding curve
        virtual_sol_reserves: SOL reserves in the bonding curve (in lamports)
        decimals: Token decimals
    
    Returns:
        float: Price in SOL per token
    """
    try:
        if virtual_token_reserves == 0:
            return 0.0
        
        # Convert to human-readable units
        sol_reserves = virtual_sol_reserves / 1e9  # lamports to SOL
        token_reserves = virtual_token_reserves / (10 ** decimals)
        
        # Price = SOL reserves / Token reserves
        price = sol_reserves / token_reserves if token_reserves > 0 else 0.0
        
        return price
    except Exception as e:
        logging.error(f"Error calculating token price: {e}")
        return 0.0


def calculate_expected_tokens(buy_amount_sol: float, virtual_token_reserves: int, 
                             virtual_sol_reserves: int, decimals: int = 9) -> int:
    """
    Calculate expected token amount for a given SOL buy amount using constant product formula.
    
    Args:
        buy_amount_sol: Amount of SOL to spend
        virtual_token_reserves: Token reserves in the bonding curve
        virtual_sol_reserves: SOL reserves in the bonding curve (in lamports)
        decimals: Token decimals
    
    Returns:
        int: Expected token amount in base units
    """
    try:
        buy_lamports = int(buy_amount_sol * 1e9)
        
        # Constant product AMM formula: k = x * y
        k = virtual_token_reserves * virtual_sol_reserves
        
        # After adding SOL, calculate new reserves
        new_sol_reserves = virtual_sol_reserves + buy_lamports
        new_token_reserves = k // new_sol_reserves
        
        # Token amount out = difference in token reserves
        token_amount = virtual_token_reserves - new_token_reserves
        
        return token_amount
    except Exception as e:
        logging.error(f"Error calculating expected tokens: {e}")
        return 0


def calculate_market_cap(virtual_token_reserves: int, virtual_sol_reserves: int, 
                        total_supply: int, decimals: int = 9) -> float:
    """
    Calculate market cap based on bonding curve reserves.
    
    Args:
        virtual_token_reserves: Token reserves in the bonding curve
        virtual_sol_reserves: SOL reserves in the bonding curve (in lamports)
        total_supply: Total token supply in base units
        decimals: Token decimals
    
    Returns:
        float: Market cap in SOL
    """
    try:
        price = calculate_token_price(virtual_token_reserves, virtual_sol_reserves, decimals)
        total_supply_human = total_supply / (10 ** decimals)
        market_cap = price * total_supply_human
        return market_cap
    except Exception as e:
        logging.error(f"Error calculating market cap: {e}")
        return 0.0


def calculate_slippage(expected_tokens: int, received_tokens: int) -> float:
    """
    Calculate slippage in basis points.
    
    Args:
        expected_tokens: Expected token amount
        received_tokens: Actual received token amount
    
    Returns:
        float: Slippage in basis points (1 bp = 0.01%)
    """
    try:
        if expected_tokens == 0:
            return 0.0
        
        slippage_percent = ((expected_tokens - received_tokens) / expected_tokens) * 100
        slippage_bps = slippage_percent * 100  # Convert to basis points
        
        return slippage_bps
    except Exception as e:
        logging.error(f"Error calculating slippage: {e}")
        return 0.0


def calculate_exit_value(token_amount: int, virtual_token_reserves: int, 
                        virtual_sol_reserves: int, decimals: int = 9) -> float:
    """
    Calculate how much SOL you'd get for selling tokens.
    
    Args:
        token_amount: Amount of tokens to sell (in base units)
        virtual_token_reserves: Token reserves in bonding curve
        virtual_sol_reserves: SOL reserves in bonding curve (in lamports)
        decimals: Token decimals
    
    Returns:
        float: SOL amount you'd receive
    """
    try:
        # Constant product: k = x * y
        k = virtual_token_reserves * virtual_sol_reserves
        
        # After adding tokens back
        new_token_reserves = virtual_token_reserves + token_amount
        new_sol_reserves = k // new_token_reserves
        
        # SOL out = difference
        sol_lamports_out = virtual_sol_reserves - new_sol_reserves
        sol_out = sol_lamports_out / 1e9
        
        return sol_out
    except Exception as e:
        logging.error(f"Error calculating exit value: {e}")
        return 0.0


async def get_bonding_curve_state(client: AsyncClient, bonding_curve: Pubkey) -> Optional[Dict]:
    """
    Get current state of a bonding curve.
    
    Args:
        client: Solana RPC client
        bonding_curve: Bonding curve address
    
    Returns:
        dict: Bonding curve state or None
    """
    try:
        resp = await client.get_account_info(bonding_curve, commitment=Confirmed)
        if not resp.value or not resp.value.data:
            return None
        
        data_bytes = resp.value.data
        if len(data_bytes) < 41:
            return None
        
        virtual_token_reserves, virtual_sol_reserves, real_token_reserves, real_sol_reserves, token_total_supply, complete = struct.unpack("<QQQQQ?", data_bytes[:41])
        
        return {
            'virtual_token_reserves': virtual_token_reserves,
            'virtual_sol_reserves': virtual_sol_reserves,
            'real_token_reserves': real_token_reserves,
            'real_sol_reserves': real_sol_reserves,
            'token_total_supply': token_total_supply,
            'complete': complete
        }
    except Exception as e:
        logging.error(f"Error getting bonding curve state: {e}")
        return None


async def get_current_price(client: AsyncClient, bonding_curve: Pubkey, decimals: int = 9) -> float:
    """
    Get current price of a token from its bonding curve.
    
    Args:
        client: Solana RPC client
        bonding_curve: Bonding curve address
        decimals: Token decimals
    
    Returns:
        float: Current price in SOL per token
    """
    try:
        state = await get_bonding_curve_state(client, bonding_curve)
        if not state:
            return 0.0
        
        return calculate_token_price(
            state['virtual_token_reserves'],
            state['virtual_sol_reserves'],
            decimals
        )
    except Exception as e:
        logging.error(f"Error getting current price: {e}")
        return 0.0


async def get_token_balance(client: AsyncClient, token_account: Pubkey) -> int:
    """
    Get token balance from a token account.
    
    Args:
        client: Solana RPC client
        token_account: Token account address
    
    Returns:
        int: Token balance in base units
    """
    try:
        resp = await client.get_account_info(token_account, commitment=Confirmed)
        if not resp.value or not resp.value.data:
            return 0
        
        data = resp.value.data
        if len(data) < 72:
            return 0
        
        # Token account data layout: amount is at bytes 64-72
        amount = struct.unpack("<Q", data[64:72])[0]
        return amount
    except Exception as e:
        logging.error(f"Error getting token balance: {e}")
        return 0


# Formatting functions

def format_sol_amount(lamports: int) -> str:
    """Format lamports as human-readable SOL amount."""
    sol = lamports / 1e9
    return f"{sol:.6f} SOL"


def format_token_amount(base_units: int, decimals: int = 9) -> str:
    """Format base units as human-readable token amount."""
    amount = base_units / (10 ** decimals)
    return f"{amount:,.2f}"


def format_price(price_sol: float) -> str:
    """Format price in SOL."""
    if price_sol < 0.000001:
        return f"{price_sol:.10f} SOL"
    elif price_sol < 0.001:
        return f"{price_sol:.8f} SOL"
    else:
        return f"{price_sol:.6f} SOL"


def format_percentage(percent: float) -> str:
    """Format percentage with sign."""
    sign = "+" if percent > 0 else ""
    return f"{sign}{percent:.2f}%"


def format_market_cap(market_cap_sol: float, sol_price_usd: float = 150.0) -> str:
    """
    Format market cap in a human-readable way.
    
    Args:
        market_cap_sol: Market cap in SOL
        sol_price_usd: Current SOL price in USD (default 150)
    
    Returns:
        str: Formatted market cap string
    """
    try:
        market_cap_usd = market_cap_sol * sol_price_usd
        
        if market_cap_usd >= 1_000_000:
            return f"${market_cap_usd / 1_000_000:.2f}M"
        elif market_cap_usd >= 1_000:
            return f"${market_cap_usd / 1_000:.2f}K"
        else:
            return f"${market_cap_usd:.2f}"
    except Exception as e:
        logging.error(f"Error formatting market cap: {e}")
        return "$0"


def format_usd(amount_usd: float) -> str:
    """
    Format USD amount in human-readable way.
    
    Args:
        amount_usd: Amount in USD
    
    Returns:
        str: Formatted USD string
    """
    try:
        if amount_usd >= 1_000_000:
            return f"${amount_usd / 1_000_000:.2f}M"
        elif amount_usd >= 1_000:
            return f"${amount_usd / 1_000:.2f}K"
        elif amount_usd >= 1:
            return f"${amount_usd:.2f}"
        else:
            return f"${amount_usd:.4f}"
    except Exception as e:
        logging.error(f"Error formatting USD: {e}")
        return "$0"


async def calculate_position_pnl(
    client: AsyncClient,
    mint: Pubkey,
    wallet: Pubkey,
    buy_amount_sol: float
) -> Tuple[float, float, float]:
    """
    Calculate P/L for a position by checking current token balance and bonding curve price.
    
    Args:
        client: Solana RPC client
        mint: Token mint address
        wallet: Wallet address
        buy_amount_sol: Original SOL amount spent on purchase
    
    Returns:
        Tuple: (pnl_sol, current_value_sol, token_balance)
    """
    try:
        from spl.token.constants import ASSOCIATED_TOKEN_PROGRAM_ID
        
        # Detect token program
        mint_info = await client.get_account_info(mint)
        if not mint_info.value:
            return (0.0, 0.0, 0.0)
        
        TOKEN_2022 = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
        TOKEN_STANDARD = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
        
        if str(mint_info.value.owner) == str(TOKEN_2022):
            token_program = TOKEN_2022
        else:
            token_program = TOKEN_STANDARD
        
        # Get wallet's ATA
        ata = Pubkey.find_program_address(
            [bytes(wallet), bytes(token_program), bytes(mint)],
            ASSOCIATED_TOKEN_PROGRAM_ID
        )[0]
        
        # Check token balance
        ata_info = await client.get_account_info(ata)
        if not ata_info.value:
            return (0.0, 0.0, 0.0)  # No tokens held
        
        # Parse token account - amount is at offset 64
        data = ata_info.value.data
        token_balance = struct.unpack('<Q', data[64:72])[0]
        
        if token_balance == 0:
            return (-buy_amount_sol, 0.0, 0.0)  # Lost everything
        
        # Get bonding curve
        PUMP_PROGRAM = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")
        bonding_curve, _ = Pubkey.find_program_address([b"bonding-curve", bytes(mint)], PUMP_PROGRAM)
        
        bc_info = await client.get_account_info(bonding_curve)
        if not bc_info.value:
            # Bonding curve doesn't exist - token may have migrated
            # Can't calculate P/L without DEX price data
            return (0.0, 0.0, float(token_balance))
        
        bc_data = bc_info.value.data
        if len(bc_data) < 49:
            return (0.0, 0.0, float(token_balance))
        
        # Parse bonding curve: 8 disc + 5 u64s + 1 bool
        virtual_token_reserves = struct.unpack('<Q', bc_data[8:16])[0]
        virtual_sol_reserves = struct.unpack('<Q', bc_data[16:24])[0]
        complete = bc_data[48]
        
        if complete:
            # Token migrated to DEX - would need DEX price lookup
            return (0.0, 0.0, float(token_balance))
        
        # Calculate exit value
        current_value_sol = calculate_exit_value(
            token_balance, 
            virtual_token_reserves, 
            virtual_sol_reserves
        )
        
        pnl_sol = current_value_sol - buy_amount_sol
        
        return (pnl_sol, current_value_sol, float(token_balance))
        
    except Exception as e:
        logging.error(f"Error calculating position P/L: {e}")
        return (0.0, 0.0, 0.0)


async def update_all_positions_pnl(client: AsyncClient, wallet: Pubkey, trades: dict) -> dict:
    """
    Update P/L for all open positions.
    
    Args:
        client: Solana RPC client
        wallet: Wallet address
        trades: Dict of mint_address -> TradeEntry
    
    Returns:
        Dict of mint_address -> updated pnl
    """
    pnl_updates = {}
    
    for mint_address, trade in trades.items():
        try:
            mint = Pubkey.from_string(mint_address)
            pnl, current_value, _ = await calculate_position_pnl(
                client, mint, wallet, trade.buy_amount_sol
            )
            pnl_updates[mint_address] = pnl
        except Exception as e:
            logging.error(f"Error updating P/L for {mint_address}: {e}")
            pnl_updates[mint_address] = 0.0
    
    return pnl_updates