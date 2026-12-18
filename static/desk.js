(() => {
  const desk = document.querySelector(".desk");
  if (!desk) return;

  desk.classList.add("terminal-ready");
  const kind = document.querySelector("#desk-kind");
  const marketPanel = document.querySelector("#public-market");
  const orderHint = document.querySelector("#desk-order-hint");
  const submit = document.querySelector("#desk-submit");
  const sideButtons = [...desk.querySelectorAll("button[data-side]")];
  const kindButtons = [...desk.querySelectorAll("button[data-kind]")];
  let history = new URL(location.href).searchParams.has("ok") ? "all" : "pending";

  const limit = document.querySelector("#desk-limit-label input");
  const panels = [...document.querySelectorAll("[data-panel]")];
  const buttons = [...document.querySelectorAll("button[data-mode]")];
  function choose(mode) {
    panels.forEach(panel => { panel.hidden = panel.dataset.panel !== mode; });
    buttons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.mode === mode)));
  }
  buttons.forEach(button => button.addEventListener("click", () => choose(button.dataset.mode)));
  choose(desk.dataset.mode || "spot");
  const rejection = document.getElementById("margin-error");
  if (rejection) {
    const form = rejection.closest("form");
    window.addEventListener("load", () => {
      rejection.focus({preventScroll:true});
      rejection.scrollIntoView({block:"center"});
    }, {once:true});
    form.addEventListener("input", () => {
      rejection.remove();
      form.elements.margin.removeAttribute("aria-describedby");
    }, {once:true});
  }
  function toggleLimit() {
    const isLimit = kind.value === "limit";
    limit.disabled = !isLimit;
    limit.required = isLimit;
    document.querySelector("#price-caption").textContent = isLimit ? "지정가 · 1개당 가격 (원)" : "주문 가격 (원)";
    limit.placeholder = isLimit ? "예: 110,000,000" : "시장가 · 현재 호가로 체결";
    if (!isLimit) limit.value = "";
    if (isLimit) submit.textContent = "지정가 " + (kind.form.elements.side.value === "buy" ? "매수" : "매도");
    else submit.textContent = "시장가 " + (kind.form.elements.side.value === "buy" ? "매수" : "매도");
    kindButtons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.kind === kind.value)));
    orderHint.textContent = kind.value === "market"
      ? "지금 체결할 수 있는 상대 호가를 사용해요."
      : "이 가격 또는 더 유리한 가격에서 전량 체결돼요.";
  }
  kind.addEventListener("change", toggleLimit);
  toggleLimit();

  const side = kind.form.elements.side;
  const quantity = kind.form.elements.size;
  const amountKrw = kind.form.elements.amount_krw;
  const sellAll = kind.form.elements.sell_all;
  const allButton = desk.querySelector("[data-sell-all]");
  const shares = [...desk.querySelectorAll("button[data-share]")];
  const balance = () => document.querySelector("#desk-available").dataset;
  const marginInput = desk.querySelector('input[name="margin"]');
  const multiplier = marginInput.form.elements.multiplier;
  const marginButtons = [...desk.querySelectorAll("[data-margin-share]")];
  const marginPreview = document.getElementById("margin-preview");
  let selectedShare = null;
  function showMarginChoices(apply = false) {
    const table = JSON.parse(document.getElementById("ticket-margin-cash").dataset.choices);
    const options = table[multiplier.value];
    const option = options?.[selectedShare];
    if (apply && option) {
      marginInput.value = String(option[0]);
      if (rejection) {
        rejection.remove();
        marginInput.removeAttribute("aria-describedby");
      }
    }
    if (!option || String(option[0]) !== marginInput.value) selectedShare = null;
    for (const button of marginButtons) {
      const pct = button.dataset.marginShare;
      button.disabled = !options?.[pct];
      button.setAttribute("aria-pressed", String(pct === selectedShare));
    }
    if (selectedShare) {
      const [amount, fee] = option;
      marginPreview.textContent = "증거금 " + amount.toLocaleString("ko-KR") +
        "원 + 진입 수수료 " + fee.toLocaleString("ko-KR") +
        "원 · 합계 " + (amount + fee).toLocaleString("ko-KR") + "원";
    } else {
      marginPreview.textContent = !options ? "최신 시세를 기다리고 있어요." :
        !options[100] ? "최소 증거금 1,000원과 진입 수수료가 필요해요." :
        "주문 가능 원화에서 진입 수수료를 뺀 증거금을 입력해요.";
    }
  }
  for (const button of marginButtons) button.addEventListener("click", () => {
    selectedShare = button.dataset.marginShare;
    showMarginChoices(true);
  });
  multiplier.addEventListener("change", () => showMarginChoices(true));
  marginInput.addEventListener("input", () => {
    selectedShare = null;
    showMarginChoices();
  });
  document.addEventListener("studio-refresh", () => showMarginChoices());
  showMarginChoices();
  const units = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 8 });
  const estimate = document.querySelector("#desk-estimate");
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
  const time = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false,
  });
  let latestBook;
  let stateBusy = false;

  const numeric = input => Number(input.value.replaceAll(",", "").trim());
  function updateEstimate() {
    const buying = side.value === "buy";
    const amount = numeric(buying ? amountKrw : quantity);
    const funds = balance();
    const available = Number(buying ? funds.availableCash : funds.availableSize);
    const capacity = buying ? latestBook?.buy_cap : latestBook?.sell_cap;
    let reason = "";
    if (available <= 0) reason = buying
      ? "주문 가능 원화가 0원이라 비율을 선택할 수 없어요. 가상 자금을 추가하거나 보유 코인을 매도하세요."
      : "매도 가능한 " + desk.dataset.asset + " 수량이 없어요. 보유량과 미체결 주문을 확인하세요.";
    else if (amount > available) reason = buying
      ? "주문 가능 금액은 " + number.format(available) + "원이에요. 금액을 줄이거나 가상 자금을 추가하세요."
      : "매도 가능 수량은 " + units.format(available) + " " + desk.dataset.asset + "예요.";
    else if (kind.value === "market" && capacity > 0 && amount > capacity)
      reason = "현재 호가 잔량으로는 최대 약 " + (buying ? number.format(capacity) + "원" : units.format(capacity) + " " + desk.dataset.asset) + "까지 가능해요. 주문을 줄이거나 지정가를 선택하세요.";
    estimate.classList.toggle("error", Boolean(reason));
    submit.disabled = Boolean(reason);
    if (reason) { estimate.textContent = reason; return; }
    if (kind.value === "limit" && !(numeric(limit)>0)) {
      estimate.textContent = "원하는 코인 1개 가격을 입력하거나 호가창에서 가격을 누르세요.";
      return;
    }
    const price = kind.value === "limit" ? numeric(limit)
      : latestBook?.levels[0]?.[buying ? "ask_price" : "bid_price"];
    if (!(amount > 0 && price > 0)) {
      estimate.textContent = buying ? "매수 금액을 입력하면 예상 수량이 나와요." : "매도 수량을 입력하면 예상 금액이 나와요.";
      return;
    }
    const method = kind.value === "limit" ? "지정가 기준" : "최우선 호가 기준";
    if (buying) {
      const gross = Math.floor(amount * 2000 / 2001);
      estimate.textContent = method + " 약 " + units.format(gross / price) + " " +
        desk.dataset.asset + " · 수수료 약 " + number.format(Math.ceil(gross * .0005)) + "원 포함";
    } else {
      const gross = amount * price;
      const fee = Math.ceil(gross * .0005);
      estimate.textContent = method + " 약 " + number.format(gross - fee) +
        "원 · 수수료 약 " + number.format(fee) + "원 차감";
    }
  }

  function updateShortcuts() {
    const available = balance();
    shares.forEach(button => { button.disabled = Number(available.availableCash) <= 0; });
    allButton.disabled = Number(available.availableSize) <= 0;
    if (sellAll.value === "1") quantity.value = available.availableSize;
  }

  shares.forEach(button => button.addEventListener("click", () => {
    amountKrw.value = String(Math.floor(Number(balance().availableCash) * Number(button.dataset.share) / 100));
    shares.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
    updateEstimate();
  }));
  amountKrw.addEventListener("input", () =>
    shares.forEach(button => button.setAttribute("aria-pressed", "false")));
  allButton.addEventListener("click", () => {
    sellAll.value = "1";
    allButton.setAttribute("aria-pressed", "true");
    updateShortcuts();
    updateEstimate();
  });
  quantity.addEventListener("input", () => {
    sellAll.value = "0";
    allButton.setAttribute("aria-pressed", "false");
  });

  function syncSide() {
    sideButtons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.side === side.value)));
    toggleLimit();
    submit.dataset.side = side.value;
    desk.querySelectorAll("[data-spot-input]").forEach(group => {
      group.hidden = group.dataset.spotInput !== side.value;
    });
    amountKrw.disabled = side.value !== "buy";
    amountKrw.required = !amountKrw.disabled;
    quantity.disabled = side.value !== "sell";
    quantity.required = !quantity.disabled;
  }
  sideButtons.forEach(button => button.addEventListener("click", () => {
    side.value = button.dataset.side;
    syncSide();
    updateEstimate();
  }));
  kindButtons.forEach(button => button.addEventListener("click", () => {
    kind.value = button.dataset.kind;
    toggleLimit();
    if (!limit.disabled) limit.focus({preventScroll:true});
    updateEstimate();
  }));
  side.addEventListener("change", syncSide);
  syncSide();
  updateShortcuts();
  kind.form.addEventListener("input", updateEstimate);
  updateEstimate();
  document.addEventListener("btc-order-book", event => {
    latestBook = event.detail;
    updateEstimate();
  });
  marketPanel.addEventListener("click", event => {
    const tab = event.target.closest("button[data-market-view]");
    if (tab) {
      marketPanel.querySelectorAll("[data-market-view]").forEach(item =>
        item.setAttribute("aria-pressed", String(item === tab)));
      marketPanel.querySelectorAll("[data-market-panel]").forEach(panel => {
        panel.hidden = panel.dataset.marketPanel !== tab.dataset.marketView;
      });
      document.dispatchEvent(new Event("terminal-market-panel"));
      return;
    }
    const button = event.target.closest("[data-limit-price]");
    if (!button) return;
    choose("spot");
    side.value = button.dataset.limitSide;
    kind.value = "limit";
    syncSide();
    limit.value = button.dataset.limitPrice;
    toggleLimit();
    updateEstimate();
    (side.value === "buy" ? amountKrw : quantity).focus({ preventScroll: true });
    document.querySelector("#desk-order-title").scrollIntoView({block:"nearest", behavior:"smooth"});
  });

  function filterHistory() {
    const section = document.querySelector("#desk-orders");
    let count = 0;
    section.querySelectorAll("[data-order-status]").forEach(row => {
      row.hidden = history !== "all" && row.dataset.orderStatus !== history;
      if (!row.hidden) count++;
    });
    section.querySelectorAll("button[data-history]").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.history === history)));
    const table = section.querySelector(".table-wrap");
    if (table) table.hidden = count === 0;
    const empty = section.querySelector(".terminal-empty");
    empty.hidden = count > 0;
    empty.textContent = ({pending:"미체결 주문이 없어요.",filled:"체결 내역이 없어요.",all:"아직 접수한 주문이 없어요."})[history];
  }
  desk.addEventListener("click", event => {
    const button = event.target.closest("button[data-history]");
    if (button) {
      history = button.dataset.history;
      filterHistory();
    }
  });
  filterHistory();

  async function refreshState() {
    if (document.hidden || stateBusy) return;
    stateBusy = true;
    const note = document.querySelector("#desk-refresh");
    try {
      const response = await fetch(desk.dataset.pageUrl);
      if (!response.ok) throw new Error("state");
      const documentCopy = new DOMParser().parseFromString(await response.text(), "text/html");
      if (documentCopy.querySelector(".desk")?.dataset.view !== desk.dataset.view) {
        location.replace(desk.dataset.pageUrl); return;
      }
      document.querySelectorAll("[data-refresh]").forEach(section => {
        const next = documentCopy.getElementById(section.id);
        if (next && !section.contains(document.activeElement) && !section.isEqualNode(next)) section.replaceWith(next);
      });
      filterHistory();
      document.dispatchEvent(new Event("studio-refresh"));
      updateShortcuts();
      updateEstimate();
      const setting = documentCopy.querySelector('select[name="fund_action"] option[value="set"]');
      const current = document.querySelector('select[name="fund_action"] option[value="set"]');
      if (setting && current) { current.disabled = setting.disabled; current.textContent = setting.textContent; }
      note.textContent = "갱신 " + time.format(Date.now());
    } catch {
      note.textContent = "주문 상태 갱신 지연";
    } finally {
      stateBusy = false;
    }
  }
  setInterval(refreshState, 5000);
  document.addEventListener("visibilitychange", refreshState);
})();
