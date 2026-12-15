import json
from urllib.request import Request, urlopen

TICKER_URL = "https://api.upbit.com/v1/ticker?markets=KRW-BTC"


def fetch_btc_quote():
    request = Request(TICKER_URL, headers={"Accept": "application/json"})
    with urlopen(request, timeout=5) as response:
        ticker = json.load(response)[0]

    if ticker["market"] != "KRW-BTC" or ticker["trade_price"] <= 0:
        raise ValueError("BTC/KRW 현재가를 확인할 수 없습니다.")

    return {
        "price_krw": ticker["trade_price"],
        "trade_timestamp_ms": ticker["trade_timestamp"],
        "daily_change_rate": ticker["signed_change_rate"],
        "daily_high": ticker["high_price"],
        "daily_low": ticker["low_price"],
        "turnover_24h": ticker["acc_trade_price_24h"],
    }
