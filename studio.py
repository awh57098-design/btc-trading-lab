"""Spot accounting, one-shot protection and completed-candle strategies."""
import json
import logging
from time import sleep, time
import desk_engine as e
import desk_market as feed


def ledger(db, owner):
    entries={}
    lots, sales, curve, fills = {}, [], [0], 0
    for row in db.execute("""SELECT o.*,c.rsi,c.ratio,c.stamp FROM desk_orders o LEFT JOIN entry_context c ON c.id=o.id WHERE o.owner=? AND o.status='filled'
                             ORDER BY o.done,o.id""", (owner,)):
        fills += 1
        m, n = row["market"], row["size"]
        qty, cost = lots.get(m, (0,0))
        if row["side"] == "buy":
            entries[m]=dict(done=row["done"],rsi=row["rsi"],ratio=row["ratio"],stamp=row["stamp"],price=row["fill_price"])
            lots[m] = (qty+n, cost+e.money(n,row["fill_price"],True)+row["fee"])
        elif qty >= n:
            basis = cost*n//qty
            profit = e.money(n,row["fill_price"])-row["fee"]-basis
            lots[m] = (qty-n, cost-basis)
            curve.append(curve[-1]+profit)
            sales.append(dict(id=row["id"],exit=row["fill_price"],fee=row["fee"],basis=basis,entry=entries.get(m),symbol=m[4:], profit=profit, stamp=row["done"], reason=row["reason"],
                              rate=profit*100/max(1,basis), auto=row["mode"]=="auto"))
    return lots, sales, curve, fills


def report(db,owner,market):
    lots,sales,curve,fills = ledger(db,owner)
    radar = {m:json.loads(payload) for m,payload in db.execute("SELECT * FROM radar")}
    events = [dict(r) for r in db.execute("SELECT * FROM pulses ORDER BY stamp DESC LIMIT 24")]
    plans = {r["kind"]:dict(r) for r in db.execute("SELECT * FROM plans WHERE owner=? AND market=?", (owner,market))}
    for p in plans.values():
        p.update(json.loads(p["config"]))
    losses=[a for a in sales if a["profit"]<0 and a["entry"] and a["entry"]["ratio"] is not None][-10:]
    spikes=sum(a["entry"]["ratio"]>=3 for a in losses)
    running=[dict(r) for r in db.execute("""SELECT market,kind,note FROM plans WHERE owner=?
        UNION ALL SELECT market,'price',status FROM desk_rules WHERE owner=? AND enabled=1""",(owner,owner))]
    pending = [dict(row) for row in db.execute("""
        SELECT market, SUM(reserved) AS cash,
               SUM(CASE WHEN side='sell' THEN size ELSE 0 END) AS selling
        FROM desk_orders WHERE owner=? AND status='pending' GROUP BY market
    """,(owner,))]
    margin_pnl = db.execute("""SELECT COALESCE(SUM(pnl-open_fee),0)
        FROM desk_positions WHERE owner=? AND status!='open'""",(owner,)).fetchone()[0]
    return dict(pending={r["market"]:r for r in pending},margin_pnl=margin_pnl,running=running,losses=len(losses),spikes=spikes,lots=lots, sales=sales[::-1][:20], curve=curve[-200:], fills=fills,
                exits=len(sales), wins=sum(s["profit"]>0 for s in sales), radar=radar,
                pulses=events, plans=plans, now=e.now_ms())


def scan(m):
    rows=feed.chart(m,1,True)
    if len(rows)<21 or not 0 <= e.now_ms()-rows[-1]["end"] < 120000:
        return
    c,prev=rows[-1],rows[-2]
    delta=100*(c["close"]/rows[-6]["close"]-1) if c["end"]-rows[-6]["end"]==300000 else None
    tags=[]
    if c["volume_spike"]:
        tags.append(f"거래량 {c['volume_ratio']:.1f}배")
    if delta is not None and abs(delta)>=2:
        tags.append(f"5분 {delta:+.2f}%")
    if c["rsi"] is not None and (c["rsi"]>=70 or c["rsi"]<=30):
        tags.append(f"RSI {c['rsi']:.1f}")
    if all(r["ma5"] and r["ma20"] for r in (c,prev)):
        if (c["ma5"]>c["ma20"]) != (prev["ma5"]>prev["ma20"]):
            tags.append("단기선 상향 돌파" if c["ma5"]>c["ma20"] else "단기선 하향 돌파")
    payload = dict(c,delta=delta,signal=" · ".join(tags),line=[r["close"] for r in rows[-45:]])
    with e.transaction(e.DB) as db:
        db.execute("INSERT OR REPLACE INTO radar VALUES (?,?)",(m,json.dumps(payload)))
        if tags:
            db.execute("INSERT OR IGNORE INTO pulses VALUES (?,?,?,?)",(m,c["end"],c["close"],payload["signal"]))
        db.execute("DELETE FROM pulses WHERE stamp<?",(e.now_ms()-86400000*7,))


def radar_loop():
    while True:
        for symbol in e.MARKETS:
            try:
                scan(symbol)
            except Exception:
                logging.exception("Radar delayed: %s",symbol)
            sleep(.4)
        sleep(max(1,65-time()%60))


def remove(db,owner,m,kind):
    db.execute("DELETE FROM plans WHERE owner=? AND market=? AND kind=?",(owner,m,kind))


def configure(db,owner,m,kind,f):
    if kind=="disarm":
        remove(db,owner,m,"guard")
        return
    cfg={key:e.parse_decimal(f.get(key,""),2,9900) if f.get(key) else 0 for key in ("take","loss","trail")}
    if not any(cfg.values()):
        raise e.DeskError("익절, 손절, 추적 손절 중 하나 이상을 입력해 주세요.")
    if kind=="guard":
        if not e.holding(db,owner,m):
            raise e.DeskError("이 종목을 매수한 뒤 예약할 수 있어요.")
        if db.execute("SELECT 1 FROM plans WHERE owner=? AND market=? AND kind='plan'",(owner,m)).fetchone():
            raise e.DeskError("지표 자동매매를 먼저 중지해 주세요.")
        if db.execute("SELECT 1 FROM desk_rules WHERE owner=? AND market=? AND enabled=1",(owner,m)).fetchone():
            raise e.DeskError("가격 자동매매를 먼저 중지해 주세요.")
    else:
        cfg.update(rsi=e.parse_decimal(f.get("rsi",""),0,100),
                   volume=e.parse_decimal(f.get("volume",""),2,10000),
                   share=e.parse_decimal(f.get("share",""),0,100),
                   either=f.get("join")=="or")
        e.stop_rule(db,owner,m)
        remove(db,owner,m,"guard")
    db.execute("INSERT OR REPLACE INTO plans VALUES (?,?,?,?,0,?,0,?)",
               (owner,m,kind,json.dumps(cfg),e.now_ms(),"첫 시세 대기"))


def decision(db,row,q,book):
    owner,m,k=row["owner"],row["market"],row["kind"]
    cfg=json.loads(row["config"])
    n=e.holding(db,owner,m)
    available,free=e.remaining(db,owner,m)
    peak=row["peak"]
    if n:
        lots=ledger(db,owner)[0]
        qty,cost=lots.get(m,(0,0))
        if qty!=n or not cost:
            return peak,"평균 매수가 확인 대기"
        peak=max(peak,q.price)
        change=(q.price*n/(cost*e.UNIT)-1)*10000
        draw=(1-q.price/peak)*10000
        reason=None
        for key,label,v in (("loss","손절",-change),("take","익절",change),("trail","추적 손절",draw)):
            if cfg[key] and v>=cfg[key]-1e-7:
                reason=f"{label} {cfg[key]/100:g}% 도달 · 평가 등락 {change/100:+.2f}%"
                break
        if not reason:
            return peak,f"매도 조건 대기 · 평가 등락 {change/100:+.2f}%"
        if not free:
            return peak,"지정가에 묶인 수량은 매도할 수 없어요."
        side,size="sell",free
    elif k=="guard":
        remove(db,owner,m,k)
        return 0,"종료"
    else:
        signal=db.execute("SELECT payload FROM radar WHERE market=?",(m,)).fetchone()
        if not signal:
            return 0,"첫 지표 대기"
        c=json.loads(signal[0])
        r,v=c["rsi"],c["volume_ratio"]
        if not 0<=e.now_ms()-c["end"]<90000 or r is None or v is None:
            return 0,"최신 1분봉 대기"
        last=db.execute("SELECT MAX(done) FROM desk_orders WHERE owner=? AND market=? AND status='filled'",(owner,m)).fetchone()[0]
        if c["end"]<=max(last or 0,row["started"]):
            return 0,"다음 1분봉 대기"
        match=any if cfg["either"] else all
        if not match([r<=cfg["rsi"],v>=cfg["volume"]/100]):
            return 0,f"매수 대기 · RSI {r:.1f} · 거래량 {v:.2f}배"
        side="buy"
        size=e.buy_size_for_budget(available*cfg["share"]//100,None,book)
        reason=f"지표 조건 충족 · RSI {r:.1f} · 거래량 {v:.2f}배"
    price=book.execution(side,size)
    if not price:
        return peak,"체결 가능 호가 또는 잔고 대기"
    charge=e.fill(db,owner,"auto" if side=="buy" else "spot",m,side,size,price)
    e.record_order(db,owner,"auto",m,side,size,"trigger",price=price,charge=charge,reason=reason)
    if k=="guard":
        remove(db,owner,m,k)
    return (price if side=="buy" else 0),reason


def execute_plans(db,quotes,books):
    for row in db.execute("SELECT * FROM plans").fetchall():
        m=row["market"]
        q=quotes.get(m)
        book=books.get(m)
        if not q or not book or q.stamp<=max(row["started"],row["checked"]):
            continue
        try:
            peak,note=decision(db,row,q,book)
        except e.DeskError as exc:
            peak,note=row["peak"],str(exc)
        db.execute("UPDATE plans SET peak=?,checked=?,note=? WHERE owner=? AND market=? AND kind=?",
                   (peak,q.stamp,note,row["owner"],m,row["kind"]))


