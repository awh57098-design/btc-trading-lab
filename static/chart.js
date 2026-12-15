const canvas = document.querySelector("#curve");
if (canvas) {
  const chart = JSON.parse(canvas.dataset.chart);
  const context = canvas.getContext("2d");
  const details = document.querySelector("#chart-values");
  const formatter = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
  let selected = null;
  function draw() {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const scale = window.devicePixelRatio || 1;
    canvas.width = w * scale;
    canvas.height = h * scale;
    context.scale(scale, scale);
    const left = 74;
    const width = Math.max(1, w - left - 12);
    const height = h - 48;
    const min = Math.min(chart.initial, ...chart.base, ...chart.real);
    const max = Math.max(chart.initial, ...chart.base, ...chart.real);
    const pad = Math.max((max - min) * .08, chart.initial * .005);
    const low = min - pad;
    const high = max + pad;
    const x = index => left + index * width / (chart.days.length - 1);
    const y = value => 12 + (high - value) * height / (high - low);
    context.font = "12px system-ui";
    context.fillStyle = "#a4b4ca";
    context.strokeStyle = "#26384d";
    context.textAlign = "right";
    for (let row = 0; row <= 4; row++) {
      const value = low + (high - low) * row / 4;
      context.beginPath();
      context.moveTo(left, y(value));
      context.lineTo(w - 12, y(value));
      context.stroke();
      const short = new Intl.NumberFormat("ko-KR", { notation: "compact", maximumFractionDigits: 1 });
      context.fillText(short.format(value), left - 7, y(value) + 4);
    }
    context.textAlign = "left";
    context.fillText(chart.days[0], left, h - 8);
    context.textAlign = "right";
    context.fillText(chart.days.at(-1), w - 12, h - 8);
    for (const [values, color] of [[chart.base, "#70beff"], [chart.real, "#ffbf69"]]) {
      context.strokeStyle = color;
      context.lineWidth = 2;
      context.beginPath();
      values.forEach((value, index) => {
        if (index === 0) context.moveTo(x(index), y(value));
        else context.lineTo(x(index), y(value));
      });
      context.stroke();
      if (selected !== null) {
        context.fillStyle = color;
        context.beginPath();
        context.arc(x(selected), y(values[selected]), 4, 0, 2 * Math.PI);
        context.fill();
      }
    }
    if (selected !== null) {
      details.textContent = chart.days[selected] + " · 기본 " +
        formatter.format(chart.base[selected]) + "원 · 조건 적용 " +
        formatter.format(chart.real[selected]) + "원";
    }
  }
  canvas.addEventListener("pointermove", event => {
    const x = event.clientX - canvas.getBoundingClientRect().left;
    const last = chart.days.length - 1;
    selected = Math.max(0, Math.min(last, Math.round((x - 74) * last / Math.max(1, canvas.clientWidth - 86))));
    draw();
  });
  canvas.addEventListener("pointerleave", () => {
    selected = null;
    details.textContent = "그래프에 마우스를 올리면 날짜별 자산을 볼 수 있어요.";
    draw();
  });
  new ResizeObserver(draw).observe(canvas);
  draw();
}
