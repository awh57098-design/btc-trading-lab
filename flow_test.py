from flask import Flask
from tempfile import TemporaryDirectory
from pathlib import Path
import desk_engine as e, desk, studio, re, json
app=Flask(__name__)
app.testing=True
m="KRW-BTC"
def book(price=60000000):
    levels=((price*100,1000000000),)
    return e.Depth(e.now_ms(),levels,levels)
def run(price):
    with e.transaction(path) as db:
        db.execute("UPDATE plans SET checked=0,started=0")
    e.process(path,{m:e.Quote(m,price*100,e.now_ms())},{m:book(price)})
with TemporaryDirectory() as tmp:
    path=e.DB=Path(tmp)/"wallet.sqlite"
    e.initialize(path)
    app.register_blueprint(desk.bp)
    desk.get_book=lambda market:book()
    desk.get_quotes=lambda:{m:e.Quote(m,6000000000,e.now_ms())}
    with e.transaction(path) as db:
        db.execute("INSERT INTO radar VALUES (?,?)",(m,json.dumps(dict(end=e.now_ms(),volume_ratio=4,rsi=80,delta=1,signal="test"))))
    c=app.test_client()
    html=c.get("/desk").text
    def submit(action,**kw):
        global html
        token=re.search('name="token" value="([^"]+)"',html)[1]
        res=c.post("/desk/action",data=dict(token=token,action=action,market=m,**kw),follow_redirects=True)
        assert res.status_code==200,(res.status_code,res.text[:200])
        html=res.text
    submit("spot",side="buy",kind="market",amount_krw="250000")
    assert "0.004" in html
    submit("guard",trail="2")
    run(66000000)
    run(64000000)
    html=c.get("/desk").text
    assert "추적 손절 2%" in html and "4.00배" in html and "직전 매수가" in html
    assert c.get("/desk/review/2").status_code==200
    assert app.test_client().get("/desk/review/2").status_code==404
    submit("plan",take="5",loss="3",share="50",rsi="30",volume="2",join="and")
    assert "지표 자동매매" in html
    submit("stop")
    submit("spot",side="buy",kind="limit",amount_krw="30000",limit="40000000")
    submit("cancel",id="3")
    assert "취소" in html
    submit("spot",side="buy",kind="market",amount_krw="30000")
    submit("spot",side="sell",kind="market",sell_all="1")
    assert "직전 매수가" not in app.test_client().get("/desk").text
    print("POST actions / trailing / ledger / cookie isolation OK")

