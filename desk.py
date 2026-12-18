import sqlite3
from contextlib import closing
from datetime import datetime
from secrets import token_hex

from flask import Blueprint, abort, make_response, redirect, render_template, request, url_for

import desk_engine as engine
import desk_market
import studio
from paper_trade import KST, btc_display, valid_account

import accounts
bp = Blueprint("desk", __name__, url_prefix="/desk")
statuses = {
    "pending": "대기", "filled": "체결", "cancelled": "취소", "rejected": "미체결 종료",
    "open": "보유 중", "closed": "종료", "liquidated": "모의 청산",
}
bp.add_url_rule("/account","account",accounts.authentication,methods=["GET","POST"])
bp.add_url_rule("/preferences","preferences",accounts.preference,methods=["POST"])
messages = {
    "restart":"새 시작 자금으로 모의투자를 시작했어요.",
    "plan": "자동매매를 시작했어요. 계좌의 매도 가능 수량 전체에 매도 조건이 적용돼요.",
    "guard": "보유 수량의 매도 조건을 저장했어요.",
    "disarm": "예약 매도를 해제했어요.",
    "spot": "주문을 접수했어요. 체결 또는 대기 상태는 주문 목록에서 확인할 수 있어요.",
    "cancel": "주문을 취소했어요. 대기 주문에 잡혀 있던 잔고가 풀렸어요.",
    "auto": "자동매매 기준을 저장하고 시작했어요.",
    "stop": "이 종목의 자동매매를 멈췄어요.",
    "open": "가상 포지션을 열었어요.",
    "close": "가상 포지션을 닫았어요.",
    "auto_sell": "자동매매로 산 수량을 정리했어요.",
    "fund": "가상 계좌에 입력한 금액을 반영했어요.",
}


def market_code(raw):
    if raw not in engine.MARKETS:
        raise engine.DeskError("지원하는 종목을 선택해 주세요.")
    return raw


def get_quotes():
    try:
        return desk_market.quotes()
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def format_price(value):
    if value is None:
        return "—"
    return f"{value // engine.PRICE:,}" + (f".{value % engine.PRICE:02d}".rstrip("0") if value % engine.PRICE else "")


def format_time(value):
    return datetime.fromtimestamp(value / 1000, tz=KST).strftime("%m/%d %H:%M:%S") if value else "—"


def render(owner, market, new=False, error=None):
    live = get_quotes()
    data = engine.snapshot(engine.DB, owner, market)
    for order in data["orders"]:
        if order["status"] == "filled":
            buying = order["side"] == "buy"
            gross = engine.money(order["size"], order["fill_price"], buying)
            order["gross"] = gross
            order["settled"] = gross + order["fee"] if buying else gross - order["fee"]
    spot_values = {}
    for symbol, amount in data["holdings"].items():
        quote = live.get(symbol)
        if not amount:
            spot_values[symbol] = 0
        elif quote and quote.current():
            spot_values[symbol] = engine.money(amount, quote.price)
        else:
            spot_values[symbol] = None
    spot_total = None if None in spot_values.values() else sum(spot_values.values())
    positions = {}
    margin_total = 0
    for row in data["positions"]:
        if row["status"] != "open":
            continue
        quote = live.get(row["market"])
        if not quote or not quote.current():
            margin_total = None
            continue
        _, _, position_equity = engine.position_value(row, quote.price)
        positions[row["id"]] = position_equity - row["margin"]
        if margin_total is not None:
            margin_total += position_equity
    complete = spot_total is not None and margin_total is not None
    equity = data["cash"] + spot_total + margin_total if complete else None
    # Reconcile original capital with the basis of remaining inventory.
    open_positions = [r for r in data["positions"] if r["status"] == "open"]
    data["basis"] = {m:data["lots"].get(m,(0,0))[1] for m,n in data["holdings"].items() if n}
    data["invested"] = sum(data["basis"].values()) + sum(r["margin"] for r in open_positions)
    data["entry_fees"] = sum(r["open_fee"] for r in open_positions)
    data["realized"] = data["curve"][-1] + data["margin_pnl"]
    data["difference"] = (data["cash"] + data["invested"] - data["capital"]
                          - data["realized"] + data["entry_fees"])
    # Keep one observation per five minutes for active portfolios only.
    bucket=engine.now_ms()//300000
    with closing(sqlite3.connect(engine.DB)) as db, db:
        samples=db.execute("SELECT bucket,value FROM equity_samples WHERE owner=? ORDER BY bucket DESC LIMIT 288",(owner,)).fetchall()
        if complete and (data["fills"] or data["positions"] or data["funding"]) and (not samples or samples[0][0]<bucket):
            db.execute("INSERT OR IGNORE INTO equity_samples VALUES (?,?,?)",(owner,bucket,equity))
            db.execute("DELETE FROM equity_samples WHERE owner=? AND bucket<?",(owner,bucket-8640))
            samples.insert(0,(bucket,equity))
        data["samples"]=[v for _,v in reversed(samples)]
        if complete:
            data["samples"].append(equity)
    response = make_response(render_template(
        "desk.html", data=data, markets=engine.MARKETS, market=market, quotes=live,
        margin_choices=engine.margin_choices(data["cash_available"], live.get(market)),
        price=format_price, qty=btc_display, stamp=format_time, status=statuses,
        **accounts.context(owner), error=error, info=messages.get(request.args.get("ok")),
        valuation=equity, position_pnl=positions, spot_values=spot_values,
        spot_total=spot_total, margin_total=margin_total,
    ))
    if new:
        response.set_cookie(accounts.COOKIE, owner, max_age=30 * 24 * 60 * 60,
                            httponly=True, samesite="Lax", secure=request.is_secure)
    return response


@bp.get("")
def board():
    market = request.args.get("market", "KRW-BTC")
    if market not in engine.MARKETS:
        abort(404)
    owner = accounts.current()[2]
    new = not valid_account(owner)
    return render(token_hex(32) if new else owner, market, new)


@bp.get("/chart")
def chart():
    market = request.args.get("market", "")
    if market not in engine.MARKETS:
        abort(404)
    try:
        data = desk_market.chart(market, int(request.args.get("unit","1")))
        return data if data is not None else ({"error": "차트 조회 지연"}, 503)
    except (OSError, ValueError, KeyError, TypeError):
        return {"error": "차트 조회 지연"}, 503


@bp.post("/action")
def action():
    owner = accounts.current()[2]
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or not valid_account(owner):
        abort(403)
    action_name = request.form.get("action", "")
    market = request.form.get("market", "")
    if action_name not in messages or market not in engine.MARKETS:
        abort(400)
    try:
        order_type = request.form.get("kind")
        live = get_quotes() if action_name in {"open", "close"} else {}
        quote = live.get(market)
        depth = get_book(market) if action_name == "auto_sell" or (
            action_name == "spot" and order_type == "market"
        ) else None
        with engine.transaction(engine.DB) as db:
            root, _, owner, nonce = accounts.verify(db)
            engine.request_once(db, owner, nonce)
            if action_name == "restart":
                accounts.restart(db,root,owner)
            elif action_name in ("plan","guard","disarm"):
                studio.configure(db,owner,market,action_name,request.form)
            elif action_name == "fund":
                amount = engine.parse_decimal(request.form.get("amount", ""), 0, 1_000_000_000)
                engine.fund_wallet(db, owner, request.form.get("fund_action"), amount)
            elif action_name == "spot":
                side = request.form.get("side")
                if side not in {"buy", "sell"} or order_type not in {"market", "limit"}:
                    raise engine.DeskError("매수·매도와 주문 방식을 확인해 주세요.")
                limit = engine.parse_decimal(request.form.get("limit", ""), 2, 100_000_000_000) if order_type == "limit" else None
                if side == "buy":
                    budget = engine.parse_decimal(request.form.get("amount_krw", ""), 0, 9_999_999_999)
                    engine.place_buy_budget(db, owner, market, budget, order_type, limit, depth)
                else:
                    if request.form.get("sell_all") == "1":
                        size = engine.remaining(db, owner, market)[1]
                    else:
                        size = engine.parse_decimal(request.form.get("size", ""), 8, 100_000_000_000_000)
                    if size <= 0:
                        raise engine.DeskError("매도할 수 있는 수량이 없어요.")
                    engine.place(db, owner, market, side, size, order_type, limit, depth)
            elif action_name == "cancel":
                engine.cancel(db, owner, engine.parse_decimal(request.form.get("id", ""), 0, 1_000_000_000))
            elif action_name == "auto":
                buy, sell = [engine.parse_decimal(request.form.get(key, ""), 2, 100_000_000_000) for key in ("buy", "sell")]
                size = engine.parse_decimal(request.form.get("size", ""), 8, 100_000_000_000_000)
                studio.remove(db, owner, market, "plan")
                studio.remove(db, owner, market, "guard")
                engine.save_rule(db, owner, market, buy, sell, size)
            elif action_name == "stop":
                studio.remove(db, owner, market, "plan")
                engine.stop_rule(db, owner, market)
            elif action_name == "auto_sell":
                size = engine.coin(db, owner, "auto", market)
                price = depth.execution("sell", size) if depth else None
                if price is None:
                    raise engine.DeskError("현재 매수 호가에서 보유 수량 전량을 정리할 수 없어요.")
                charge = engine.fill(db, owner, "auto", market, "sell", size, price)
                studio.remove(db, owner, market, "plan")
                engine.stop_rule(db, owner, market)
                engine.record_order(db, owner, "auto", market, "sell", size, "market", price=price,
                                    charge=charge, reason="사용자가 자동 계좌를 중지하고 정리")
            elif action_name == "open":
                direction = request.form.get("direction")
                multiplier = request.form.get("multiplier")
                if direction not in {"long", "short"} or multiplier not in {"1", "2", "3"}:
                    raise engine.DeskError("포지션 방향과 배율을 선택해 주세요.")
                margin = engine.parse_decimal(request.form.get("margin", ""), 0, 1_000_000_000)
                if margin < 1000:
                    raise engine.DeskError("가상 증거금은 1,000원 이상 입력해 주세요.")
                engine.start_position(db, owner, market, direction, int(multiplier), margin, quote)
            elif action_name == "close":
                position = engine.parse_decimal(request.form.get("id", ""), 0, 1_000_000_000)
                engine.close_position(db, owner, position, quote)
    except engine.DeskError as error:
        return render(owner, market, error=str(error)), 400
    anchor = "wallet-funding" if action_name == "fund" else None
    extra = {"kind":order_type, "side":side} if action_name == "spot" else {}
    return redirect(url_for("desk.board", market=market, ok=action_name, _anchor=anchor, **extra), code=303)


def register(app):
    engine.initialize()
    app.register_blueprint(bp)



def get_book(market):
    try:
        return desk_market.book(market)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


@bp.get("/order-book")
def market_book():
    market = request.args.get("market", "")
    if market not in engine.MARKETS:
        abort(404)
    depth = get_book(market)
    if depth is None:
        return {"error": "호가 조회 지연"}, 503
    buy_cap, sell_cap = engine.book_capacity(depth)
    return {"time": depth.stamp, "buy_cap": buy_cap, "sell_cap": sell_cap / engine.COIN, "levels": [
        {
            "ask_price": ask[0] / engine.PRICE, "ask_size": ask[1] / engine.COIN,
            "bid_price": bid[0] / engine.PRICE, "bid_size": bid[1] / engine.COIN,
        }
        for ask, bid in list(zip(depth.asks, depth.bids))[:8]
    ]}


@bp.get("/markers")
def markers():
    market = request.args.get("market", "")
    if market not in engine.MARKETS:
        abort(404)
    owner = accounts.current()[2]
    if not valid_account(owner):
        return {"markers": []}
    since = engine.now_ms() - 181 * 86400000
    with closing(sqlite3.connect(engine.DB)) as db:
        orders = db.execute(
            """SELECT id, mode, side, fill_price, size, fee, done, reason
               FROM desk_orders WHERE owner=? AND market=? AND status='filled' AND done>=?
               ORDER BY done DESC LIMIT 200""", (owner, market, since),
        ).fetchall()
        positions = db.execute(
            """SELECT id,direction,entry,size,open_fee,opened,status,exit,exit_fee,closed
               FROM desk_positions WHERE owner=? AND market=? AND (opened>=? OR closed>=?)
               ORDER BY opened DESC LIMIT 100""", (owner, market, since, since),
        ).fetchall()
    data = [
        {"id": f"order-{key}", "mode": "auto" if mode == "auto" else "manual",
         "side": side, "price": price / engine.PRICE, "quantity": btc_display(size),
         "fee": fee, "time": done, "reason": reason or "가상 주문 체결"}
        for key, mode, side, price, size, fee, done, reason in orders
    ]
    for key, direction, entry, size, charge, opened, status, exit, exit_fee, closed in positions:
        opening = "buy" if direction == "long" else "sell"
        label = "롱" if direction == "long" else "숏"
        for suffix, stamp, side, price, fee, reason in (
            ("open", opened, opening, entry, charge, f"{label} 포지션 진입"),
            ("close", closed, "sell" if opening == "buy" else "buy", exit, exit_fee,
             "증거금 소진으로 모의 청산" if status == "liquidated" else f"{label} 포지션 종료"),
        ):
            if stamp and stamp >= since:
                data.append({"id": f"position-{key}-{suffix}", "mode": "margin", "side": side,
                             "price": price / engine.PRICE, "quantity": btc_display(size),
                             "fee": fee, "time": stamp, "reason": reason})
    return {"markers": sorted(data, key=lambda item: item["time"], reverse=True)}


@bp.get("/review/<int:sale>")
def review(sale):
    import coach
    if sale>9223372036854775807:
        abort(404)
    if sale:
        owner=accounts.current()[2]
        if not valid_account(owner):
            abort(404)
        with closing(sqlite3.connect(engine.DB)) as db:
            db.row_factory=sqlite3.Row
            sale_row=db.execute("""SELECT * FROM desk_orders WHERE id=? AND owner=?
                AND side='sell' AND status='filled'""",(sale,owner)).fetchone()
            if not sale_row:
                abort(404)
            market=sale_row["market"]
            buy=db.execute("""SELECT done FROM desk_orders WHERE owner=? AND market=?
                AND side='buy' AND status='filled' AND (done<? OR (done=? AND id<?))
                ORDER BY done DESC,id DESC LIMIT 1""",(owner,market,sale_row["done"],sale_row["done"],sale)).fetchone()
            if not buy:
                abort(404)
            cutoff=buy[0]//60000*60000
    else:
        market="KRW-BTC"
        cutoff=(engine.now_ms()//300000-1)*300000
    try:
        result=coach.compare(coach.history(market,cutoff),cutoff)
    except (OSError,ValueError,TypeError,IndexError,KeyError):
        return {"error":"과거 시세 조회가 지연돼요. 잠시 후 다시 시도하세요."},503
    return result or {"error":"연속된 1분봉이나 비교할 구간이 부족해요. 다른 거래를 선택하세요."}

