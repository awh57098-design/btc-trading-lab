import hashlib
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from time import time

from live_quote import fetch_btc_quote
from market_data import minute_candles
from paper_trade import OrderError, account_snapshot, calculate_fill, order_price

ORDER_KRW = 100_000
DB_PATH = Path(__file__).resolve().parent / "paper_trade.sqlite"
logger = logging.getLogger(__name__)


def initialize(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS auto_settings (
                account_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL,
                started_at INTEGER NOT NULL,
                last_candle INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auto_reasons (
                trade_id INTEGER PRIMARY KEY REFERENCES paper_trades(id),
                account_id TEXT NOT NULL,
                candle_end INTEGER NOT NULL,
                reason TEXT NOT NULL,
                UNIQUE(account_id, candle_end)
            );
        """)


def account_key(browser_account):
    return hashlib.sha256(("automatic:" + browser_account).encode()).hexdigest()


def set_enabled(path, browser_account, enabled):
    account = account_key(browser_account)
    with closing(sqlite3.connect(path)) as db, db:
        if enabled:
            db.execute(
                """INSERT INTO auto_settings(account_id, enabled, started_at, status)
                   VALUES (?, 1, ?, '첫 신호 확인 대기 중')
                   ON CONFLICT(account_id) DO UPDATE SET enabled=1, started_at=excluded.started_at,
                   last_candle=0, status=excluded.status WHERE auto_settings.enabled=0""",
                (account, int(time() * 1000)),
            )
        else:
            db.execute("UPDATE auto_settings SET enabled=0, status='중지됨' WHERE account_id=?", (account,))


def snapshot(path, browser_account):
    account = account_key(browser_account)
    cash, sats, trades = account_snapshot(path, account, include_id=True)
    with closing(sqlite3.connect(path)) as db:
        settings = db.execute(
            "SELECT enabled, status, last_candle FROM auto_settings WHERE account_id=?", (account,)
        ).fetchone()
        ids = [trade["id"] for trade in trades]
        reasons = {}
        if ids:
            placeholders = ",".join("?" for _ in ids)
            reasons = dict(db.execute(
                f"SELECT trade_id, reason FROM auto_reasons WHERE account_id=? AND trade_id IN ({placeholders})",
                (account, *ids),
            ))
    for trade in trades:
        trade["reason"] = reasons.get(trade["id"], "")
    return cash, sats, trades, (settings or (0, "시작 전", 0))


def crossing(candles):
    if len(candles) < 21 or any(
        right["end"] - left["end"] != 60_000
        for left, right in zip(candles[-21:-1], candles[-20:])
    ):
        raise ValueError("연속된 1분봉 21개를 확보하지 못했어요.")
    closes = [candle["close"] for candle in candles[-21:]]
    short_before, long_before = sum(closes[-6:-1]), sum(closes[:-1])
    short, long = sum(closes[-5:]), sum(closes[-20:])
    previous, current = short_before * 4 - long_before, short * 4 - long
    if previous <= 0 < current:
        return "buy", f"5분 평균 {short/5:,.0f}원이 20분 평균 {long/20:,.0f}원을 위로 넘어 매수"
    if previous >= 0 > current:
        return "sell", f"5분 평균 {short/5:,.0f}원이 20분 평균 {long/20:,.0f}원 아래로 내려가 매도"
    return None, "이동평균 교차 대기 중"


def tick(path, fetch_candles=minute_candles, fetch_quote=fetch_btc_quote):
    with closing(sqlite3.connect(path)) as db:
        active = db.execute("SELECT account_id FROM auto_settings WHERE enabled=1").fetchall()
    if not active:
        return

    candles = fetch_candles(21)
    side, reason = crossing(candles)
    end = candles[-1]["end"]
    now = int(time() * 1000)
    if not 0 <= now - end <= 120_000:
        raise ValueError("최근 완료 1분봉을 확인할 수 없습니다.")
    price = None
    if side:
        quote = fetch_quote()
        price = order_price(quote, int(time() * 1000))
        if quote["trade_timestamp_ms"] < end:
            raise OrderError("신호 이후의 업비트 체결가를 기다리는 중입니다.")

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        for account, in active:
            row = db.execute(
                "SELECT enabled, started_at, last_candle FROM auto_settings WHERE account_id=?", (account,)
            ).fetchone()
            if not row or not row[0] or not row[1] < end or row[2] >= end:
                continue
            status = reason
            if side:
                db.execute("INSERT OR IGNORE INTO paper_accounts (id) VALUES (?)", (account,))
                cash, sats = db.execute(
                    "SELECT cash_krw, btc_sats FROM paper_accounts WHERE id=?", (account,)
                ).fetchone()
                try:
                    cash, sats, quantity, gross, fee = calculate_fill(
                        cash, sats, side, ORDER_KRW if side == "buy" else sats, price
                    )
                except OrderError as error:
                    status = f"{reason} 신호 · 미체결 ({error})"
                else:
                    executed = int(time() * 1000)
                    db.execute("UPDATE paper_accounts SET cash_krw=?, btc_sats=? WHERE id=?", (cash, sats, account))
                    # Negative IDs are reserved for the worker; direct orders use positive random IDs.
                    next_id = db.execute("SELECT min(id) FROM paper_trades WHERE id < 0").fetchone()[0]
                    trade_id = (next_id or 0) - 1
                    db.execute(
                        """INSERT INTO paper_trades
                           (id, account_id, side, price_krw, quantity_sats, amount_krw, fee_krw, executed_at_ms)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (trade_id, account, side, price, quantity, gross, fee, executed),
                    )
                    db.execute(
                        "INSERT INTO auto_reasons VALUES (?, ?, ?, ?)",
                        (trade_id, account, end, reason + " · 신호 이후 최근 체결가 사용"),
                    )
                    status = f"{reason} 체결"
            db.execute("UPDATE auto_settings SET last_candle=?, status=? WHERE account_id=?", (end, status, account))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    initialize(DB_PATH)
    try:
        tick(DB_PATH)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        logger.exception("자동매매용 업비트 시세 조회 실패")
        with closing(sqlite3.connect(DB_PATH)) as db, db:
            db.execute("UPDATE auto_settings SET status='시세 확인 지연 · 다음 주기에 재시도' WHERE enabled=1")

