(() => {
  const market = document.querySelector("#public-market");
  if (!market) return;
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
  const size = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 4, maximumFractionDigits: 4 });
  const compact = new Intl.NumberFormat("ko-KR", { notation: "compact", maximumFractionDigits: 1 });
  const time = new Intl.DateTimeFormat("ko-KR", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Seoul",
  });
  const get = id => document.getElementById(id);
  let loading = false;

  function row(values, colorColumn, color) {
    const line = document.createElement("tr");
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === colorColumn) cell.className = color;
      line.append(cell);
    });
    return line;
  }

  function depthRow(price, quantity, side) {
    const line = row([number.format(price), size.format(quantity)], 0, side === "buy" ? "ask" : "bid");
    if (market.classList.contains("unified-market")) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = number.format(price);
      button.setAttribute("aria-label", number.format(price) + "원 " + (side === "buy" ? "매수" : "매도") + " 지정가 입력");
      button.dataset.limitPrice = String(price);
      button.dataset.limitSide = side;
      line.firstChild.replaceChildren(button);
    }
    return line;
  }

  async function refreshBook() {
    if (document.hidden || loading) return;
    loading = true;
    try {
      const response = await fetch(market.dataset.bookUrl);
      if (!response.ok) throw new Error("호가 조회 실패");
      const book = await response.json();
      const levels = book.levels;
      get("asks").replaceChildren(...levels.slice().reverse().map(entry =>
        depthRow(entry.ask_price, entry.ask_size, "buy")));
      get("bids").replaceChildren(...levels.map(entry =>
        depthRow(entry.bid_price, entry.bid_size, "sell")));
      get("book-spread").textContent = "매수·매도 가격 차이 " +
        number.format(levels[0].ask_price - levels[0].bid_price) + "원";
      get("book-time").textContent = time.format(book.time) + " KST";
      document.dispatchEvent(new CustomEvent("btc-order-book", { detail: book }));
    } catch {
      document.dispatchEvent(new CustomEvent("btc-order-book", { detail: null }));
      get("book-time").textContent = get("asks").children.length ? "갱신 지연" : "조회 실패";
    } finally {
      loading = false;
    }
  }

  document.addEventListener("btc-market-trades", event => {
    const trades = event.detail;
    get("market-tape").replaceChildren(...trades.map(trade =>
      row([time.format(trade.time), number.format(trade.price), size.format(trade.size)],
        1, trade.side === "BID" ? "bid" : "ask")));
    get("tape-time").textContent = trades.length ? time.format(trades[0].time) + " KST" : "체결 없음";
  });

  const percent = value => (value > 0 ? "+" : "") + (value * 100).toFixed(2) + "%";
  function movement(element, value) {
    element.textContent = percent(value);
    element.classList.toggle("market-up", value > 0);
    element.classList.toggle("market-down", value < 0);
  }

  document.addEventListener("btc-quote", event => {
    const quote = event.detail;
    if (!quote) {
      for (const id of ["market-change", "market-high", "market-low", "market-turnover"]) {
        get(id).textContent = "—";
      }
      document.querySelectorAll("[data-valuation]").forEach(account => {
        account.querySelector("[data-equity]").textContent = "—";
        account.querySelector("[data-return]").textContent = "";
      });
      return;
    }
    movement(get("market-change"), quote.daily_change_rate);
    get("market-high").textContent = number.format(quote.daily_high) + "원";
    get("market-low").textContent = number.format(quote.daily_low) + "원";
    get("market-turnover").textContent = compact.format(quote.turnover_24h) + "원";

    document.querySelectorAll("[data-valuation]").forEach(account => {
      const value = Number(account.dataset.cash.replaceAll(",", "")) + Number(account.dataset.btc) * quote.price_krw;
      account.querySelector("[data-equity]").textContent = number.format(value) + "원";
      movement(account.querySelector("[data-return]"), (value - 1_000_000) / 1_000_000);
    });
  });

  document.addEventListener("visibilitychange", refreshBook);
  refreshBook();
  setInterval(refreshBook, market.classList.contains("unified-market") ? 5000 : 10000);
})();

