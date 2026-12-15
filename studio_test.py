from flask import Flask
import desk_engine as e, desk, studio
from tempfile import TemporaryDirectory
from pathlib import Path
import sqlite3, json

app=Flask(__name__)
market="KRW-BTC"
with TemporaryDirectory() as tmp:
    path=e.DB=Path(tmp)/"test.sqlite"
    e.initialize(path)
    app.register_blueprint(desk.bp)
    app.testing=True
    def tick(price):
        t=e.now_ms()+1000
        levels=((price*100,10**11),)
        return {market:e.Quote(market,price*100,t)}, {market:e.Depth(t,levels,levels)}
    with e.transaction(path) as db:
        e.place_buy_budget(db,"user",market,500000,"market",None,tick(100000)[1][market])
        e.place(db,"user",market,"sell",e.COIN,"limit",15000000,None)
        studio.configure(db,"user",market,"guard",dict(loss="3"))
    e.process(path,*tick(90000))
    with e.transaction(path) as db:
        assert e.holding(db,"user",market)==e.COIN
        assert e.remaining(db,"user",market)[1]==0
        assert studio.report(db,"user",market)["curve"][-1]<0
        studio.configure(db,"auto",market,"plan",dict(take="3",share="50",volume="1.5",rsi="30"))
        db.execute("UPDATE plans SET started=0")
        db.execute("INSERT INTO radar VALUES (?,?)",(market,json.dumps(dict(end=e.now_ms(),volume_ratio=2,rsi=28))))
    e.process(path,*tick(90000))
    with e.transaction(path) as db:
        assert e.holding(db,"auto",market)>0
        db.execute("UPDATE plans SET checked=0")
    e.process(path,*tick(100000))
    with e.transaction(path) as db:
        assert e.holding(db,"auto",market)==0 and studio.report(db,"auto",market)["wins"]==1
        db.execute("DELETE FROM radar")
    studio.scan(market)
    c=app.test_client()
    for m in e.MARKETS:
        assert c.get("/desk?market="+m).status_code==200
    for unit in [1,5,15,60,1440]:
        res=c.get(f"/desk/chart?market={market}&unit={unit}")
        print(unit,res.status_code,len(res.json.get("candles",[])))
        assert res.status_code==200
    print("OK")
