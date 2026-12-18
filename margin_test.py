import desk_engine as e

def test_margin_choices():
    for price in (6035788523, 12345678901, 100000000000, 3124):
        quote=e.Quote("KRW-BTC",price,e.now_ms())
        for cash in (0,1000,1001,1002,4001,12345,1000000,999999999,1000000000):
            choices=e.margin_choices(cash,quote)
            for leverage in (1,2,3):
                for pct in (25,50,75,100):
                    cap=cash*pct//100
                    if pct not in choices[leverage]:
                        assert 1000+e.position_entry(1000,leverage,price)[1]>cap
                        continue
                    margin,charge=choices[leverage][pct]
                    assert margin>=1000 and margin+charge<=cap
                    assert charge==e.position_entry(margin,leverage,price)[1]
                    assert margin+1+e.position_entry(margin+1,leverage,price)[1]>cap
    print("PASS margin limits")
if __name__=="__main__":
    test_margin_choices()
