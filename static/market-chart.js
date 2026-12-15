(() => {
  const section = document.querySelector("#market-chart");
  if (!section) return;

  const candles = document.querySelector("#market-candles");
  const volume = document.querySelector("#market-volume");
  const status = document.querySelector("#market-chart-status");
  const asset = section.dataset.base || "BTC";
  const readout = document.querySelector("#candle-readout");
  const markerList = document.querySelector("#marker-list");
  const markerDetail = document.querySelector("#marker-detail");
  const volumeSummary = document.querySelector("#volume-summary");
  const number = new Intl.NumberFormat("ko-KR");
  const clock = { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Seoul" };
  const time = new Intl.DateTimeFormat("ko-KR", clock);
  const tradeTime = new Intl.DateTimeFormat("ko-KR", { ...clock, second: "2-digit" });
  const colors = { ma5: "#ffbd66", ma20: "#a7a6ff", buy: "#4ce2bd", sell: "#ff8f9e" };
  let data;
  let markers = [];
  let range = 120;
  let dots = [];
  let candlePoints = [];
  let selectedId;
  let selectedVolume;
  const alertBox = document.querySelector("#volume-alert");
  const signalList = document.querySelector("#volume-signals");
  let loading = false;
  const visible = { ma5: true, ma20: true, manual: true, auto: true, margin: true };

  function contextFor(canvas) {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    ctx.font = "12px system-ui";
    return { ctx, width, height };
  }

  function describeTrade(trade) {
    const mode = ({auto:"자동",manual:"직접",margin:"레버리지"})[trade.mode];
    const direction = trade.side === "buy" ? "매수" : "매도";
    return mode + " " + direction;
  }

  function chooseTrade(trade) {
    selectedId = trade.id;
    draw();
    showSelection(trade);
  }

  function showSelection(trade) {
    markerDetail.textContent = [
      describeTrade(trade), tradeTime.format(trade.time) + " 체결",
      number.format(trade.price) + "원", trade.quantity + " " + asset,
      "수수료 " + number.format(trade.fee) + "원",
      ...(trade.signal_time ? ["신호 " + time.format(trade.signal_time)] : []),
      trade.reason,
    ].join(" · ");
  }

  function fillButtons(trades) {
    markerList.replaceChildren(...trades.slice(0, 6).map(trade => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "marker-button " + trade.side;
      button.setAttribute("aria-pressed", String(trade.id === selectedId));
      button.textContent = (({auto:"◆ ",manual:"● ",margin:"▲ "})[trade.mode]) +
        describeTrade(trade) + " " + tradeTime.format(trade.time);
      button.addEventListener("click", () => {
        selectedId = trade.id;
        drawCandles();
        markerList.querySelectorAll("button").forEach(item => {
          item.setAttribute("aria-pressed", String(item === button));
        });
        showSelection(trade);
      });
      return button;
    }));
    const selected = trades.find(trade => trade.id === selectedId);
    if (selected) showSelection(selected);
    else {
      selectedId = undefined;
      markerDetail.textContent = trades.length
        ? "차트 표시나 체결 버튼을 선택하면 체결가와 이유가 나와요."
        : "이 구간에 표시할 내 체결이 없어요.";
    }
  }

  function drawCandles() {
    const { ctx, width, height } = contextFor(candles);
    const left = 77, right = width - 14, top = 22, graphBottom = height - 31;
    const bottom = data.analysis ? graphBottom - 79 : graphBottom;
    const end = data.candles.at(-1).end;
    const rows = data.candles.filter(row => row.end > end - range * 60_000);
    const start = rows[0].end - 60_000;
    const fills = markers.filter(trade => visible[trade.mode] && trade.time >= start && trade.time <= end + 120_000);
    const chartEnd = Math.max(end + 12_000, ...fills.map(trade => trade.time + 12_000));
    const prices = rows.flatMap(row => [row.low, row.high,
      ...(visible.ma5 && row.ma5 !== null ? [row.ma5] : []),
      ...(visible.ma20 && row.ma20 !== null ? [row.ma20] : []),
    ]).concat(fills.map(trade => trade.price));

    const lowest = Math.min(...prices);
    const span = Math.max(Math.max(...prices) - lowest, Math.max(.01, lowest * .000015));
    const y = price => bottom - (price - lowest + span * .07) / (span * 1.14) * (bottom - top);
    const x = stamp => left + (stamp - start) / (chartEnd - start) * (right - left);
    const body = Math.max(1, (x(start + 60_000) - left) * .64);
    ctx.fillStyle = "#93a7c2";
    ctx.strokeStyle = "#243249";
    for (let line = 0; line <= 4; line++) {
      const price = lowest + span * line / 4;
      ctx.beginPath();
      ctx.moveTo(left, y(price));
      ctx.lineTo(right, y(price));
      ctx.stroke();
      ctx.fillText(number.format(Math.round(price * (lowest < 100000 ? 100 : 1)) / (lowest < 100000 ? 100 : 1)), 0, y(price) + 4);
    }

    [0, .25, .5, .75, 1].forEach((part, index) => {
      const stamp = start + (end - start) * part;
      if (width < 470 && index % 2) return;
      ctx.textAlign = index === 0 ? "left" : index === 4 ? "right" : "center";
      ctx.fillText(time.format(stamp), x(stamp), height - 7);
    });

    candlePoints = rows.map(row => {
      const center = x(row.end - 30_000);
      const color = row.close >= row.open ? "#35ab94" : "#d56b7a";
      ctx.strokeStyle = ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(center, y(row.high));
      ctx.lineTo(center, y(row.low));
      ctx.stroke();
      ctx.fillRect(center - body / 2, Math.min(y(row.open), y(row.close)),
        body, Math.max(1, Math.abs(y(row.open) - y(row.close))));
      return { row, x: center };
    });

    if (data.analysis) {
      const maxVolume = Math.max(...rows.map(row => row.volume), .000001);
      const volumeTop = bottom + 14;
      ctx.strokeStyle = "#2b3b50";
      ctx.beginPath();
      ctx.moveTo(left, volumeTop);
      ctx.lineTo(right, volumeTop);
      ctx.stroke();
      ctx.textAlign = "left";
      ctx.fillStyle = "#93a7c2";
      const abbreviated = new Intl.NumberFormat("ko-KR", { notation: "compact", maximumFractionDigits: 2 });
      ctx.fillText(abbreviated.format(maxVolume), 0, volumeTop + 10);
      ctx.fillText(asset, 0, graphBottom - 2);
      for (const row of rows) {
        const center = x(row.end - 30_000);
        const size = Math.max(1, row.volume / maxVolume * (graphBottom - volumeTop - 5));
        ctx.fillStyle = row.volume_spike ? "#ffc76e" : row.close >= row.open ? "#31786c" : "#855363";
        ctx.fillRect(center - body / 2, graphBottom - size, body, size);
        if (row.end === selectedVolume) {
          ctx.strokeStyle = "#ffe0ab";
          ctx.strokeRect(center - body / 2, graphBottom - size, body, size);
          ctx.beginPath();
          ctx.moveTo(center, top);
          ctx.lineTo(center, bottom);
          ctx.stroke();
        }
      }
    }

    for (const key of ["ma5", "ma20"]) {
      if (!visible[key]) continue;
      ctx.strokeStyle = colors[key];
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      let connected = false;
      for (const row of rows) {
        if (row[key] === null) {
          connected = false;
          continue;
        }
        if (connected) ctx.lineTo(x(row.end - 30_000), y(row[key]));
        else ctx.moveTo(x(row.end - 30_000), y(row[key]));
        connected = true;
      }
      ctx.stroke();
    }

    dots = fills.map(trade => {
      const px = x(trade.time), py = y(trade.price);
      const radius = trade.id === selectedId ? 8 : 5;
      ctx.fillStyle = colors[trade.side];
      ctx.strokeStyle = trade.id === selectedId ? "#fff" : "#101a2a";
      ctx.lineWidth = trade.id === selectedId ? 2 : 1.5;
      ctx.beginPath();
      if (trade.mode === "auto") {
        ctx.moveTo(px, py - radius - 1);
        ctx.lineTo(px + radius + 1, py);
        ctx.lineTo(px, py + radius + 1);
        ctx.lineTo(px - radius - 1, py);
        ctx.closePath();
      } else if (trade.mode === "margin") {
        ctx.moveTo(px, py - radius - 1);
        ctx.lineTo(px + radius, py + radius);
        ctx.lineTo(px - radius, py + radius);
        ctx.closePath();
      } else ctx.arc(px, py, radius, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      return { x: px, y: py, trade };
    });
    return fills;
  }

  function drawVolume(rows) {
    if (volume.clientWidth === 0) return;
    const { ctx, width, height } = contextFor(volume);
    const left = 81, right = width - 52;
    const step = (height - 12) / rows.length;
    const maximum = Math.max(...rows.map(row => row.volume), .00000001);
    rows.forEach((row, index) => {
      const y = 6 + index * step;
      const length = (right - left) * row.volume / maximum;
      ctx.fillStyle = row.volume === maximum ? "#ffbd66" : "#4b739d";
      ctx.fillRect(left, y + 2, length, Math.max(1, step - 4));
      ctx.fillStyle = "#93a7c2";
      ctx.fillText(number.format(row.low), 1, y + step / 2 + 4);
      ctx.fillText(row.volume.toFixed(3), Math.min(left + length + 5, right + 5), y + step / 2 + 4);
    });
  }

  function draw() {
    if (!data) return;
    fillButtons(drawCandles());
    drawVolume(data.profile);
  }

  function closestDot(event) {
    const box = candles.getBoundingClientRect();
    const point = { x: event.clientX - box.left, y: event.clientY - box.top };
    let nearest;
    let distance = 12;
    for (const dot of dots) {
      const away = Math.hypot(dot.x - point.x, dot.y - point.y);
      if (away <= distance) {
        nearest = dot;
        distance = away;
      }
    }
    return { point, nearest };
  }

  function readCandle(row) {
    readout.textContent = time.format(row.end) + " 마감 · " +
      [["시가", "open"], ["고가", "high"], ["저가", "low"], ["종가", "close"]]
        .map(([label, key]) => label + " " + number.format(row[key])).join(" · ");
    if (Number.isFinite(row.volume)) {
      readout.textContent += " · 거래량 " + number.format(row.volume) + " " + asset;
      if (row.volume_ratio !== null) readout.textContent += " (" + row.volume_ratio.toFixed(1) + "배)";
    }
  }

  function renderAnalysis() {
    if (!alertBox || !data?.analysis) return;
    const report = data.analysis;
    document.querySelector("#analysis-time").textContent = time.format(report.time) + " 마감 (KST)";
    const gap = report.ma_gap_pct;
    document.querySelector("#analysis-trend").textContent = gap === null ? "데이터 준비 중"
      : Math.abs(gap) < .01 ? "5분·20분 평균이 비슷해요."
      : "5분 평균이 20분 평균보다 " + Math.abs(gap).toFixed(2) + "% " + (gap > 0 ? "높아요." : "낮아요.");
    const rsi = report.rsi;
    document.querySelector("#analysis-rsi").textContent = rsi === null ? "데이터 준비 중"
      : rsi.toFixed(1) + " · " + (rsi >= 70 ? "최근 상승 힘이 강해요." : rsi <= 30 ? "최근 하락 힘이 강해요." : "중간 범위예요.");
    document.querySelector("#analysis-range").textContent =
      number.format(report.low) + " ~ " + number.format(report.high) + "원";

    const latest = data.candles.at(-1);
    const ratio = report.volume_ratio;
    alertBox.classList.toggle("is-spike", latest.volume_spike);
    alertBox.textContent = (latest.volume_spike ? "거래량 급증" : "최근 분봉 거래량") + " · " +
      number.format(report.volume) + " " + asset +
      (ratio === null ? " · 비교 데이터 준비 중" : " · 직전 20분 평균의 " + ratio.toFixed(1) + "배");

    const spikes = data.candles.filter(row => row.volume_spike && row.end > report.time - range * 60_000).slice(-6).reverse();
    const signature = spikes.map(row => row.end).join(",");
    if (signalList.dataset.signature === signature) return;
    signalList.dataset.signature = signature;
    if (!spikes.some(row => row.end === selectedVolume)) selectedVolume = undefined;
    signalList.replaceChildren(...spikes.map(row => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "marker-button volume-signal";
      button.textContent = time.format(row.end) + " · " + row.volume_ratio.toFixed(1) + "배";
      button.setAttribute("aria-pressed", String(row.end === selectedVolume));
      button.addEventListener("click", () => {
        selectedVolume = row.end;
        signalList.querySelectorAll("button").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
        drawCandles();
        readCandle(row);
      });
      return button;
    }));
    if (!spikes.length) signalList.textContent = "선택한 구간에 거래량 급증 신호가 없어요.";
  }

  candles.addEventListener("pointermove", event => {
    if (!candlePoints.length) return;
    const { point, nearest } = closestDot(event);
    candles.classList.toggle("marker-hover", Boolean(nearest));
    const { row } = candlePoints.reduce((best, p) =>
      Math.abs(p.x - point.x) < Math.abs(best.x - point.x) ? p : best
    );
    readCandle(row);
  });
  candles.addEventListener("click", event => {
    const { nearest } = closestDot(event);
    if (nearest) chooseTrade(nearest.trade);
  });

  async function refresh() {
    if (document.hidden || loading) return;
    loading = true;
    try {
      const [response, tradeResponse] = await Promise.all([
        fetch(section.dataset.chartUrl), fetch(section.dataset.markersUrl),
      ]);
      if (!response.ok) throw new Error("차트 조회 실패");
      data = await response.json();
      document.dispatchEvent(new CustomEvent("btc-market-trades", { detail: data.recent_trades || [] }));
      if (tradeResponse.ok) markers = (await tradeResponse.json()).markers;
      renderAnalysis();
      draw();
      const peak = data.profile.reduce((best, row) => row.volume > best.volume ? row : best);
      status.textContent = (section.dataset.base ? "● 직접 · ◆ 자동 · ▲ 레버리지" : "● 직접 · ◆ 자동") + " / 초록 매수 · 분홍 매도" +
        (tradeResponse.ok ? "" : " · 새 체결을 불러오지 못했어요.");
      volumeSummary.textContent = "최근 " + number.format(data.trade_count) + "건 · " +
        time.format(data.profile_at) + " 기준 · 거래량이 가장 많은 가격대 " +
        number.format(peak.low) + "원 이상 " + number.format(peak.high) + "원 미만";
    } catch {
      status.textContent = data ? "새 시세를 불러오지 못해 이전 그래프를 표시 중이에요." : "그래프를 잠시 불러올 수 없어요.";
    } finally {
      loading = false;
    }
  }

  section.querySelectorAll("[data-range]").forEach(button => {
    button.addEventListener("click", () => {
      range = Number(button.dataset.range);
      section.querySelectorAll("[data-range]").forEach(item =>
        item.setAttribute("aria-pressed", String(item === button)));
      renderAnalysis();
      draw();
    });
  });
  section.querySelectorAll("[data-chart-filter]").forEach(input => {
    input.addEventListener("change", () => {
      visible[input.dataset.chartFilter] = input.checked;
      draw();
    });
  });

  const orderButtons = document.querySelectorAll("[data-order-mode]");
  function setOrderMode(mode) {
    orderButtons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.orderMode === mode)));
    document.querySelectorAll("[data-order-panel]").forEach(form => {
      form.hidden = form.dataset.orderPanel !== mode;
    });
  }
  orderButtons.forEach(button => button.addEventListener("click", () => setOrderMode(button.dataset.orderMode)));
  setOrderMode(document.querySelector("[data-last-side]")?.dataset.lastSide || "buy");
  document.querySelectorAll("[data-buy-amount]").forEach(button =>
    button.addEventListener("click", () => {
      document.querySelector("#paper-buy-amount").value = button.dataset.buyAmount;
    }));
  document.querySelector("[data-btc-value]")?.addEventListener("click", event => {
    document.querySelector("#paper-sell-amount").value = event.currentTarget.dataset.btcValue;
  });

  document.addEventListener("terminal-market-panel", () => { if (data) drawVolume(data.profile); });
  new ResizeObserver(() => { if (data) { drawCandles(); drawVolume(data.profile); } }).observe(candles);
  document.addEventListener("visibilitychange", refresh);
  refresh();
  setInterval(refresh, 30000);
  if (section.dataset.base) {
    let markerLoading = false;
    async function refreshMarkers() {
      if (!data || document.hidden || loading || markerLoading) return;
      markerLoading = true;
      try {
        const response = await fetch(section.dataset.markersUrl);
        if (!response.ok) return;
        const next = (await response.json()).markers;
        if (next.length === markers.length && next.every((item, index) => item.id === markers[index].id)) return;
        markers = next;
        draw();
      } catch {
        // The regular chart refresh reports connection failures.
      } finally {
        markerLoading = false;
      }
    }
    setInterval(refreshMarkers, 5000);
  }
})();


