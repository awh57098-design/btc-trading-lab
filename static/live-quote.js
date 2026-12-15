const quotePanel = document.querySelector("#live-quote");
const priceText = document.querySelector("#live-price");
const timeText = document.querySelector("#live-trade-time");

const priceFormat = new Intl.NumberFormat("ko-KR");
const timeFormat = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  dateStyle: "medium",
  timeStyle: "medium",
});

let loading = false;

async function updateQuote() {
  if (document.hidden || loading) return;
  loading = true;

  try {
    const response = await fetch(quotePanel.dataset.quoteUrl);
    if (!response.ok) throw new Error("현재가 조회 실패");

    const quote = await response.json();
    document.dispatchEvent(new CustomEvent("btc-quote", { detail: quote }));
    const tradedAt = new Date(quote.trade_timestamp_ms);
    priceText.textContent = priceFormat.format(quote.price_krw) + "원";
    timeText.textContent = "업비트 · 최근 체결 " + timeFormat.format(tradedAt) + " (KST)";
  } catch {
    document.dispatchEvent(new CustomEvent("btc-quote", { detail: null }));
    priceText.textContent = "현재가를 잠시 불러올 수 없어요.";
    timeText.textContent = "화면을 열어 두면 다시 조회해요.";
  } finally {
    loading = false;
  }
}

updateQuote();
setInterval(updateQuote, 15000);
document.addEventListener("visibilitychange", updateQuote);

