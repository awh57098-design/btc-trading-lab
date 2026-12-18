import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

from flask import Flask, abort, g, make_response, redirect, render_template, request, url_for

import auto_trade
import paper_trade
from market_data import chart_data, order_book

ROOT = Path(__file__).resolve().parent
PAPER_DATABASE = ROOT / "paper_trade.sqlite"
auto_trade.initialize(PAPER_DATABASE)
from candle_cache import get_candles

DATABASE = Path(os.environ.get("BTC_LAB_DB", ROOT / "runs.sqlite")).resolve()
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096


@app.before_request
def prepare_candles():
    if request.path == "/desk/preferences":
        request.max_content_length = 65536
    if request.endpoint not in {"home", "create_run", "get_run"}:
        return

    g.candles = get_candles()
    g.first_day = g.candles[60]["day"]
    g.last_day = g.candles[-1]["day"]
    g.defaults = {
        "start": g.candles[max(60, len(g.candles) - 180)]["day"],
        "end": g.last_day,
        "cash": 1_000_000,
        "short": 5,
        "long": 20,
        "fee": 0.05,
        "slip": 0.10,
        "delay": 1,
    }


def read_settings(form):
    def number(key, cast, low, high):
        value = cast(form.get(key, ""))
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError
        return value

    start = date.fromisoformat(form.get("start", "")).isoformat()
    end = date.fromisoformat(form.get("end", "")).isoformat()
    settings = dict(
        start=start, end=end, cash=number("cash", int, 10000, 1000000000),
        short=number("short", int, 2, 30), long=number("long", int, 3, 60),
        fee=number("fee", float, 0, 5), slip=number("slip", float, 0, 5),
        delay=number("delay", int, 0, 5),
    )
    if not g.first_day <= start < end <= g.last_day or settings["short"] >= settings["long"]:
        raise ValueError
    return settings


def build_signals(settings, first, last):
    prices = [row["close"] for row in g.candles]
    short = settings["short"]
    long = settings["long"]
    signals = {}
    previous = None
    for index in range(first - 1, last + 1):
        values = prices[:index + 1]
        spread = sum(values[-short:]) / short - sum(values[-long:]) / long
        if previous is not None:
            if previous <= 0 < spread:
                signals[index] = "매수"
            elif previous >= 0 > spread:
                signals[index] = "매도"
        previous = spread
    return signals


def simulate(first, last, signals, cash, fee, slip, delay):
    initial = peak = cash
    units = drawdown = 0
    curve, orders = [], {}
    for index in range(first, last + 1):
        row = g.candles[index]
        signal_index = index - 1 - delay
        side = signals.get(signal_index)
        if side == "매수" and cash:
            price = row["open"] * (1 + slip)
            charge = cash * fee / (1 + fee)
            units = (cash - charge) / price
            cash = 0
            orders[signal_index] = dict(day=row["day"], price=price, fee=charge)
        elif side == "매도" and units:
            price = row["open"] * (1 - slip)
            charge = units * price * fee
            cash = units * price - charge
            units = 0
            orders[signal_index] = dict(day=row["day"], price=price, fee=charge)
        value = cash + units * row["close"]
        curve.append(round(value, 2))
        peak = max(peak, value)
        drawdown = max(drawdown, 1 - value / peak)
    return dict(curve=curve, roi=(value / initial - 1) * 100,
                drawdown=drawdown * 100, count=len(orders)), orders


def run(settings):
    first = next(i for i, row in enumerate(g.candles) if row["day"] >= settings["start"])
    last = max(i for i, row in enumerate(g.candles) if row["day"] <= settings["end"])
    signals = build_signals(settings, first, last)
    cash = settings["cash"]
    base, base_orders = simulate(first, last, signals, cash, 0, 0, 0)
    real, real_orders = simulate(first, last, signals, cash, settings["fee"] / 100,
                                 settings["slip"] / 100, settings["delay"])
    isolated = []
    for label, fee, slip, delay in (
        ("수수료만", settings["fee"] / 100, 0, 0),
        ("슬리피지만", 0, settings["slip"] / 100, 0),
        ("지연만", 0, 0, settings["delay"]),
    ):
        scenario, _ = simulate(first, last, signals, cash, fee, slip, delay)
        isolated.append(dict(label=label, gap=scenario["roi"] - base["roi"]))
    trades = []
    for index, side in signals.items():
        left, right = base_orders.get(index), real_orders.get(index)
        price_gap = None
        if left and right:
            price_gap = 100 * (right["price"] / left["price"] - 1)
        trades.append(dict(signal=g.candles[index]["day"], side=side, base=left,
                           real=right, price_gap=price_gap))
    comparable = [trade for trade in trades if trade["price_gap"] is not None]
    largest = max(comparable, key=lambda trade: abs(trade["price_gap"]), default=None)
    return dict(base=base, real=real, trades=trades, largest=largest,
                gap=real["roi"] - base["roi"], isolated=isolated,
                days=[row["day"] for row in g.candles[first:last + 1]])


with closing(sqlite3.connect(DATABASE)) as database, database:
    database.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")


@app.after_request
def add_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def display(settings, result=None, error=None):
    return render_template("index.html", settings=settings, result=result, error=error,
                           first=g.first_day, last=g.last_day)


@app.get("/")
def live_home():
    return redirect(url_for("desk.board"), code=302)


@app.get("/btc-legacy")
def legacy_home():
    return render_paper_home()


def render_paper_home(error=None):
    account_id = request.cookies.get(paper_trade.COOKIE, "")
    new_account = not paper_trade.valid_account(account_id)
    if new_account:
        account_id = token_hex(32)

    cash_krw, btc_sats, trades = paper_trade.account_snapshot(PAPER_DATABASE, account_id)
    auto_cash, auto_sats, auto_trades, auto_status = auto_trade.snapshot(PAPER_DATABASE, account_id)
    auto_trade_time = None
    if auto_status[2]:
        auto_trade_time = datetime.fromtimestamp(
            auto_status[2] / 1000, tz=paper_trade.KST
        ).strftime("%m/%d %H:%M")
    response = make_response(render_template(
        "live.html",
        auto_cash=f"{auto_cash:,}",
        auto_btc=paper_trade.btc_display(auto_sats),
        auto_enabled=auto_status[0],
        auto_status=auto_status[1],
        auto_checked=auto_trade_time,
        auto_trades=auto_trades,
        cash_display=f"{cash_krw:,}",
        btc_display=paper_trade.btc_display(btc_sats),
        order_token=paper_trade.make_order_token(account_id),
        last_side="sell" if request.form.get("side") == "sell" else "buy",
        trades=trades,
        error=error,
        trade_done=request.args.get("trade") == "done",
    ))
    if new_account:
        response.set_cookie(
            paper_trade.COOKIE, account_id, max_age=30 * 24 * 60 * 60,
            httponly=True, samesite="Lax", secure=request.is_secure,
        )
    return response


@app.post("/paper/orders")
def place_paper_order():
    account_id = request.cookies.get(paper_trade.COOKIE, "")
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or not paper_trade.valid_account(account_id):
        abort(403)
    order_id = paper_trade.read_order_token(account_id, request.form.get("order_token", ""))
    if order_id is None:
        abort(403)

    try:
        side = request.form.get("side", "")
        amount = paper_trade.parse_order(side, request.form.get("amount", "").strip())
        quote = btc_quote()
        if not isinstance(quote, dict):
            return render_paper_home("현재가를 불러올 수 없어요. 잠시 후 다시 주문해 주세요."), 503
        paper_trade.execute_order(PAPER_DATABASE, account_id, order_id, side, amount, quote)
    except paper_trade.OrderError as error:
        return render_paper_home(str(error)), 400

    return redirect(url_for("legacy_home", trade="done"), code=303)


@app.get("/strategy")
def home():
    return display(g.defaults, run(g.defaults))


@app.post("/runs")
def create_run():
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        abort(403)
    try:
        settings = read_settings(request.form)
    except (ValueError, OverflowError):
        return display(g.defaults, error="기간, 이동평균 일수, 자금과 체결 조건의 범위를 확인해 주세요."), 400
    run_id = uuid4().hex
    payload = json.dumps({"settings": settings, "result": run(settings)}, ensure_ascii=False)
    with closing(sqlite3.connect(DATABASE)) as database, database:
        database.execute("INSERT INTO runs VALUES (?, ?)", (run_id, payload))
        database.execute("DELETE FROM runs WHERE rowid IN "
                         "(SELECT rowid FROM runs ORDER BY rowid DESC LIMIT -1 OFFSET 200)")
    return redirect(url_for("get_run", run_id=run_id), code=303)



@app.get("/r/<run_id>")
def get_run(run_id):
    if len(run_id) != 32 or any(char not in "0123456789abcdef" for char in run_id):
        abort(404)
    with closing(sqlite3.connect(DATABASE)) as database:
        row = database.execute("SELECT payload FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        abort(404)
    return display(**json.loads(row[0]))


@app.get("/health")
def health():
    return {"status": "ok"}





from threading import Lock
from time import monotonic, time

from live_quote import fetch_btc_quote

_quote_lock = Lock()
_quote = None
_quote_refresh_at = 0.0


@app.get("/api/quote")
def btc_quote():
    global _quote, _quote_refresh_at

    with _quote_lock:
        if monotonic() >= _quote_refresh_at:
            try:
                _quote = fetch_btc_quote()
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                app.logger.warning("BTC 현재가 조회 실패", exc_info=True)
                _quote = None
            _quote_refresh_at = monotonic() + 15

        if _quote is None:
            return {"error": "현재가를 잠시 불러올 수 없어요."}, 503

        return _quote


@app.post("/paper/automatic")
def toggle_automatic():
    account_id = request.cookies.get(paper_trade.COOKIE, "")
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or not paper_trade.valid_account(account_id):
        abort(403)
    if paper_trade.read_order_token(account_id, request.form.get("order_token", "")) is None:
        abort(403)
    action = request.form.get("action")
    if action not in {"start", "stop"}:
        abort(400)
    auto_trade.set_enabled(PAPER_DATABASE, account_id, action == "start")
    return redirect(url_for("legacy_home", _anchor="auto-account"), code=303)


@app.get("/api/market-chart")
def market_chart():
    try:
        data = chart_data()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        app.logger.warning("BTC 차트 데이터 조회 실패", exc_info=True)
        data = None
    if data is None:
        return {"error": "차트 데이터를 잠시 불러올 수 없어요."}, 503
    return data


@app.get("/api/trade-markers")
def trade_markers():
    browser_id = request.cookies.get(paper_trade.COOKIE, "")
    if not paper_trade.valid_account(browser_id):
        return {"markers": []}

    auto_id = auto_trade.account_key(browser_id)
    after_ms = int(time() * 1000) - 3 * 60 * 60 * 1000
    with closing(sqlite3.connect(PAPER_DATABASE)) as db:
        rows = db.execute(
            """SELECT t.id, t.account_id, t.side, t.price_krw, t.quantity_sats,
                      t.fee_krw, t.executed_at_ms, r.reason, r.candle_end
               FROM paper_trades AS t
               LEFT JOIN auto_reasons AS r ON r.trade_id = t.id
               WHERE t.account_id IN (?, ?) AND t.executed_at_ms >= ?
               ORDER BY t.executed_at_ms DESC, t.id DESC LIMIT 200""",
            (browser_id, auto_id, after_ms),
        ).fetchall()

    return {"markers": [
        {
            "id": str(order_id), "mode": "auto" if account == auto_id else "manual",
            "side": side, "price": price, "quantity": paper_trade.btc_display(sats),
            "fee": fee, "time": executed, "signal_time": signal_time,
            "reason": reason or "직접 입력한 가상 주문",
        }
        for order_id, account, side, price, sats, fee, executed, reason, signal_time in rows
    ]}


@app.get("/api/order-book")
def market_order_book():
    try:
        book = order_book()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        app.logger.warning("업비트 호가 조회 실패", exc_info=True)
        book = None
    if book is None:
        return {"error": "호가를 잠시 불러올 수 없어요."}, 503
    return book


from desk import register as register_desk

register_desk(app)
