from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from time import time

MARKETS = {"KRW-BTC": "비트코인", "KRW-ETH": "이더리움", "KRW-XRP": "엑스알피", "KRW-SOL":"솔라나", "KRW-DOGE":"도지코인", "KRW-ADA":"에이다"}
START_CASH = 1_000_000
COIN = 100_000_000
PRICE = 100
UNIT = COIN * PRICE
DB = Path(__file__).resolve().with_name("exchange_desk.sqlite")


class DeskError(ValueError):
    pass


@dataclass(frozen=True)
class Quote:
    market: str
    price: int
    stamp: int
    change: float = 0.0
    high: float = 0
    low: float = 0
    turnover: float = 0

    def current(self):
        return self.price > 0 and -10_000 <= now_ms() - self.stamp <= 90_000


@dataclass(frozen=True)
class Depth:
    stamp: int
    asks: tuple
    bids: tuple

    def execution(self, side, size, limit=None):
        if not -10_000 <= now_ms() - self.stamp <= 15_000 or size <= 0:
            return None
        unfilled = size
        weighted = 0
        for price, available in self.asks if side == "buy" else self.bids:
            if limit is not None and (price > limit if side == "buy" else price < limit):
                break
            portion = min(available, unfilled)
            unfilled -= portion
            weighted += portion * price
            if not unfilled:
                return (weighted + (size - 1 if side == "buy" else 0)) // size
        return None


def now_ms():
    return int(time() * 1000)


def parse_decimal(value, places, maximum):
    value = value.strip()
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:[.][0-9]+)?", value):
        value = value.replace(",", "")
    pattern = rf"[0-9]{{1,10}}(?:\.[0-9]{{1,{places}}})?" if places else r"[0-9]{1,10}"
    if not re.fullmatch(pattern, value):
        raise DeskError(f"소수점 {places}자리 이내의 양수를 입력해 주세요." if places else "원 단위의 양수를 입력해 주세요.")
    scaled = int(Decimal(value) * 10**places)
    if not 0 < scaled <= maximum:
        raise DeskError("입력값이 주문 범위를 벗어났어요.")
    return scaled


def initialize(path=DB):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS traders(root TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE,secret TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS login_sessions(hash TEXT PRIMARY KEY,root TEXT NOT NULL,expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS login_limits(ip TEXT,stamp INTEGER);
        CREATE TABLE IF NOT EXISTS trading_rounds(root TEXT PRIMARY KEY,current_id TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS round_history(root TEXT,owner TEXT UNIQUE,ended INTEGER,capital INTEGER,trades INTEGER);
        CREATE TABLE IF NOT EXISTS preferences(root TEXT,name TEXT,value TEXT, PRIMARY KEY(root,name));
        CREATE TABLE IF NOT EXISTS plans(
          owner TEXT, market TEXT, kind TEXT, config TEXT, peak INTEGER, started INTEGER,
          checked INTEGER, note TEXT, PRIMARY KEY(owner, market, kind));
        CREATE TABLE IF NOT EXISTS radar(market TEXT PRIMARY KEY, payload TEXT);
        CREATE TABLE IF NOT EXISTS pulses(market TEXT, stamp INTEGER, price REAL, signal TEXT, PRIMARY KEY(market,stamp));
        CREATE TABLE IF NOT EXISTS desk_wallet (
            owner TEXT NOT NULL, mode TEXT NOT NULL, cash INTEGER NOT NULL CHECK(cash >= 0),
            PRIMARY KEY(owner, mode)
        );
        CREATE TABLE IF NOT EXISTS desk_unified (
            owner TEXT PRIMARY KEY, carried_capital INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS desk_funding (
            id INTEGER PRIMARY KEY, owner TEXT NOT NULL, mode TEXT NOT NULL,
            action TEXT NOT NULL, amount INTEGER NOT NULL, delta INTEGER NOT NULL, created INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS desk_funding_owner ON desk_funding(owner, id DESC);
        CREATE TABLE IF NOT EXISTS desk_coin (
            owner TEXT NOT NULL, mode TEXT NOT NULL, market TEXT NOT NULL,
            size INTEGER NOT NULL CHECK(size >= 0), PRIMARY KEY(owner, mode, market)
        );
        CREATE TABLE IF NOT EXISTS desk_requests (
            owner TEXT NOT NULL, nonce INTEGER NOT NULL, PRIMARY KEY(owner, nonce)
        );
        CREATE TABLE IF NOT EXISTS desk_orders (
            id INTEGER PRIMARY KEY, owner TEXT NOT NULL, mode TEXT NOT NULL, market TEXT NOT NULL,
            side TEXT NOT NULL, size INTEGER NOT NULL, kind TEXT NOT NULL,
            limit_price INTEGER, reserved INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
            created INTEGER NOT NULL, done INTEGER, fill_price INTEGER, fee INTEGER, reason TEXT
        );
        CREATE INDEX IF NOT EXISTS desk_orders_owner ON desk_orders(owner, id DESC);
        CREATE INDEX IF NOT EXISTS desk_pending ON desk_orders(id) WHERE status='pending';
        CREATE TABLE IF NOT EXISTS entry_context(id INTEGER PRIMARY KEY,rsi REAL,ratio REAL,stamp INTEGER);
        CREATE TRIGGER IF NOT EXISTS capture_buy AFTER INSERT ON desk_orders
        WHEN NEW.status='filled' AND NEW.side='buy' BEGIN
          INSERT OR IGNORE INTO entry_context
          SELECT NEW.id,json_extract(payload,'$.rsi'),json_extract(payload,'$.volume_ratio'),json_extract(payload,'$.end')
          FROM radar WHERE market=NEW.market AND NEW.done-json_extract(payload,'$.end') BETWEEN 0 AND 120000;
        END;
        CREATE TRIGGER IF NOT EXISTS capture_limit AFTER UPDATE OF status ON desk_orders
        WHEN NEW.status='filled' AND NEW.side='buy' BEGIN
          INSERT OR IGNORE INTO entry_context
          SELECT NEW.id,json_extract(payload,'$.rsi'),json_extract(payload,'$.volume_ratio'),json_extract(payload,'$.end')
          FROM radar WHERE market=NEW.market AND NEW.done-json_extract(payload,'$.end') BETWEEN 0 AND 120000;
        END;
        CREATE TABLE IF NOT EXISTS equity_samples(owner TEXT, bucket INTEGER, value INTEGER, PRIMARY KEY(owner,bucket));
        CREATE TABLE IF NOT EXISTS desk_rules (
            owner TEXT NOT NULL, market TEXT NOT NULL, buy_at INTEGER NOT NULL, sell_at INTEGER NOT NULL,
            size INTEGER NOT NULL, enabled INTEGER NOT NULL, updated INTEGER NOT NULL,
            checked INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
            PRIMARY KEY(owner, market)
        );
        CREATE TABLE IF NOT EXISTS desk_positions (
            id INTEGER PRIMARY KEY, owner TEXT NOT NULL, market TEXT NOT NULL, direction TEXT NOT NULL,
            leverage INTEGER NOT NULL, margin INTEGER NOT NULL, size INTEGER NOT NULL,
            entry INTEGER NOT NULL, open_fee INTEGER NOT NULL, opened INTEGER NOT NULL,
            status TEXT NOT NULL, exit INTEGER, closed INTEGER, pnl INTEGER, exit_fee INTEGER
        );
        CREATE UNIQUE INDEX IF NOT EXISTS desk_open_position
        ON desk_positions(owner, market) WHERE status='open';
        """)


    with transaction(path) as db:
        old_accounts = db.execute("""
            SELECT owner FROM (
                SELECT owner FROM desk_wallet WHERE mode IN ('spot','auto','margin')
                UNION SELECT owner FROM desk_orders
                UNION SELECT owner FROM desk_rules
                UNION SELECT owner FROM desk_positions
                UNION SELECT owner FROM desk_funding WHERE mode IN ('spot','auto','margin')
            )
            WHERE owner NOT IN (SELECT owner FROM desk_unified)
              AND owner NOT IN (SELECT owner FROM desk_wallet WHERE mode='shared')
              AND owner NOT IN (SELECT owner FROM desk_funding WHERE mode='shared')
        """).fetchall()
        for owner, in old_accounts:
            balances = dict(db.execute(
                "SELECT mode,cash FROM desk_wallet WHERE owner=? AND mode IN ('spot','auto','margin')",
                (owner,),
            ).fetchall())
            balance = sum(balances.get(mode, START_CASH) for mode in ("spot","auto","margin"))
            delta = db.execute(
                "SELECT coalesce(sum(delta),0) FROM desk_funding WHERE owner=? AND mode!='shared'", (owner,)
            ).fetchone()[0]
            db.execute("INSERT INTO desk_unified VALUES (?,?)", (owner, 3 * START_CASH + delta))
            update_wallet(db, owner, balance)


@contextmanager
def transaction(path):
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        yield db


def request_once(db, owner, nonce):
    db.execute("INSERT OR IGNORE INTO desk_unified VALUES (?,?)", (owner, START_CASH))
    if db.execute("INSERT OR IGNORE INTO desk_requests VALUES (?, ?)", (owner, nonce)).rowcount != 1:
        raise DeskError("이미 처리한 요청이에요. 화면을 새로고침해 주세요.")


def wallet(db, owner):
    row = db.execute("SELECT cash FROM desk_wallet WHERE owner=? AND mode='shared'", (owner,)).fetchone()
    return row[0] if row else START_CASH


def can_set_start(db, owner):
    for table, condition in (
        ("desk_funding", " AND action='add'"),
        ("desk_positions", ""),
        ("desk_rules", ""), ("plans", ""),
        ("desk_orders", ""),
    ):
        if db.execute(f"SELECT 1 FROM {table} WHERE owner=?{condition} LIMIT 1", (owner,)).fetchone():
            return False
    return True


def fund_wallet(db, owner, action, amount):
    if action not in {"set", "add"}:
        raise DeskError("가상 자금 설정 방식을 선택해 주세요.")
    if not 1_000 <= amount <= 1_000_000_000:
        raise DeskError("가상 금액은 1,000원에서 10억 원 사이로 입력해 주세요.")
    previous = wallet(db, owner)
    if action == "set":
        if not can_set_start(db, owner):
            raise DeskError("시작 잔고는 첫 주문이나 자동매매 설정, 자금 추가 전에만 변경할 수 있어요.")
        cash = amount
    else:
        cash = previous + amount
        if cash > 1_000_000_000:
            raise DeskError("가상 원화 잔고가 10억 원을 넘을 수 없어요.")
    update_wallet(db, owner, cash)
    db.execute(
        "INSERT INTO desk_funding (owner,mode,action,amount,delta,created) VALUES (?,'shared',?,?,?,?)",
        (owner, action, amount, cash - previous, now_ms()),
    )


def coin(db, owner, mode, market):
    row = db.execute("SELECT size FROM desk_coin WHERE owner=? AND mode=? AND market=?",
                     (owner, mode, market)).fetchone()
    return row[0] if row else 0


def update_wallet(db, owner, cash):
    db.execute("INSERT INTO desk_wallet VALUES (?,'shared',?) ON CONFLICT(owner,mode) DO UPDATE SET cash=excluded.cash",
               (owner, cash))


def update_coin(db, owner, mode, market, size):
    db.execute(
        "INSERT INTO desk_coin VALUES (?, ?, ?, ?) ON CONFLICT(owner,mode,market) DO UPDATE SET size=excluded.size",
        (owner, mode, market, size),
    )


def remaining(db, owner, market):
    reserved_cash = db.execute(
        "SELECT coalesce(sum(reserved),0) FROM desk_orders WHERE owner=? AND side='buy' AND status='pending'",
        (owner,),
    ).fetchone()[0]
    reserved_size = db.execute(
        "SELECT coalesce(sum(size),0) FROM desk_orders WHERE owner=? AND market=? AND side='sell' AND status='pending'",
        (owner, market),
    ).fetchone()[0]
    return wallet(db, owner) - reserved_cash, holding(db, owner, market) - reserved_size


def holding(db, owner, market):
    return coin(db, owner, "spot", market) + coin(db, owner, "auto", market)


def money(size, price, buy=False):
    return (size * price + (UNIT - 1 if buy else 0)) // UNIT


def fee(gross):
    return (gross + 1999) // 2000


def fill(db, owner, mode, market, side, size, price):
    gross = money(size, price, side == "buy")
    charge = fee(gross)
    cash = wallet(db, owner)
    direct = coin(db, owner, "spot", market)
    automated = coin(db, owner, "auto", market)
    if gross < 10 or not size:
        raise DeskError("거래 금액이 10원 미만이에요.")
    if side == "buy":
        available = remaining(db, owner, market)[0] if mode == "auto" else cash
        if available < gross + charge:
            raise DeskError("수수료를 포함한 주문 가능 원화가 부족해요.")
        cash -= gross + charge
        if mode == "auto":
            automated += size
        else:
            direct += size
    else:
        available = min(automated, remaining(db, owner, market)[1]) if mode == "auto" else direct + automated
        if available < size:
            raise DeskError("미체결 주문에 잡힌 수량을 제외한 매도 가능 수량이 부족해요.")
        cash += gross - charge
        if mode == "auto":
            automated -= size
        else:
            automated -= max(0, size - direct)
            direct = max(0, direct - size)
    if not direct and not automated:
        db.execute("DELETE FROM plans WHERE owner=? AND market=? AND kind='guard'",(owner,market))
    update_wallet(db, owner, cash)
    update_coin(db, owner, "spot", market, direct)
    update_coin(db, owner, "auto", market, automated)
    return charge


def book_capacity(book):
    size = sum(n for _, n in book.asks)
    price = book.execution("buy", size)
    gross = money(size, price, True) if price else 0
    return gross + fee(gross), sum(n for _, n in book.bids)


def buy_size_for_budget(budget, limit, book):
    spend = budget * 2000 // 2001
    if limit is not None:
        return spend * UNIT // limit
    if book is None:
        raise DeskError("현재 매도 호가를 불러올 수 없어요.")
    low, high = 0, sum(size for _, size in book.asks)
    while low < high:
        size = (low + high + 1) // 2
        price = book.execution("buy", size)
        if price is not None and money(size, price, True) <= spend:
            low = size
        else:
            high = size - 1
    return low


def place_buy_budget(db, owner, market, budget, kind, limit, book):
    available, _ = remaining(db, owner, market)
    if budget > available:
        raise DeskError("입력한 금액이 주문 가능 원화보다 많아요.")
    if kind == "market" and book:
        capacity, _ = book_capacity(book)
        if capacity and budget > capacity:
            raise DeskError(f"현재 호가에서 매수 가능한 금액은 수수료 포함 약 {capacity:,}원이에요. 금액을 줄이거나 지정가를 선택하세요.")
    size = buy_size_for_budget(budget, limit, book)
    if not size:
        raise DeskError("현재 호가 또는 지정가에서 이 금액으로 살 수 있는 수량이 없어요.")
    if size > 9_000_000_000_000_000_000:
        raise DeskError("지정가가 너무 낮아 수량을 계산할 수 없어요. 가격을 확인해 주세요.")
    place(db, owner, market, "buy", size, kind, limit, book)


def record_order(db, owner, mode, market, side, size, kind, *, limit=None, reserve=0, price=None, charge=None, reason=None):
    stamp = now_ms()
    db.execute("""INSERT INTO desk_orders
        (owner,mode,market,side,size,kind,limit_price,reserved,status,created,done,fill_price,fee,reason)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
        owner, mode, market, side, size, kind, limit, reserve, "filled" if price else "pending",
        stamp, stamp if price else None, price, charge, reason,
    ))


def place(db, owner, market, side, size, kind, limit, book):
    cash, quantity = remaining(db, owner, market)
    price = limit if kind == "limit" else book.execution(side, size) if book else None
    if price is None:
        raise DeskError("현재 호가에서 주문 전량을 체결할 수 없어요. 수량을 확인해 주세요.")
    gross = money(size, price, side == "buy")
    if gross < 10:
        raise DeskError("거래 금액이 10원 미만이에요.")
    reserve = gross + fee(gross) if side == "buy" else 0
    if side == "buy" and reserve > cash:
        raise DeskError("주문 가능 원화가 부족해요. 미체결 주문에 잡힌 원화도 확인해 주세요.")
    if side == "sell" and size > quantity:
        raise DeskError("주문 가능 수량이 부족해요. 미체결 매도 수량도 확인해 주세요.")
    if kind == "limit":
        record_order(db, owner, "spot", market, side, size, kind, limit=limit, reserve=reserve)
    else:
        charge = fill(db, owner, "spot", market, side, size, price)
        record_order(db, owner, "spot", market, side, size, kind, price=price, charge=charge,
                     reason="시장가 · 상대 호가 잔량을 반영한 평균 체결가")


def cancel(db, owner, order_id):
    if not db.execute(
        "UPDATE desk_orders SET status='cancelled',done=? WHERE owner=? AND id=? AND status='pending'",
        (now_ms(), owner, order_id),
    ).rowcount:
        raise DeskError("이미 처리됐거나 취소할 수 없는 주문이에요.")


def save_rule(db, owner, market, buy_at, sell_at, size):
    if buy_at >= sell_at or money(size, buy_at) < 10:
        raise DeskError("매도 기준가는 매수 기준가보다 높아야 하고, 주문 금액은 10원 이상이어야 해요.")
    db.execute("""INSERT INTO desk_rules VALUES (?,?,?,?,?,1,?,0,'조건 확인 대기')
        ON CONFLICT(owner,market) DO UPDATE SET buy_at=excluded.buy_at,sell_at=excluded.sell_at,
        size=excluded.size,enabled=1,updated=excluded.updated,checked=0,status=excluded.status""",
        (owner, market, buy_at, sell_at, size, now_ms()),
    )


def stop_rule(db, owner, market):
    db.execute("UPDATE desk_rules SET enabled=0,status='중지됨' WHERE owner=? AND market=?", (owner, market))


def position_entry(margin, leverage, price):
    size = margin * leverage * UNIT // price
    return size, fee(money(size, price))


def margin_choices(available, quote):
    if not quote or not quote.current() or quote.price <= 0:
        return {}
    choices = {}
    for leverage in (1, 2, 3):
        choices[leverage] = {}
        for percent in (25, 50, 75, 100):
            budget = available * percent // 100
            low, high = 0, min(budget, 1_000_000_000)
            while low < high:
                mid = (low + high + 1) // 2
                _, charge = position_entry(mid, leverage, quote.price)
                if mid + charge <= budget:
                    low = mid
                else:
                    high = mid - 1
            size, charge = position_entry(low, leverage, quote.price)
            if low >= 1000 and size:
                choices[leverage][percent] = (low, charge)
    return choices


def start_position(db, owner, market, direction, leverage, margin, quote):
    if not quote or not quote.current():
        raise DeskError("최신 시세를 확인한 뒤 다시 주문해 주세요.")
    if db.execute("SELECT 1 FROM desk_positions WHERE owner=? AND market=? AND status='open'", (owner, market)).fetchone():
        raise DeskError("이 종목의 열린 포지션을 먼저 닫아 주세요.")
    size, charge = position_entry(margin, leverage, quote.price)
    cash = wallet(db, owner)
    available = remaining(db, owner, market)[0]
    if size <= 0:
        raise DeskError("증거금으로 주문 가능한 수량이 없어요.")
    required = margin + charge
    if required > available:
        raise DeskError(
            f"잔고가 {required - available:,}원 부족해요. 주문 가능 금액은 {available:,}원이고, "
            f"증거금 {margin:,}원과 진입 수수료 {charge:,}원을 합쳐 {required:,}원이 필요해요."
        )
    update_wallet(db, owner, cash - margin - charge)
    db.execute("""INSERT INTO desk_positions
        (owner,market,direction,leverage,margin,size,entry,open_fee,opened,status)
        VALUES (?,?,?,?,?,?,?,?,?,'open')""",
        (owner, market, direction, leverage, margin, size, quote.price, charge, now_ms()),
    )


def position_value(row, price):
    direction = 1 if row["direction"] == "long" else -1
    pnl = direction * (price - row["entry"]) * row["size"] // UNIT
    charge = fee(money(row["size"], price))
    return pnl, charge, max(0, row["margin"] + pnl - charge)


def finish_position(db, row, price, liquidated=False):
    pnl, charge, release = position_value(row, price)
    update_wallet(db, row["owner"], wallet(db, row["owner"]) + release)
    db.execute(
        "UPDATE desk_positions SET status=?,exit=?,closed=?,pnl=?,exit_fee=? WHERE id=?",
        ("liquidated" if liquidated else "closed", price, now_ms(), release - row["margin"], charge, row["id"]),
    )


def close_position(db, owner, position_id, quote):
    row = db.execute("SELECT * FROM desk_positions WHERE id=? AND owner=? AND status='open'",
                     (position_id, owner)).fetchone()
    if not row:
        raise DeskError("이 포지션은 이미 정리됐어요.")
    if not quote or quote.market != row["market"] or not quote.current():
        raise DeskError("최신 시세를 확인한 뒤 다시 시도해 주세요.")
    finish_position(db, row, quote.price, position_value(row, quote.price)[2] == 0)


def ready_markets(path=DB):
    with closing(sqlite3.connect(path)) as db:
        return {row[0] for row in db.execute("""
            SELECT market FROM plans UNION SELECT market FROM desk_orders WHERE status='pending'
            UNION SELECT market FROM desk_rules WHERE enabled=1
            UNION SELECT market FROM desk_positions WHERE status='open'
        """)}


def process(path, quotes, books):
    fresh = {market: quote for market, quote in quotes.items() if quote.current()}
    if not fresh and not books:
        return
    with transaction(path) as db:
        for row in db.execute("SELECT * FROM desk_orders WHERE status='pending' ORDER BY id").fetchall():
            book = books.get(row["market"])
            if not book or book.stamp < row["created"]:
                continue
            price = book.execution(row["side"], row["size"], row["limit_price"])
            if price is None:
                continue
            try:
                charge = fill(db, row["owner"], "spot", row["market"], row["side"], row["size"], price)
            except DeskError as error:
                db.execute("UPDATE desk_orders SET status='rejected',done=?,reason=? WHERE id=?",
                           (now_ms(), str(error), row["id"]))
                continue
            db.execute("""UPDATE desk_orders SET status='filled',done=?,fill_price=?,fee=?,reason=?
                WHERE id=?""", (now_ms(), price, charge, "지정가 범위 안의 상대 호가에서 전량 체결", row["id"]))

        from studio import execute_plans
        execute_plans(db, fresh, books)
        for rule in db.execute("SELECT * FROM desk_rules WHERE enabled=1").fetchall():
            quote = fresh.get(rule["market"])
            if not quote or quote.stamp <= max(rule["updated"], rule["checked"]):
                continue
            owner, market = rule["owner"], rule["market"]
            held = coin(db, owner, "auto", market)
            status = "매도 기준가 대기 중" if held else "매수 기준가 대기 중"
            side = "sell" if held and quote.price >= rule["sell_at"] else (
                "buy" if not held and quote.price <= rule["buy_at"] else None
            )
            if side:
                size = held if side == "sell" else rule["size"]
                threshold = rule["sell_at"] if side == "sell" else rule["buy_at"]
                direction = "이상으로 상승" if side == "sell" else "이하로 하락"
                label = "매도" if side == "sell" else "매수"
                reason = f"{label} 기준가 {threshold / PRICE:,.2f}원 {direction} · 신호 시세 {quote.price / PRICE:,.2f}원"
                book = books.get(market)
                price = book.execution(side, size) if book else None
                try:
                    if price is None:
                        raise DeskError("가격 조건 도달 · 상대 호가 잔량 대기 중")
                    charge = fill(db, owner, "auto", market, side, size, price)
                except DeskError as error:
                    status = str(error)
                else:
                    record_order(db, owner, "auto", market, side, size, "trigger", price=price,
                                 charge=charge, reason=reason + " · 상대 호가로 체결")
                    status = reason + " · 체결"
            db.execute("UPDATE desk_rules SET checked=?,status=? WHERE owner=? AND market=?",
                       (quote.stamp, status, owner, market))

        for row in db.execute("SELECT * FROM desk_positions WHERE status='open'").fetchall():
            quote = fresh.get(row["market"])
            if quote and quote.stamp > row["opened"] and position_value(row, quote.price)[2] == 0:
                finish_position(db, row, quote.price, liquidated=True)


def snapshot(path, owner, market):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        available_cash, available_size = remaining(db, owner, market)
        carried = db.execute("SELECT carried_capital FROM desk_unified WHERE owner=?", (owner,)).fetchone()
        delta = db.execute(
            "SELECT coalesce(sum(delta),0) FROM desk_funding WHERE owner=? AND mode='shared'", (owner,)
        ).fetchone()[0]
        return {
            "cash": wallet(db, owner),
            **__import__("studio").report(db,owner,market),
            "capital": (carried[0] if carried else START_CASH) + delta,
            "can_set_start": can_set_start(db, owner),
            "funding": [dict(row) for row in db.execute(
                "SELECT mode,action,amount,created FROM desk_funding WHERE owner=? ORDER BY id DESC LIMIT 8",
                (owner,),
            )],
            "holdings": {name: holding(db, owner, name) for name in MARKETS},
            "auto_holdings": {name: coin(db, owner, "auto", name) for name in MARKETS},
            "cash_available": available_cash,
            "size_available": available_size,
            "orders": [dict(row) for row in db.execute("""SELECT * FROM desk_orders
                       WHERE owner=? ORDER BY (status='pending') DESC,id DESC LIMIT 100""", (owner,))],
            "rules": {row["market"]: dict(row) for row in db.execute("SELECT * FROM desk_rules WHERE owner=?", (owner,))},
            "positions": [dict(row) for row in db.execute("""SELECT * FROM desk_positions
                          WHERE owner=? ORDER BY (status='open') DESC,id DESC LIMIT 30""", (owner,))],
        }

