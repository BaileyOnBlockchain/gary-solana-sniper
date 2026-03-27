"""
Configuration saver - writes settings back to .env file.
"""
import os


def save_config_to_env(
    buy_amount=None,
    buy_jitter=None,
    jito_tip=None,
    dry_run=None,
    require_creator_buy=None,
    max_creator_supply=None,
    take_profit_tiers=None,
    trailing_stop_pct=None,
    env_path=".env"
):
    """
    Save configuration values to .env file.
    Only updates specified values, preserves others.
    """
    # Read existing .env content
    env_vars = {}
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, _, value = line.partition('=')
                    env_vars[key.strip()] = value.strip()
    
    # Update values if provided
    if buy_amount is not None:
        env_vars['BUY_AMOUNT'] = str(buy_amount)
    
    if buy_jitter is not None:
        env_vars['BUY_JITTER'] = str(buy_jitter)
    
    if jito_tip is not None:
        env_vars['JITO_TIP'] = str(jito_tip)
    
    if dry_run is not None:
        env_vars['DRY_RUN'] = str(dry_run).lower()
    
    if require_creator_buy is not None:
        env_vars['REQUIRE_CREATOR_BUY'] = str(require_creator_buy).lower()
    
    if max_creator_supply is not None:
        env_vars['MAX_CREATOR_SUPPLY'] = str(max_creator_supply)
    
    if take_profit_tiers is not None:
        if isinstance(take_profit_tiers, list):
            env_vars['TAKE_PROFIT_TIERS'] = ','.join(str(t) for t in take_profit_tiers)
        else:
            env_vars['TAKE_PROFIT_TIERS'] = str(take_profit_tiers)
    
    if trailing_stop_pct is not None:
        env_vars['TRAILING_STOP_PCT'] = str(trailing_stop_pct)
    
    # Write back to .env file
    with open(env_path, 'w') as f:
        for key, value in env_vars.items():
            f.write(f"{key}={value}\n")
    
    print(f"[CONFIG] Saved configuration to {env_path}")
    return True