import logging as logger
from Logic import run_strategy
# ---------------- RUN ----------------
if __name__ == "__main__":
    try:
        run_strategy()
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
    except Exception:
        logger.exception("Unhandled exception in main")
    logger.info("Strategy Finished. Auto square-off at 3:30 if any open positions.")

