"""
Configuration loader for Solana memecoin sniper bot.
Loads settings from .env for security and flexibility.
"""
import os
from dotenv import load_dotenv

load_dotenv()

from solders.pubkey import Pubkey
print("[IMPORT SUCCESS] Config imports loaded.")

class Config:
    # RPC URLs
    PRIMARY_RPC = os.getenv("PRIMARY_RPC")
    if not PRIMARY_RPC:
        raise ValueError("PRIMARY_RPC environment variable is required")

    FALLBACK_RPC = os.getenv("FALLBACK_RPC", PRIMARY_RPC)  # Use primary as fallback if not set

    # QuickNode gRPC credentials (for detector)
    QUICKNODE_GRPC_HOST = os.getenv("QUICKNODE_GRPC_HOST")
    QUICKNODE_GRPC_TOKEN = os.getenv("QUICKNODE_GRPC_TOKEN")

    # ShredStream / SlotStream settings
    SHREDSTREAM_URL = os.getenv("SHREDSTREAM_URL")
    SLOTSTREAM_URL = os.getenv("SLOTSTREAM_URL")

    # Priority fee settings
    PRIORITY_FEE_ENABLED = os.getenv("PRIORITY_FEE_ENABLED", "true").lower() in ("true", "1", "yes")
    PRIORITY_FEE_CAP = float(os.getenv("PRIORITY_FEE_CAP", "0.01"))  # Max fee in SOL
    COMPUTE_UNITS = int(os.getenv("COMPUTE_UNITS", "200000"))  # Compute units to request

    # Ultra-fast detection settings (sub-400ms optimization)
    # DISABLED by default to use polling method which is more reliable
    ENABLE_ULTRA_FAST_DETECTION = os.getenv("ENABLE_ULTRA_FAST_DETECTION", "false").lower() in ("true", "1", "yes")
    DETECTION_JITTER_MS = int(os.getenv("DETECTION_JITTER_MS", "50"))  # Max additional delay in ms
    USE_WEBSOCKET_STREAMING = os.getenv("USE_WEBSOCKET_STREAMING", "false").lower() in ("true", "1", "yes")
    WEBSOCKET_CONNECTIONS = int(os.getenv("WEBSOCKET_CONNECTIONS", "3"))  # Number of parallel connections
    PRIORITY_RPC_ENDPOINT = os.getenv("PRIORITY_RPC_ENDPOINT", "")  # High-performance RPC endpoint

    # Advanced detection settings - DISABLED by default for stability
    ENABLE_RAYDIUM_WATCH = os.getenv("ENABLE_RAYDIUM_WATCH", "false").lower() in ("true", "1", "yes")
    ENABLE_SERUM_WATCH = os.getenv("ENABLE_SERUM_WATCH", "false").lower() in ("true", "1", "yes")
    ENABLE_JUPITER_WATCH = os.getenv("ENABLE_JUPITER_WATCH", "false").lower() in ("true", "1", "yes")
    ENABLE_ORCA_WATCH = os.getenv("ENABLE_ORCA_WATCH", "false").lower() in ("true", "1", "yes")

    # Private keys (comma-separated for multi-wallet support later)
    PRIVATE_KEYS_RAW = os.getenv("PRIVATE_KEYS", "")
    if not PRIVATE_KEYS_RAW:
        raise ValueError("PRIVATE_KEYS environment variable is required")

    PRIVATE_KEYS = [k.strip() for k in PRIVATE_KEYS_RAW.split(",") if k.strip()]

    if not PRIVATE_KEYS:
        raise ValueError("At least one private key must be provided in PRIVATE_KEYS")

    # Trading settings
    try:
        JITO_TIP = float(os.getenv("JITO_TIP", "0.01"))
    except ValueError:
        print("[WARNING] Invalid JITO_TIP value, using default 0.01")
        JITO_TIP = 0.01

    try:
        BUY_AMOUNT = float(os.getenv("BUY_AMOUNT", "0.05"))
    except ValueError:
        print("[WARNING] Invalid BUY_AMOUNT value, using default 0.05")
        BUY_AMOUNT = 0.05

    try:
        BUY_JITTER = int(os.getenv("BUY_JITTER", "0"))  # Changed default to 0 for faster execution
    except ValueError:
        print("[WARNING] Invalid BUY_JITTER value, using default 0")
        BUY_JITTER = 0

    # Sell / TP settings
    try:
        TAKE_PROFIT_TIERS = [
            float(x.strip()) for x in os.getenv("TAKE_PROFIT_TIERS", "2,5,10").split(",") if x.strip()
        ]
    except ValueError:
        print("[WARNING] Invalid TAKE_PROFIT_TIERS value, using default [2, 5, 10]")
        TAKE_PROFIT_TIERS = [2.0, 5.0, 10.0]

    try:
        TRAILING_STOP_PCT = float(os.getenv("TRAILING_STOP_PCT", "20")) / 100.0  # convert % to decimal
    except ValueError:
        print("[WARNING] Invalid TRAILING_STOP_PCT value, using default 0.20")
        TRAILING_STOP_PCT = 0.20

    # Anti-rug filters - RELAXED for testing
    try:
        MAX_CREATOR_SUPPLY = float(os.getenv("MAX_CREATOR_SUPPLY", "1.0"))  # Allow 100% for testing
    except ValueError:
        print("[WARNING] Invalid MAX_CREATOR_SUPPLY value, using default 1.0")
        MAX_CREATOR_SUPPLY = 1.0

    REQUIRE_CREATOR_BUY = os.getenv("REQUIRE_CREATOR_BUY", "false").lower() in ("true", "1", "yes")
    TWITTER_VOLUME_CHECK = os.getenv("TWITTER_VOLUME_CHECK", "false").lower() in ("true", "1", "yes")
    BLACKLIST = [addr.strip() for addr in os.getenv("BLACKLIST", "").split(",") if addr.strip()]

    # Logging and safety
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    dry_run_value = os.getenv("DRY_RUN", "true").lower()  # Keep dry run on by default for safety
    DRY_RUN = dry_run_value in ("true", "1", "yes")
    print(f"[CONFIG DEBUG] DRY_RUN raw value: '{dry_run_value}', parsed as: {DRY_RUN}")

    # Pump.fun program (constant)
    PUMP_FUN_PROGRAM = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")

    # Dynamic retry settings - OPTIMIZED for faster execution and higher success rate
    INITIAL_RETRY_DELAY = 0.02  # Reduced from 0.05 to 0.02 for faster polling
    MAX_RETRY_DELAY = 0.2       # Reduced from 0.3 to 0.2
    MAX_RETRY_ATTEMPTS = 100    # Increased from 50 to 100 for maximum chances

    @classmethod
    def validate_config(cls):
        """Validate the configuration settings."""
        if cls.JITO_TIP < 0:
            raise ValueError("JITO_TIP must be non-negative")
        if cls.BUY_AMOUNT <= 0:
            raise ValueError("BUY_AMOUNT must be positive")
        if cls.BUY_JITTER < 0:
            raise ValueError("BUY_JITTER must be non-negative")
        if any(tier <= 0 for tier in cls.TAKE_PROFIT_TIERS):
            raise ValueError("All TAKE_PROFIT_TIERS values must be positive")
        if cls.TRAILING_STOP_PCT < 0 or cls.TRAILING_STOP_PCT > 1:
            raise ValueError("TRAILING_STOP_PCT must be between 0 and 1")
        if cls.MAX_CREATOR_SUPPLY < 0:
            raise ValueError("MAX_CREATOR_SUPPLY must be non-negative")
        if cls.PRIORITY_FEE_CAP < 0:
            raise ValueError("PRIORITY_FEE_CAP must be non-negative")
        if cls.INITIAL_RETRY_DELAY < 0:
            raise ValueError("INITIAL_RETRY_DELAY must be non-negative")
        if cls.MAX_RETRY_DELAY < 0:
            raise ValueError("MAX_RETRY_DELAY must be non-negative")
        if cls.MAX_RETRY_ATTEMPTS <= 0:
            raise ValueError("MAX_RETRY_ATTEMPTS must be positive")

        print("[CONFIG] Configuration validation passed!")