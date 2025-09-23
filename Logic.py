import pyotp
import os
import sys
import json
import time
import datetime
import pandas as pd
import logging as logger
from SmartApi import SmartConnect
from utils import wait_until, get_ltp, place_order
from handler import find_atm_option, monitor_trade


# ---------------- CONFIG ----------------
DRY_RUN = False   # <--- Toggle this for dry run vs live trading
LOTS = 2          # Fixed 2 lots (from client)
STOPLOSS = 25
TARGET = 50
MAX_TRADES = 2


# ---------------- LOAD CONFIG ----------------
if not os.path.exists("config2.json"):
    logger.error("Missing config.json — create it with api_key, client_id, pin, totp_secret")
    sys.exit(1)

with open("config2.json") as f:
    config = json.load(f)


# ---------------- LOGIN ----------------
smartApi = SmartConnect(config["api_key"])
totp = pyotp.TOTP(config["totp_secret"]).now()
data = smartApi.generateSession(config["client_id"], config["pin"], totp)

if not data.get("status"):
    logger.error("Login Failed: %s", data)
    sys.exit(1)

logger.info("Login successful ✅")
authToken = data['data']['jwtToken']
feedToken = smartApi.getfeedToken()

# ---------------- STRATEGY ----------------
def run_strategy():
    wait_until("09:20")
    today = datetime.date.today().strftime("%Y-%m-%d")

    # Step 1: Collect 9:20 - 9:30 range using 1-min candles
    fromtime = f"{today} 09:20"
    totime   = f"{today} 09:30"
    nifty_token = "99926000"  # Nifty 50 spot index token (as used in your environment)

    params = {
        "exchange": "NSE",
        "symboltoken": nifty_token,
        "interval": "ONE_MINUTE",   # fetch 1-min candles
        "fromdate": fromtime,
        "todate": totime
    }
    candles = smartApi.getCandleData(params)

    if not candles.get("status"):
        logger.error("Candle fetch failed: %s", candles)
        return

    # Convert to DataFrame (defensive)
    try:
        df = pd.DataFrame(candles["data"], columns=["time","open","high","low","close","volume"])
    except Exception as e:
        # try generic
        df = pd.DataFrame(candles["data"])
        raise e

    # Calculate breakout range from all 1-min candles between 9:20–9:30
    if "high" not in df.columns or "low" not in df.columns:
        logger.error("Candle data format unexpected: columns=%s", df.columns)
        return

    range_high = df["high"].max()
    range_low  = df["low"].min()
    logger.info("Range High=%s, Range Low=%s", range_high, range_low)

    # Step 2: Monitor breakout
    trades_taken = 0
    breakout_side = None

    while trades_taken < MAX_TRADES:
        try:
            spot_price = get_ltp("NSE", "NIFTY", nifty_token, smartApi)
        except Exception as e:
            logger.error("Failed to fetch spot LTP: %s", e)
            time.sleep(5)
            continue

        # BUY side breakout (spot > morning range high) — we go long CE
        if spot_price > range_high and breakout_side != "BUY":
            breakout_side = "BUY"
            symbol, token, lot_size = find_atm_option(spot_price, "CE")
            print("b1")
            if not symbol or not token:
                logger.error("Could not find CE option — skipping order")
            else:
                qty = int(LOTS) * int(lot_size)        # correct quantity = lots * lot_size

                logger.info("Placing BUY CE: symbol=%s, lots=%s, lot_size=%s, qty=%s", symbol, LOTS, lot_size, qty)
                order_resp = place_order(smartApi, token, symbol, "BUY", qty, lot_size=lot_size)
                # handle order response
                if isinstance(order_resp, dict) and not order_resp.get("status", True):
                    logger.error("Order failed: %s", order_resp)
                else:
                    logger.info("Entered CE: %s | OrderResp=%s", symbol, order_resp)
                    monitor_trade(smartApi, authToken, feedToken, symbol, token, "BUY")
                    trades_taken += 1

        # SELL side breakout (spot < morning range low) — we go long PE
        elif spot_price < range_low and breakout_side != "SELL":
            breakout_side = "SELL"
            symbol, token, lot_size = find_atm_option(spot_price, "PE")
            if not symbol or not token:
                logger.error("Could not find PE option — skipping order")
            else:
                qty = int(LOTS) * int(lot_size)
                logger.info("Placing BUY PE: symbol=%s, lots=%s, lot_size=%s, qty=%s", symbol, LOTS, lot_size, qty)
                order_resp = place_order(smartApi, token, symbol, "BUY", qty, lot_size=lot_size)
                if isinstance(order_resp, dict) and not order_resp.get("status", True):
                    logger.error("Order failed: %s", order_resp)
                else:
                    logger.info("Entered PE: %s | OrderResp=%s", symbol, order_resp)
                    monitor_trade(smartApi, authToken, feedToken, symbol, token, "SELL")
                    trades_taken += 1

        time.sleep(5)
