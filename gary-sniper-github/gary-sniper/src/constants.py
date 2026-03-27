"""
Constants – single source of truth for programs, discriminators, PDAs
Change once, bot everywhere updated – no more copy-paste cancer
"""
from solders.pubkey import Pubkey

# Pump.fun
PUMP_FUN_PROGRAM = Pubkey.from_string("6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P")
PUMP_GLOBAL = Pubkey.from_string("4wTV1YmiEkRvAtNtsSGPtUrqRYQMe5SKy2uB4Jjaxnjf")
PUMP_FEE_RECIPIENT = Pubkey.from_string("CebN5WGQ4jvKzbpqMr2YZvqu1pMDU4VbTWaZChc4r2F3")
PUMP_EVENT_AUTHORITY = Pubkey.from_string("Ce6TQqeRov3iEJaXZNbosKPtfgvp6c6tBs1FUpr9c2MX")

# Discriminators (first 8 bytes SHA256("global:method"))
PUMP_CREATE_DISC = bytes([24, 30, 200, 40, 5, 28, 7, 119])     # create
PUMP_BUY_DISC    = bytes([169, 10, 135, 5, 163, 10, 243, 47])  # buy
PUMP_SELL_DISC   = bytes([51, 230, 133, 164, 1, 127, 131, 173]) # sell – for future exit logic

# Token standards
TOKEN_PROGRAM = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
ATA_PROGRAM   = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25k6XcKZBpGfq")
SYSTEM_PROG   = Pubkey.from_string("11111111111111111111111111111111")

# Raydium (advanced detection)
RAYDIUM_AMM = Pubkey.from_string("675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8")

# Jupiter (for exit routing later)
JUPITER_V6 = Pubkey.from_string("JUP6LkbZbjS1jKKwapdHNy74zcZ3tLU8u9eoV3LqKQ1")