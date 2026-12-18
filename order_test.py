"""Run with python order_test.py. Uses only a disposable database and simulated depth."""
from pathlib import Path
from tempfile import TemporaryDirectory
import re
from flask import Flask
import desk
import desk_engine as engine


def test_orders():
    app = Flask("desk")
    app.testing = True
    app.register_blueprint(desk.bp)
    original = engine.DB, desk.get_book, desk.get_quotes
    with TemporaryDirectory() as directory:
        try:
            engine.DB = Path(directory) / "orders.sqlite"
            engine.initialize(engine.DB)
            desk.get_quotes = lambda: {}
            desk.get_book = lambda _: engine.Depth(engine.now_ms(), ((6007900000, 200000000),),
                                                  ((6007000000, 200000000),))
            client = app.test_client()

            def submit(action, expected=200, **fields):
                token = re.search('name="token" value="([^"]+)"', client.get("/desk").text)[1]
                response = client.post("/desk/action", data=dict(token=token, action=action,
                    market="KRW-BTC", **fields), follow_redirects=True)
                assert response.status_code == expected
                return response.text

            submit("fund", fund_action="set", amount="201000000")
            html = submit("spot", kind="limit", side="buy", limit="110,000,000", amount_krw="150,000,000")
            assert 'value="limit" selected' in html and '110,000,000' in html
            assert 'data-order-status="pending"' in html
            html = submit("cancel", id="1")
            assert 'data-available-cash="201000000"' in html
            html = submit("spot", expected=400, kind="market", side="buy", amount_krw="150000000")
            assert 'data-available-cash="201000000"' in html and "현재 호가" in html
            html = submit("spot", kind="market", side="buy", amount_krw="110000000")
            assert 'data-available-cash="91000000"' in html
            html = submit("spot", kind="limit", side="sell", sell_all="1", limit="120000000")
            assert "지정가 매도" in html and 'data-available-size="0.00000000"' in html
        finally:
            engine.DB, desk.get_book, desk.get_quotes = original


if __name__ == "__main__":
    test_orders()
    print("Large spot and limit orders OK")
