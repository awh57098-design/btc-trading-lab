import hashlib
import hmac
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from secrets import randbits
from time import time

SATS_PER_BTC = 100_000_000
STARTING_CASH = 1_000_000
COOKIE = "btc_paper_account"
KST = timezone(timedelta(hours=9))


class OrderError(ValueError):
    pass


def valid_account(account_id):
    return re.fullmatch(r"[0-9a-f]{64}", account_id) is not None


def btc_display(sats):
    whole, fraction = divmod(sats, SATS_PER_BTC)
    return f"{whole}.{fraction:08d}"


def account_snapshot(path, account_id, include_id=False):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        balance = db.execute(
            "SELECT cash_krw, btc_sats FROM paper_accounts WHERE id = ?", (account_id,)
        ).fetchone()
        trades = db.execute(
            """SELECT id, side, price_krw, quantity_sats, amount_krw, fee_krw, executed_at_ms
               FROM paper_trades WHERE account_id = ?
               ORDER BY executed_at_ms DESC, id DESC LIMIT 15""",
            (account_id,),
        ).fetchall()
    cash, sats = balance if balance is not None else (STARTING_CASH, 0)
    history = []
    for row in trades:
        trade = dict(row)
        if not include_id:
            del trade["id"]
        trade["quantity"] = btc_display(trade["quantity_sats"])
        executed = datetime.fromtimestamp(trade["executed_at_ms"] / 1000, tz=KST)
        trade["time"] = executed.strftime("%m/%d %H:%M:%S")
        history.append(trade)
    return cash, sats, history


def sign_order(account_id, order_id):
    return hmac.new(bytes.fromhex(account_id), f"paper-order:{order_id}".encode(), hashlib.sha256).hexdigest()


def make_order_token(account_id):
    order_id = (randbits(62) | (1 << 62))
    return f"{order_id}.{sign_order(account_id, order_id)}"


def read_order_token(account_id, token):
    match = re.fullmatch(r"([1-9][0-9]{0,18})\.([0-9a-f]{64})", token)
    if not match:
        return None
    order_id = int(match[1])
    if order_id >= 1 << 63 or not hmac.compare_digest(match[2], sign_order(account_id, order_id)):
        return None
    return order_id


def parse_order(side, raw_amount):
    if side == "buy":
        if re.fullmatch(r"[1-9][0-9]{0,9}", raw_amount):
            return int(raw_amount)
        raise OrderError("매수 금액은 원 단위의 양수로 입력해 주세요.")
    if side == "sell":
        if re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,8})?", raw_amount):
            whole, _, fraction = raw_amount.partition(".")
            sats = int(whole) * SATS_PER_BTC + int(fraction.ljust(8, "0"))
            if sats > 0:
                return sats
        raise OrderError("매도할 BTC 수량을 소수점 8자리 이내로 입력해 주세요.")
    raise OrderError("매수 또는 매도를 선택해 주세요.")


def order_price(quote, executed_at):
    price = int(quote["price_krw"])
    trade_time = int(quote["trade_timestamp_ms"])
    if price <= 0 or not -10_000 <= executed_at - trade_time <= 120_000:
        raise OrderError("최근 시세를 확인할 수 없어요. 잠시 후 다시 주문해 주세요.")
    return price


def calculate_fill(cash, sats, side, order_amount, price):
    if side == "buy":
        quantity = order_amount * SATS_PER_BTC // price
        gross = (quantity * price + SATS_PER_BTC - 1) // SATS_PER_BTC
        fee = (gross + 1999) // 2000
        if not quantity:
            raise OrderError("매수 금액이 너무 작아요.")
        if gross + fee > cash:
            raise OrderError("수수료를 포함한 주문 금액이 원화 잔고보다 많아요.")
        cash -= gross + fee
        sats += quantity
    else:
        quantity = order_amount
        if not quantity:
            raise OrderError("매도할 BTC가 없어요.")
        if quantity > sats:
            raise OrderError("매도할 수량이 보유 BTC보다 많아요.")
        gross = quantity * price // SATS_PER_BTC
        fee = (gross + 1999) // 2000
        if gross <= fee:
            raise OrderError("매도 금액이 너무 작아요.")
        cash += gross - fee
        sats -= quantity
    return cash, sats, quantity, gross, fee


def execute_order(path, account_id, order_id, side, order_amount, quote):
    executed_at = int(time() * 1000)
    price = order_price(quote, executed_at)

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            "SELECT account_id FROM paper_trades WHERE id = ?", (order_id,)
        ).fetchone()
        if previous is not None:
            if previous[0] != account_id:
                raise OrderError("주문 화면을 새로고침하고 다시 시도해 주세요.")
            return

        db.execute("INSERT OR IGNORE INTO paper_accounts (id) VALUES (?)", (account_id,))
        cash, sats = db.execute(
            "SELECT cash_krw, btc_sats FROM paper_accounts WHERE id = ?", (account_id,)
        ).fetchone()
        cash, sats, quantity, gross, fee = calculate_fill(cash, sats, side, order_amount, price)

        db.execute(
            "UPDATE paper_accounts SET cash_krw = ?, btc_sats = ? WHERE id = ?",
            (cash, sats, account_id),
        )
        db.execute(
            """INSERT INTO paper_trades
               (id, account_id, side, price_krw, quantity_sats, amount_krw, fee_krw, executed_at_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (order_id, account_id, side, price, quantity, gross, fee, executed_at),
        )

