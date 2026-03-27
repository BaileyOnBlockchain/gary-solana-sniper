"""
Entry point for Solana memecoin sniper bot.
Orchestrates detection, filtering, trading, and monitoring.
// SECURITY: Never log private keys. Use .env for secrets.
"""
import asyncio
import logging
from src.config import Config
from src.detector import monitor_launches
from src.trader import execute_buy, monitor_post_buy
print("[IMPORT SUCCESS] Main orchestrator imports loaded.")

async def launch_callback(mint_address, creator_address, launch_data):
    success = await execute_buy(mint_address, creator_address, launch_data)
    if success:
        await monitor_post_buy(mint_address)

async def main():
    logging.basicConfig(level=getattr(Config, 'LOG_LEVEL', logging.INFO))
    await monitor_launches(launch_callback)

if __name__ == "__main__":
    asyncio.run(main())