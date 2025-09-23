import time
import json
import datetime
import logging as logger

with open("config2.json") as f:
    config = json.load(f)

DRY_RUN = False

# ---------------- HELPERS ----------------
def wait_until(target_time="09:20"):
    """Pause execution until target time (HH:MM 24h)"""
    logger.info("Waiting until %s", target_time)
    while datetime.datetime.now().strftime("%H:%M") < target_time:
        time.sleep(5)

# def get_candle_data(symboltoken, fromtime, totime, interval="FIVE_MINUTE", smartApi):
#     params = {
#         "exchange": "NSE",
#         "symboltoken": symboltoken,
#         "interval": interval,
#         "fromdate": fromtime,
#         "todate": totime
#     }
#     return smartApi.getCandleData(params)

def get_ltp(exchange, tradingsymbol, token, smartApi):
    """Return LTP as float (rupees)."""
    resp = smartApi.ltpData(exchange, tradingsymbol, token)
    # defensive parsing
    try:
        ltp = resp["data"]["ltp"]
        return float(ltp)
    except Exception:
        # fallback if structure different
        if isinstance(resp, dict):
            # try other keys
            for k in ("ltp", "last_traded_price"):
                if k in resp.get("data", {}):
                    return float(resp["data"][k])
        raise

def place_order(smartApi, symboltoken, tradingsymbol, side, qty, lot_size=None):
    """Place order, with optional guard check for lot multiples.
    Returns broker response or DRYRUN string.
    """
    if lot_size:
        try:
            if int(qty) % int(lot_size) != 0:
                logger.error("Quantity %s is not multiple of lot_size %s. Aborting order.", qty, lot_size)
                return {"status": False, "message": "Invalid qty multiple of lot_size"}
        except Exception as e:
            logger.error("Error validating lot_size: %s", e)
            return {"status": False, "message": "Error validating lot_size"}

    if DRY_RUN:
        logger.info("[DRY RUN] %s %s x %s", side, tradingsymbol, qty)
        return "DRYRUN123"

    orderparams = {
        "variety": "NORMAL",
        "tradingsymbol": tradingsymbol,
        "symboltoken": symboltoken,
        "transactiontype": side,
        "exchange": "NFO",
        "ordertype": "MARKET",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "quantity": str(qty)
    }

    try:
        resp = smartApi.placeOrder(orderparams)
        # broker typically returns dict with status/message — return as-is
        return resp
    except Exception as e:
        logger.exception("Exception placing order: %s", e)
        return {"status": False, "message": str(e)}
