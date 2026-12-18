import tempfile,re
from pathlib import Path
from flask import Flask
import desk,desk_engine as e, accounts
def test_accounts():
    app=Flask("desk")
    app.testing=True
    with tempfile.TemporaryDirectory() as tmp:
        original=e.DB
        e.DB=Path(tmp)/'test.sqlite'
        try:
            e.initialize(e.DB)
            app.register_blueprint(desk.bp)
            from unittest.mock import patch
            with patch.object(desk,'get_quotes',return_value={}),patch.object(desk,'get_book',side_effect=lambda m:e.Depth(e.now_ms(),((6035788523,200000000),),((6007000000,200000000),))):
                scenario(app)
        finally:
            e.DB=original

def scenario(app):
    a,b,c=[app.test_client() for _ in range(3)]
    url='https://localhost'
    def page(client):
        return client.get('/desk',base_url=url).get_data(as_text=True)
    def token(client):
        return re.search('data-token="([^"]+)"',page(client))[1]
    def post(client,path='action',status=303,**data):
        data.setdefault("market","KRW-BTC")
        if "token" not in data:data["token"]=token(client)
        response=client.post('/desk/'+path,base_url=url,data=data)
        assert response.status_code==status,(response.status_code,response.data[:150])
    post(a,action="spot",kind="market",side="buy",amount_krw="10000")
    post(a,action="spot",kind="limit",side="buy",amount_krw="20000",limit="50000000")
    initial=a.get_cookie(accounts.COOKIE).value
    old=token(a)
    login=dict(username="tester",password="example-pass")
    post(a,'account',action='signup',repeat=login['password'],**login)
    assert "60,357,885.23원" in page(a)
    c.set_cookie(accounts.COOKIE,initial)
    assert "60,357,885.23원" not in page(c)
    post(c,action="restart",amount="12345678",confirm="yes",status=403,token=old)
    post(a,"preferences",key="stars",value='"BTC"',status=200)
    post(b,"account",action="login",username="tester",password="wrong-password",status=400)
    post(b,"account",action="login",**login)
    assert "60,357,885.23원" in page(b) and '"stars": "BTC"' in page(b)
    stale=token(b)
    post(a,action="restart",amount="123456789",confirm="yes")
    post(b,action="restart",amount="1111111",confirm="yes",status=403,token=stale)
    assert "123,456,789원" in page(b) and "60,357,885.23원" not in page(b)
    assert "123,456,789원" not in page(c)
    with e.transaction(e.DB) as db:
        assert db.execute("SELECT status FROM desk_orders WHERE kind='limit'").fetchone()[0]=='cancelled'
        assert db.execute("SELECT trades FROM round_history").fetchone()[0]==1
    post(b,"account",action="logout")
    assert "123,456,789원" not in page(b)
    assert "123,456,789원" in page(a)
    print("PASS account tests")
if __name__=="__main__":test_accounts()
