import os
import sys
import json
import pandas as pd
import logging as logger


# ---------------- FILES / URLS ----------------
SCRIP_MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
SCRIP_MASTER_FILE = "OpenAPIScripMaster.json"


# Read contracts into a normalized DataFrame (robust to nested JSON)
if not os.path.exists(SCRIP_MASTER_FILE):
    logger.error("No contracts file found at %s. Aborting.", SCRIP_MASTER_FILE)
    sys.exit(1)

try:
    # read raw JSON
    raw = json.load(open(SCRIP_MASTER_FILE, "r", encoding="utf-8"))
    # typical file has key 'data' which is a list of contract dicts
    if isinstance(raw, dict) and "data" in raw and isinstance(raw["data"], list):
        contracts_df = pd.json_normalize(raw["data"])
    elif isinstance(raw, list):
        contracts_df = pd.json_normalize(raw)
    else:
        # fallback: try to let pandas parse
        contracts_df = pd.read_json(SCRIP_MASTER_FILE)
except Exception as e:
    logger.error("Could not read/normalize contracts file: %s", e)
    raise

logger.info("Loaded contracts with columns: %s", list(contracts_df.columns)[:30])

