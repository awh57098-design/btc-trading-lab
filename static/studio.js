(()=>{
"use strict";
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)], asset=$(".desk").dataset.asset;
const fmt=n=>n.toLocaleString("ko-KR",{maximumFractionDigits:2}), clock=(ms,date=false)=>new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",hourCycle:"h23",...(date?{month:"2-digit",day:"2-digit"}:{hour:"2-digit",minute:"2-digit"})}).format(ms);
const css=k=>getComputedStyle(document.documentElement).getPropertyValue("--"+k);
const graph=$("#graph"), read=$("#readout"), markers=$("#markers");
let unit=1,bars=innerWidth<690?42:82,offset=0,data,orders=[],pointer,focus,seq=0,filter=false;
const fav=new Set((deskStore.getItem("stars")||"").split(",").filter(Boolean));
function theme(dark){
 document.documentElement.classList.toggle("dark",dark);
 $("#theme").textContent=dark?"☀":"☾"; localStorage.skin=dark?"dark":"light"; refreshUI(); draw();profile();
}
$("#theme").onclick=()=>theme(localStorage.skin!=="dark");
let lastPulse=+$("#radar-data").dataset.pulse,lastFill=+$("#desk-orders").dataset.fill,noticeTimer;
function refreshUI(){
 const pulse=+$("#radar-data").dataset.pulse,fill=+$("#desk-orders").dataset.fill;
 if(fill>lastFill||pulse>lastPulse){
  const box=$("#notice"),item=$("#radar-data .review");
  box.hidden=false;box.textContent=fill>lastFill?"새 체결 "+(fill-lastFill)+"건 · 내 주문에서 확인하세요.":"시장 신호 · "+item.firstElementChild.textContent+" "+item.childNodes[1].textContent;
  clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>box.hidden=true,9000)
 }
 lastPulse=pulse;lastFill=fill;
 all("[data-fav]").forEach(b=>{const yes=fav.has(b.dataset.fav);b.textContent=yes?"★":"☆";b.setAttribute("aria-pressed",yes)});
 all("[data-symbol]").forEach(x=>x.hidden=filter&&!fav.has(x.dataset.symbol));
 $("#no-fav").hidden=!filter||fav.size>0;
 for(const canvas of all("[data-spark]")){
  const nums=JSON.parse(canvas.dataset.spark); if(!nums.length) continue;
  const ctx=canvas.getContext("2d"),w=canvas.width,h=canvas.height,min=Math.min(...nums),span=Math.max(...nums)-min;
  const color=css(nums.at(-1)>=nums[0]?"red":"blue");
  ctx.clearRect(0,0,w,h);ctx.beginPath();
  nums.forEach((v,i)=>ctx.lineTo(w*i/Math.max(nums.length-1,1),span?h-6-(h-12)*(v-min)/span:h/2));
  ctx.strokeStyle=color;ctx.lineWidth=3;ctx.stroke();
  const g=ctx.createLinearGradient(0,0,0,h);g.addColorStop(0,color.trim()+"42");g.addColorStop(1,color.trim()+"00");ctx.lineTo(w,h);ctx.lineTo(0,h);ctx.fillStyle=g;ctx.fill();
 }
}
document.addEventListener("studio-refresh",refreshUI);
document.addEventListener("click",e=>{
 const b=e.target.closest("[data-fav]");if(!b)return;
 const m=b.dataset.fav;fav.has(m)?fav.delete(m):fav.add(m);deskStore.setItem("stars",[...fav].join(","));refreshUI()
});
$("#only").onclick=e=>{filter=!filter;e.target.setAttribute("aria-pressed",filter);refreshUI()};
function route(){
 const hash=location.hash.slice(1);
 const key=["portfolio","wallet-funding","desk-wallets","desk-positions"].includes(hash)?"portfolio":["arena","radar","review"].includes(hash)?hash:"trade";
 all("[data-screen]").forEach(x=>x.hidden=x.dataset.screen!==key);
 all("header nav a").forEach(a=>a.classList.toggle("active",a.hash==="#"+key));
 if(["trade","radar","arena","portfolio","review"].includes(hash))scrollTo(0,0);
 else if(hash)document.getElementById(hash)?.scrollIntoView();
 if(key!=="trade")$("#market-chart").classList.remove("big");
 document.dispatchEvent(new Event("screen-change"));draw()
}
window.addEventListener("hashchange",route);
document.addEventListener("btc-order-book",({detail:b})=>{
 if(!b)return;
 for(const [name,rows] of [["ask",all("#asks tr").reverse()],["bid",all("#bids tr")]]){
  const sizes=b.levels.map(l=>l[name+"_size"]);
  rows.forEach((row,i)=>{const x=100*sizes[i]/Math.max(...sizes,1e-8);
  row.style.backgroundImage="linear-gradient(to left,"+css(name==="ask"?"blue":"red").trim()+"1b "+x+"%,transparent "+x+"%)"})
 }
});
function start(c){
 const w=c.clientWidth,h=c.clientHeight,d=devicePixelRatio||1;
 c.width=w*d;c.height=h*d;const g=c.getContext("2d");g.scale(d,d);g.font="11px Arial";g.fillStyle=css("muted");return {g,w,h}
}
function profile(){
 const c=$("#market-volume");if(!data||!c.clientWidth)return;
 const {g,w,h}=start(c),list=data.profile,max=Math.max(...list.map(v=>v.volume)),dy=h/list.length;
 list.forEach((v,i)=>{g.fillStyle=css(v.volume===max?"accent":"tint");g.fillRect(73,i*dy+2,(w-76)*v.volume/max,dy-5);g.fillStyle=css("text");g.fillText(fmt(v.low),0,i*dy+dy*.6);g.fillStyle=v.volume===max?"white":css("text");g.fillText(fmt(v.volume),78,i*dy+dy*.6)})
}
document.addEventListener("terminal-market-panel",profile);
function enrich(rows){
 let fast=rows[0].close,slow=fast,sig=0;
 rows.forEach((c,i)=>{
  fast+=(c.close-fast)*2/13;slow+=(c.close-slow)*2/27;c.macd=fast-slow;sig+=(c.macd-sig)*.2;c.sig=sig;
  if(c.ma20!=null){const d=2*Math.sqrt(rows.slice(i-19,i+1).reduce((a,r)=>a+(r.close-c.ma20)**2,0)/20);c.upper=c.ma20+d;c.lower=c.ma20-d}
 })
}
const on=k=>$('[data-filter="'+k+'"]').checked;
let points=[];
function draw(){
 if(!data||!graph.clientWidth)return;
 const {g,w,h}=start(graph),list=data.candles;
 const right=w-(asset==="BTC"?70:58), top=11, bottom=h-24,extra=["rsi","macd"].filter(on);
 const floor=bottom-73-extra.length*45, end=list.length-offset;
 const rows=list.slice(Math.max(0,end-bars),end),step=right/rows.length,x=i=>step*(i+.5);
 const low=Math.min(...rows.map(c=>Math.min(c.low,on("bb")?c.lower??c.low:c.low)));
 const high=Math.max(...rows.map(c=>Math.max(c.high,on("bb")?c.upper??c.high:c.high)));
 const y=v=>top+6+(high-v)/Math.max(.001,high-low)*(floor-top-12);
 const muted=css("muted"),grid=css("line"),red=css("red"),blue=css("blue"),accent=css("accent");
 function line(x1,y1,x2,y2,color){g.strokeStyle=color;g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke()}
 function path(k,color,fy=y){
  g.strokeStyle=color;g.lineWidth=1.45;g.beginPath();let pen=false;
  rows.forEach((r,i)=>{if(r[k]==null){pen=false;return}g[pen?"lineTo":"moveTo"](x(i),fy(r[k]));pen=true});g.stroke();g.lineWidth=1
 }
 g.fillStyle=muted;
 for(let i=0;i<5;i++){const v=low+(high-low)*i/4;line(0,y(v),right,y(v),grid);g.fillText(fmt(v>10000?Math.round(v):v),right+6,y(v)+4)}
 const times=w<500?3:6;
 for(let i=0;i<times;i++){const j=Math.floor((i+.5)*rows.length/times);line(x(j),top,x(j),bottom,grid);g.textAlign="center";g.fillText(clock(rows[j].end,unit>=60),x(j),h-5)}
 g.textAlign="left";
 const vol=Math.max(1e-10,...rows.map(c=>c.volume)),body=Math.max(1,step*.69);
 line(0,floor+6,right,floor+6,grid);
 rows.forEach((c,i)=>{
  const color=c.close>=c.open?red:blue;line(x(i),y(c.low),x(i),y(c.high),color);
  g.fillStyle=color;g.fillRect(x(i)-body/2,y(Math.max(c.close,c.open)),body,Math.max(1,Math.abs(y(c.open)-y(c.close))));
  g.globalAlpha=c.volume_spike?1:.53;g.fillStyle=c.volume_spike?"#f5ae29":color;
  g.fillRect(x(i)-body/2,floor+70,body,-Math.max(1,c.volume/vol*55));g.globalAlpha=1
 });
 g.save();g.beginPath();g.rect(0,0,right,floor);g.clip();
 if(on("bb")){path("upper","#6695b7");path("lower","#6695b7")}
 if(on("ma5"))path("ma5","#ef9f20");if(on("ma20"))path("ma20","#995ae2");g.restore();
 g.fillStyle=muted;g.fillText("거래량",right+6,floor+28);g.fillText(asset,right+6,floor+43);
 extra.forEach((k,i)=>{
  const mid=floor+96+i*45;line(0,mid,right,mid,grid);g.fillText(k.toUpperCase(),right+6,mid+4);
  if(k==="rsi")path("rsi","#9252e9",v=>mid+(50-v)*.38);
  else{const max=Math.max(.001,...rows.map(c=>Math.max(Math.abs(c.macd),Math.abs(c.sig))));path(k,accent,v=>mid-v/max*18);path("sig","#ed9522",v=>mid-v/max*18)}
 });
 const last=rows.at(-1),cl=last.close>=last.open?red:blue;
 g.setLineDash([3,3]);line(0,y(last.close),right,y(last.close),cl);g.setLineDash([]);
 g.fillStyle=cl;g.fillRect(right,y(last.close)-9,w-right,18);g.fillStyle="white";g.fillText(fmt(last.close),right+3,y(last.close)+4);
 points=[];
 if(on("fills"))for(const order of orders){
  if(order.time<rows[0].end-unit*60000||order.time>last.end+(offset?0:unit*60000+30000))continue;
  const idx=rows.findIndex(r=>r.end>order.time),xx=idx<0?right-10:x(idx),yy=Math.min(floor-6,Math.max(10,y(order.price)));
  points.push({xx,yy,order});g.fillStyle=order.side==="buy"?red:blue;g.strokeStyle=css("card");g.beginPath();g.arc(xx,yy,8,0,Math.PI*2);g.fill();g.stroke();g.fillStyle="white";g.fillText(order.side==="buy"?"B":"S",xx-3.5,yy+4)
 }
 const idx=pointer==null?rows.length-1:Math.max(0,Math.min(rows.length-1,Math.floor(pointer/step))),c=rows[idx];
 if(pointer!=null){g.setLineDash([3,3]);line(x(idx),0,x(idx),bottom,muted)}
 read.textContent=clock(c.end,unit>=60)+" 마감  ·  시 "+fmt(c.open)+"   고 "+fmt(c.high)+"   저 "+fmt(c.low)+"   종 "+fmt(c.close)+"  ·  거래량 "+fmt(c.volume);
}
function showOrder(o){
 $("#why").textContent=(o.mode==="auto"?"자동":o.mode==="margin"?"레버리지":"직접")+" "+(o.side==="buy"?"매수":"매도")+" · "+clock(o.time,true)+" "+clock(o.time)+" · "+fmt(o.price)+"원 · "+o.quantity+" "+asset+" · "+o.reason
}
function describe(){
 const c=data.candles.at(-1),a=data.analysis;
 $("#analysis").textContent=(a.ma_gap_pct==null?"평균선 대기":a.ma_gap_pct>0?"5봉 평균이 20봉 평균 위":"5봉 평균이 20봉 평균 이하")+" · RSI "+(c.rsi?.toFixed(1)??"—")+" · "+(c.volume_spike?"거래량 급증 ":"거래량 ")+(c.volume_ratio?.toFixed(2)??"—")+"배";
 $("#spikes").replaceChildren();
 data.candles.filter(r=>r.volume_spike).slice(-4).forEach(r=>{const b=document.createElement("button");b.textContent=clock(r.end,unit>=60)+" · "+r.volume_ratio.toFixed(1)+"배";b.onclick=()=>{offset=Math.max(0,data.candles.length-data.candles.indexOf(r)-Math.floor(bars/2));pointer=null;draw();read.textContent="급증 시점 "+clock(r.end,true)+" "+clock(r.end)+" · 종가 "+fmt(r.close)+"원 · 거래량 "+fmt(r.volume)};$("#spikes").append(b)});
 $("#volume-summary").textContent="최근 "+data.trade_count+"건 · "+clock(data.profile_at)+" 기준";
 document.dispatchEvent(new CustomEvent("btc-market-trades",{detail:data.recent_trades}))
}
function showMarkers(){
 markers.replaceChildren();
 if(!on("fills"))return;
 orders.filter(o=>o.time>=data.candles[0].end-unit*60000).slice(0,6).forEach(o=>{
  const b=document.createElement("button");b.textContent=(o.mode==="auto"?"자동 ":o.mode==="margin"?"레버리지 ":"직접 ")+(o.side==="buy"?"매수 ":"매도 ")+clock(o.time);
  b.onclick=()=>{const i=data.candles.findIndex(c=>c.end>o.time);offset=i<0?0:Math.max(0,data.candles.length-i-Math.floor(bars/2));draw();showOrder(o)};markers.append(b)
 });
 const why=document.createElement("div");why.id="why";markers.append(why)
}
const base="/desk/chart?market=KRW-"+asset+"&unit=";
async function json(url){const r=await fetch(url);if(!r.ok)throw Error();return r.json()}
async function load(reset=false){
 if(document.hidden&&!reset)return;
 const id=++seq;
 if(reset){offset=0;data=null;markers.replaceChildren();read.textContent="시세 조회 중";start(graph);$("#analysis").textContent="";$("#spikes").replaceChildren()}
 all("[data-unit]").forEach(b=>b.setAttribute("aria-pressed",+b.dataset.unit===unit));
 try{
  const next=await json(base+unit);if(id!==seq)return;
  data=next;enrich(data.candles);describe();draw();profile();showMarkers()
 }catch{if(id===seq)read.textContent=data?"갱신 지연 · 이전 시세 표시 중":"차트 조회 지연 · 잠시 후 재시도합니다"}
}
async function fills(){
 if(document.hidden)return;
 try{const next=(await json("/desk/markers?market=KRW-"+asset)).markers;
 if(next.length===orders.length&&next[0]?.id===orders[0]?.id)return;
 orders=next;if(data){showMarkers();draw()}}catch{markers.textContent="체결 조회 지연"}
}
all("[data-unit]").forEach(b=>b.onclick=()=>{unit=+b.dataset.unit;load(true)});
all("[data-filter]").forEach(el=>el.onchange=()=>{draw();if(data)showMarkers()});
function zoom(n){bars=Math.max(15,Math.min(180,bars+n));offset=Math.min(offset,180-bars);draw()}
$("#minus").onclick=()=>zoom(15);$("#plus").onclick=()=>zoom(-15);
$("#expand").onclick=()=>$("#market-chart").classList.toggle("big");
document.addEventListener("keydown",e=>{if(e.key==="Escape")$("#market-chart").classList.remove("big")});
let drag;
graph.onpointerdown=e=>{drag=[e.clientX,offset];graph.setPointerCapture(e.pointerId)};
graph.onpointerup=graph.onpointercancel=()=>drag=null;
graph.onpointermove=e=>{pointer=e.offsetX;if(drag&&data)offset=Math.max(0,Math.min(data.candles.length-bars,drag[1]+Math.round((e.clientX-drag[0])*bars/graph.clientWidth)));draw()};
graph.onpointerleave=()=>{pointer=null;draw()};
graph.onclick=e=>{const p=points.find(p=>Math.hypot(p.xx-e.offsetX,p.yy-e.offsetY)<13);if(p)showOrder(p.order)};
new ResizeObserver(()=>{draw();profile()}).observe(graph);
theme(localStorage.skin==="dark");route();
const strip=$(".strip");strip.scrollLeft=Math.max(0,$(".ticker.selected").offsetLeft-strip.clientWidth/2);
let stripX=strip.scrollLeft;document.addEventListener("scroll",e=>{if(e.target.id==="strip")stripX=e.target.scrollLeft},true);
document.addEventListener("studio-refresh",()=>$(".strip").scrollLeft=stripX);load(true);fills();setInterval(load,25000);setInterval(fills,8000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden){load();fills()}});
$("#preview").onclick=async()=>{
 const form=$("#algo"),out=$("#trial");if(!form.reportValidity())return;
 const f=Object.fromEntries(new FormData(form));
 if(!(+f.take||+f.loss||+f.trail)){out.textContent="매도 조건을 하나 이상 입력하세요.";return}
 try{
 const rows=(await json(base+1)).candles;let cash=1e6,qty=0,cost=0,peak=0,count=0;
 for(const [i,c] of rows.entries()){
  const next=rows[i+1]?.open;if(!next)break;
  if(!qty){
   if(c.rsi==null||c.volume_ratio==null)continue;
   const a=c.rsi<=+f.rsi,b=c.volume_ratio>=+f.volume;if(!(f.join==="or"?a||b:a&&b))continue;
   const budget=cash*f.share/100;qty=budget/1.0005/next;cash-=budget;cost=budget/qty;peak=next;count++
  }else{
   peak=Math.max(peak,c.close);const pct=(c.close/cost-1)*100;
   if((+f.take&&pct>=+f.take)||(+f.loss&&pct<=-f.loss)||(+f.trail&&(1-c.close/peak)*100>=+f.trail)){
    cash+=qty*next*.9995;qty=0;count++
   }
  }
 }
 out.textContent=rows.length+"개 1분봉 · "+count+"회 체결 · "+((cash+qty*rows.at(-1).close-1e6)/1e4).toFixed(2)+"% (100만 원, 종가 신호·다음 시가 체결 가정, 수수료 포함. 실시간 호가와 달라요.)"
 }catch{out.textContent="시세 조회 지연"}
}
})();
