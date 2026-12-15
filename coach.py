"""Nearest-neighbour review of completed spot sales. No account info leaves EC2."""
from datetime import datetime, timezone
from functools import lru_cache
from math import log1p
from statistics import fmean, median, pstdev
import desk_market as feed


@lru_cache(maxsize=384)
def history(market, cutoff):
    # to is exclusive. Keep the local timestamp check even if the provider changes.
    stop=datetime.fromtimestamp(cutoff/1000,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw=feed.fetch("candles/minutes/1", market=market,count=200,to=stop)
    rows=[]
    for r in reversed(raw):
        stamp=datetime.fromisoformat(r["candle_date_time_utc"]).replace(tzinfo=timezone.utc)
        end=int(stamp.timestamp()*1000)+60000
        if end<=cutoff:
            rows.append(dict(end=end,close=float(r["trade_price"]),volume=float(r["candle_acc_trade_volume"])))
    return feed.add_indicators(rows)


def features(rows,i):
    c=rows[i]
    if c["rsi"] is None or c["volume_ratio"] is None:
        return None
    return (c["rsi"],log1p(c["volume_ratio"]),100*(c["close"]/rows[i-5]["close"]-1),
            100*(c["close"]/fmean(x["close"] for x in rows[i-19:i+1])-1))


def compare(rows,cutoff):
    if len(rows)<60 or rows[-1]["end"]!=cutoff:
        return None
    target=features(rows,len(rows)-1)
    if target is None:
        return None
    candidates=[]
    for i in range(20,len(rows)-5):
        x=features(rows,i)
        if x and rows[i+5]["end"]-rows[i]["end"]==300000:
            candidates.append((x,rows[i]["end"],100*(rows[i+5]["close"]/rows[i]["close"]-1)))
    if len(candidates)<20:
        return None
    scale=[max(pstdev(col),1e-8) for col in zip(*(r[0] for r in candidates))]
    def distance(item):
        return sum(((v-ref)/s)**2 for v,ref,s in zip(item[0],target,scale))
    samples=[]
    for x,stamp,change in sorted(candidates,key=distance):
        if all(abs(stamp-r["time"])>=300000 for r in samples):
            samples.append(dict(time=stamp,change=change))
        if len(samples)==8:
            break
    if len(samples)<5:
        return None
    outcomes=[s["change"] for s in samples]
    return dict(end=cutoff,rsi=target[0],ratio=rows[-1]["volume_ratio"],momentum=target[2],
                mean_gap=target[3],samples=samples,up=sum(v>0 for v in outcomes),
                median=median(outcomes),baseline=median(c[2] for c in candidates),count=len(candidates))

