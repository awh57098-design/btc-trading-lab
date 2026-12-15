import logging
import sqlite3
from time import monotonic, sleep

import desk_engine as engine
from desk_market import fetch_books, fetch_quotes


def run():
    logging.basicConfig(level=logging.INFO)
    engine.initialize()
    from threading import Thread
    from studio import radar_loop
    Thread(target=radar_loop, daemon=True).start()
    logging.info("Desk worker started with 5 second market checks when orders or positions are active")
    report_at = 0
    while True:
        started = monotonic()
        try:
            markets = engine.ready_markets()
            if markets:
                engine.process(engine.DB, fetch_quotes(markets), fetch_books(markets))
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            if monotonic() >= report_at:
                logging.exception("Desk market check failed; will retry")
                report_at = monotonic() + 30
        sleep(max(.1, 5 - (monotonic() - started)))


if __name__ == "__main__":
    run()

