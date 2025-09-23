import time
import json
import datetime
import pandas as pd
import logging as logger
from utils import get_ltp
from urls import contracts_df
from SmartApi.smartWebSocketV2 import SmartWebSocketV2


# ---------------- CONFIG ----------------
DRY_RUN = False   # <--- Toggle this for dry run vs live trading
LOTS = 2          # Fixed 2 lots (from client)
STOPLOSS = 25
TARGET = 50
MAX_TRADES = 2

with open("config2.json") as f:
    config = json.load(f)

# ---------------- LOGIN ----------------
# smartApi = SmartConnect(config["api_key"])
# totp = pyotp.TOTP(config["totp_secret"]).now()
# data = smartApi.generateSession(config["client_id"], config["pin"], totp)
# authToken = data['data']['jwtToken']
# feedToken = smartApi.getfeedToken()


# ---------------- SYMBOL / LOT DETECTION ----------------
def find_atm_option(spot_price, option_type):
    """Find ATM CE/PE option from contracts_df and return (symbol, token, lot_size).
       We round strike to nearest 50 (as in your original logic).
    """
    strike = round(spot_price / 50) * 50
    strike_str = str(int(strike))

    # columns we may see: name/instrumenttype/symbol/expiry/token
    # make case-insensitive matching
    df = contracts_df.copy()
    # normalize column names lower-case for safe access
    df.columns = [c.lower() for c in df.columns]

    # find candidate rows — name == NIFTY, instrumenttype == OPTIDX, symbol endswith CE/PE
    mask = (
        (df.get("name", "").str.upper() == "NIFTY") &
        (df.get("instrumenttype", "").str.upper() == "OPTIDX") &
        (df.get("symbol", "").str.endswith(option_type.upper()))
    )

    subset = df[mask]
    if subset.empty:
        logger.error("No %s rows matching NIFTY+OPTIDX found in contracts.", option_type)
        return None, None, None

    # filter for strike string in symbol
    subset = subset[subset["symbol"].str.contains(strike_str)]
    if subset.empty:
        logger.error("No %s found for strike %s", option_type, strike)
        return None, None, None

    # parse expiry and sort ascending
    if "expiry" in subset.columns:
        try:
            print("aa1")
            subset["expiry_dt"] = pd.to_datetime(subset["expiry"], errors="coerce")
            print("aa2")
            subset = subset.sort_values("expiry_dt")
        except Exception:
            pass

    row = subset.iloc[0]
    print("a1")

    # token column keys to try
    token = None
    for tk in ("token", "symboltoken", "tokenid", "instrument_token"):
        if tk in row.index and pd.notna(row[tk]):
            token = str(row[tk])
            break

    # find lot size with common keys
    lot_size = None
    for lk in ("lot_size", "lotsize", "lotsize", "lots", "lot", "lot_size_in_contract"):
        if lk in row.index and pd.notna(row[lk]):
            try:
                lot_size = int(row[lk])
                break
            except Exception:
                continue

    if token is None:
        logger.warning("Could not find token for selected row: %s", row.to_dict())
        return None, None, None

    if lot_size is None:
        logger.warning("Could not detect lot_size for %s. Defaulting to 1 (unsafe). Row: %s", row.get("symbol", "<no-symbol>"), row.to_dict())
        lot_size = 1

    print("a2")

    logger.info("Picked %s | Exp:%s | Token:%s | LotSize:%s", row.get("symbol", "<no-symbol>"), row.get("expiry", "<no-expiry>"), token, lot_size)
    return row.get("symbol"), token, lot_size


# ---------------- TRADE MONITOR ----------------
def monitor_trade(smartApi, authToken, feedToken, symbol, token, side):
    """Monitors an opened option position using websocket ticks; exits on SL/TARGET/time or manual close."""
    try:
        entry_price = get_ltp("NFO", symbol, token, smartApi)
    except Exception as e:
        logger.error("Failed getting option LTP for monitoring: %s", e)
        return

    print("c1")

    sl = entry_price - STOPLOSS
    target = entry_price + TARGET
    logger.info("Monitoring %s | Entry=%s | SL=%s | Target=%s", symbol, entry_price, sl, target)
    print("c2")

    sws = SmartWebSocketV2(authToken, config["api_key"], config["client_id"], feedToken)
    token_list = [{"exchangeType": 2, "tokens": [str(token)]}]  # NFO = 2

    # safety / timeout
    start_ts = datetime.datetime.now()
    max_monitor_seconds = 60 * 60  # 1 hour default (adjust as needed)

    # Handlers (nested so they can access sl/target/sws)
    def on_data(wsapp, message):
        try:
            # parse LTP from websocket message
            if isinstance(message, dict):
                if "last_traded_price" in message:
                    ltp = float(message["last_traded_price"]) / 100.0  # if broker sends paise
                elif "ltp" in message:
                    ltp = float(message["ltp"])
                else:
                    inner = message.get("data") or message.get("payload") or {}
                    if "last_traded_price" in inner:
                        ltp = float(inner["last_traded_price"]) / 100.0
                    else:
                        ltp = float(inner.get("ltp", 0))
            else:
                ltp = float(message)

            logger.info(f"Tick: {ltp}")

            if ltp <= sl:
                logger.info("STOPLOSS hit ❌ Exiting trade")
                sws.close_connection()
            elif ltp >= target:
                logger.info("TARGET hit ✅ Exiting trade")
                sws.close_connection()
            elif datetime.datetime.now().time() >= datetime.time(15, 15):
                logger.info("Time exit (3:15) Exiting trade")
                sws.close_connection()

        except Exception as e:
            logger.error(f"Error in on_data: {e}")

    # # Handlers (nested so they can access sl/target/sws)
    # def on_data(wsapp, message):
    #     try:
    #         # try different message formats
    #         if isinstance(message, dict):
    #             if "last_traded_price" in message:
    #                 ltp = float(message["last_traded_price"]) / 100.0  # if paise
    #             elif "ltp" in message:
    #                 ltp = float(message["ltp"])
    #             else:
    #                 # some feeds include nested dict
    #                 inner = message.get("data") or message.get("payload") or {}
    #                 ltp = float(inner.get("last_traded_price", inner.get("ltp", 0))) / (100.0 if int(inner.get("last_traded_price", 0)) > 10000 else 1.0)
    #         else:
    #             ltp = float(message)
    #     except Exception:
    #         logger.exception("Could not parse LTP from websocket message: %s", message)
    #         return

    #     logger.info("Tick: %s", ltp)
    #     try:
    #         if ltp <= sl:
    #             logger.info("STOPLOSS hit ❌ Exiting trade")
    #             try:
    #                 sws.close_connection()
    #             except Exception:
    #                 pass
    #         elif ltp >= target:
    #             logger.info("TARGET hit ✅ Exiting trade")
    #             try:
    #                 sws.close_connection()
    #             except Exception:
    #                 pass
    #         elif datetime.datetime.now() >= (start_ts + datetime.timedelta(seconds=MAX_MONITOR_SECONDS)):
    #             logger.info("Max monitor time reached. Exiting trade")
    #             try:
    #                 sws.close_connection()
    #             except Exception:
    #                 pass
    #         elif datetime.datetime.now().time() >= datetime.time(15, 15):
    #             logger.info("Time exit (15:15) Exiting trade")
    #             try:
    #                 sws.close_connection()
    #             except Exception:
    #                 pass
    #     except Exception:
    #         logger.exception("Error in on_data processing")

    def on_open(wsapp):
        logger.info("WebSocket open, subscribing...")
        try:
            sws.subscribe("corr-123", 1, token_list)
        except Exception:
            logger.exception("Failed to subscribe via websocket")

    def on_error(wsapp, error):
        logger.error("WebSocket error: %s", error)
        try:
            sws.close_connection()
        except Exception:
            pass

    def on_close(wsapp):
        logger.info("WebSocket closed")

    # attach handlers
    sws.on_open = on_open
    sws.on_data = on_data
    sws.on_error = on_error
    sws.on_close = on_close

    # connect (implementation detail: may block until close or be non-blocking)
    try:
        sws.connect()
    except Exception:
        # If connect raises, log and return
        logger.exception("WebSocket connection failed in monitor_trade")
        return

    # If SmartWebSocketV2.connect() is non-blocking, keep the function alive until socket is closed.
    # Many implementations provide a flag or method to check connection state; we'll try common names.
    # This loop is guarded/short to avoid busy-waiting; it will exit if a connection-check method exists and returns False.
    for _ in range(0, 3600):  # up to ~3600 * 0.5s = 30 minutes - will exit sooner if socket closed
        try:
            # Try different connection-state attributes/methods
            if hasattr(sws, "is_connection_open") and callable(getattr(sws, "is_connection_open")):
                if not sws.is_connection_open():
                    break
            elif hasattr(sws, "is_connected") and callable(getattr(sws, "is_connected")):
                if not sws.is_connected():
                    break
            elif hasattr(sws, "connected"):
                if not getattr(sws, "connected"):
                    break
            # else no reliable API — rely on exception or external close; sleep small
        except Exception:
            # if something goes wrong while checking, just continue and allow termination via close_connection
            pass
        time.sleep(0.5)

    logger.info("Ended monitoring for %s", symbol)
