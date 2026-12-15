import boto3
from boto3.dynamodb.conditions import Key


def load_candles():
    dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
    table = dynamodb.Table("btc-daily-candles")
    query = {"KeyConditionExpression": Key("market").eq("KRW-BTC")}
    candles = []

    while True:
        page = table.query(**query)
        for item in page["Items"]:
            candles.append({
                "day": item["day"],
                "open": float(item["open"]),
                "close": float(item["close"]),
            })

        next_key = page.get("LastEvaluatedKey")
        if not next_key:
            return candles
        query["ExclusiveStartKey"] = next_key


if __name__ == "__main__":
    candles = load_candles()
    print(f"조회 건수: {len(candles)}")
    if candles:
        print(f"날짜 범위: {candles[0]['day']} ~ {candles[-1]['day']}")
