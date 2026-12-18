(()=>{
const $=id=>document.getElementById(id), money=n=>n.toLocaleString("ko-KR",{maximumFractionDigits:2})+"원",active=()=>!document.querySelector('[data-screen="arena"]').hidden;
let rows,at,first,player,bot,timer,next="",events=[],busy=false;
let mode="solo",rules,recorded=false,capital=1e6,share=1,markers=[];
const asset=document.querySelector(".desk").dataset.asset;
const pct=n=>(n>0?"+":"")+n.toFixed(2)+"%";
const recordKey="duels-"+document.querySelector(".desk").dataset.asset;
function previous(){
 const records=JSON.parse(deskStore.getItem(recordKey)||"[]");
 $("past").replaceChildren();
 for(const text of records){const node=document.createElement("p");node.textContent=text;$("past").append(node)}
 if(!records.length)$("past").textContent="마지막 날까지 진행하면 기록이 저장돼요."
}
function date(r){return new Date(r.end-86400000).toISOString().slice(0,10)}
function view(){
 if(!rows||!active())return;
 const c=rows[at],done=at===rows.length-1;
 const value=a=>a.cash+a.qty*c.close,diff=value(player)-value(bot);
 $("score").textContent=date(c)+" · 나 "+money(value(player))+" / 자동 "+money(value(bot))+(done?" · "+(diff>0?"내가 이겼어요":diff<0?"자동매매 승리":"무승부"):"");
 if(mode==="solo")$("score").textContent=date(c)+" · 혼자 연습 · "+money(value(player))+(done?" · 종료":"");
 $("stats").replaceChildren();
 const stats=[["내 수익률",pct((value(player)/capital-1)*100)],["내 체결",player.count+"건"]];
 if(mode!=="solo")stats.push(["자동 수익률",pct((value(bot)/capital-1)*100)],["내 자산 차이",money(diff)]);
 for(const [label,v] of stats){const item=document.createElement("div"),b=document.createElement("strong");b.textContent=v;item.textContent=label;item.append(b);$("stats").append(item)}
 if(done&&!recorded&&mode!=="solo"){
   recorded=true;
   const saved=JSON.parse(deskStore.getItem(recordKey)||"[]");
   saved.unshift(date(rows[first])+" ~ "+date(c)+" · "+(mode==="ma"?"이동평균":"지표 전략")+" · "+$("score").textContent);
   deskStore.setItem(recordKey,JSON.stringify(saved.slice(0,10)));previous()
 }
 $("balance").replaceChildren();
 for(const [key,v] of [["종가",money(c.close)],["보유 원화",money(player.cash)],[asset+" 수량",player.qty.toFixed(8)]]){
   const row=document.createElement("div"),b=document.createElement("b");
   row.textContent=key;b.textContent=v;row.append(b);$("balance").append(row);
 }
 $("log").replaceChildren();
 for(const line of events.slice(0,8)){const item=document.createElement("div");item.textContent=line;$("log").append(item)}
 if(!events.length)$("log").textContent="매매하면 체결일과 가격이 여기에 표시돼요.";
 const queued=!!next;
 $("buy").disabled=done||queued||player.cash<=0;
 $("sell").disabled=done||queued||player.qty<=0;
 $("skip").hidden=!queued;
 $("reserve").disabled=done||queued;
 $("play").disabled=$("step").disabled=done;
 for(const button of shares){
   button.disabled=done||queued;
   button.setAttribute("aria-pressed",String(+button.dataset.replayShare===share*100));
 }
 $("replay-amount").textContent=done?"연습 종료":(player.cash?"매수 "+money(player.cash*share):"")+
  (player.qty?(player.cash?" · ":"")+"매도 "+(player.qty*share).toFixed(8)+" "+asset:"");
 const reserve=$("reserve").checked;
 $("buy").textContent=reserve?"매수 예약":"매수";
 $("sell").textContent=reserve?"매도 예약":"매도";
 $("replay-hint").textContent=done?"마지막 날이에요. 처음부터 다시 연습할 수 있어요.":
  queued?next.side+" "+next.share*100+"% 예약 중 · 하루 진행을 누르면 체결돼요.":
  date(rows[at+1])+" 시가에 "+(reserve?"체결을 예약해요.":"체결하고 하루 진행해요.")+
   (!player.qty?" 매수하면 매도도 가능해요.":"");
 const canvas=$("race"),w=canvas.clientWidth,h=canvas.clientHeight,d=devicePixelRatio;
 canvas.width=w*d;canvas.height=h*d;const g=canvas.getContext("2d");g.scale(d,d);
 const history=rows.slice(Math.max(0,at-69),at+1),lo=Math.min(...history.map(c=>c.low)),hi=Math.max(...history.map(c=>c.high)),dx=(w-70)/history.length;
 const y=p=>h-25-(p-lo)/(hi-lo||1)*(h-55);
 g.font="11px Arial";g.fillStyle="#8692aa";
 for(let i=0;i<=4;i++){let v=lo+(hi-lo)*i/4;g.fillText(money(v),w-68,y(v));g.globalAlpha=.22;g.fillRect(0,y(v),w-70,1);g.globalAlpha=1}
 history.forEach((r,i)=>{g.fillStyle=r.close>=r.open?"#e44152":"#2175e3";g.fillRect((i+.5)*dx,y(r.high),1,Math.max(1,y(r.low)-y(r.high)));g.fillRect((i+.17)*dx,Math.min(y(r.open),y(r.close)),dx*.66,Math.max(1,Math.abs(y(r.open)-y(r.close))))});
 for(const m of markers){
   const i=m.at-(at-history.length+1);
   if(i<0)continue;
   const buy=m.side==="매수",x=(i+.5)*dx,cy=buy?y(history[i].low)+10:y(history[i].high)-10;
   g.fillStyle=buy?"#dc3545":"#2063dd";g.beginPath();g.arc(x,cy,7,0,Math.PI*2);g.fill();
   g.fillStyle="#fff";g.fillText(buy?"B":"S",x-3.5,cy+4);
 }
 g.fillStyle="#8491aa";g.fillText(date(history[0]),0,h-4);g.fillText(date(c),w-140,h-4)
}
function trade(a,side,p,name,share=1){
 let amount;
 if(side==="매수"&&a.cash){
   amount=a.cash*share;
   a.qty+=amount/1.0005/p;a.cash-=amount;a.peak=p;a.cost=p*1.0005;
 }else if(side==="매도"&&a.qty){
   const sold=a.qty*share;amount=sold*p*.9995;a.cash+=amount;a.qty-=sold;
 }else return;
 if(a===player)markers.push({at,side});
 a.count++;events.unshift(date(rows[at])+" · "+name+" "+side+" · 단가 "+money(p)+" · "+(side==="매수"?"결제 ":"수령 ")+money(amount));
}
function pause(){clearInterval(timer);timer=null;$("play").textContent="재생"}
function step(){
 if(!rows||!active()||at>=rows.length-1){pause();return}
 const c=rows[at],p=rows[++at].open;
 if(next)trade(player,next.side,p,"나",next.share);next="";
 if(mode==="custom"){
  if(!bot.qty&&c.rsi!=null&&c.volume_ratio!=null){
   const test1=c.rsi<=+rules.rsi,test2=c.volume_ratio>=+rules.volume;
   if(rules.join==="and"?test1&&test2:test1||test2)trade(bot,"매수",p,"자동(지표)",+rules.share/100)
  }else if(bot.qty){
   bot.peak=Math.max(bot.peak,c.close);
   const v=(c.close/bot.cost-1)*100;
   const trigger=+rules.take&&v>=+rules.take?"익절":+rules.loss&&v<=-rules.loss?"손절":+rules.trail&&(1-c.close/bot.peak)*100>=+rules.trail?"추적 손절":"";
   if(trigger)trade(bot,"매도",p,"자동("+trigger+")")
  }
 }
 if(mode==="ma"&&c.ma20&&c.ma5)trade(bot,c.ma5>c.ma20?"매수":c.ma5<c.ma20?"매도":"",p,"자동");
 if(at===rows.length-1)pause();view()
}
function reset(){
 if(!rows)return;pause();next="";events=[];markers=[];share=1;$("reserve").checked=false;capital=+$("seed").value;first=+$("start").value;at=first-1;
 mode=$("opponent").value;
 const form=$("algo");
 if(mode==="custom"){
   rules=Object.fromEntries(new FormData(form));
   if(!form.checkValidity()||!(+rules.take||+rules.loss||+rules.trail)){
     mode="ma";$("opponent").value=mode;alert("지표 전략의 매수·매도 조건을 확인해 주세요. 기본 이동평균으로 시작해요.")
   }
 }
 $("arenaRules").textContent=mode==="ma"?"자동매매는 전날 5일선이 20일선 위면 매수하고 아래면 매도해요. 수수료 0.05%.":
 mode==="solo"?"전략 없이 바로 시작하세요. 매매 비율은 보유 원화 또는 코인 수량 기준이에요. 수수료 0.05% 포함.":
 "일봉 기준 · RSI "+rules.rsi+" 이하 "+(rules.join==="and"?"및":"또는")+" 거래량 "+rules.volume+"배 이상이면 잔고 "+rules.share+"% 매수 · 익절 "+(rules.take||"미사용")+" / 손절 "+(rules.loss||"미사용")+" / 추적 "+(rules.trail||"미사용")+" (단위 %) · 전일 종가로 판정하고 다음 시가에 체결해요. 수수료 0.05%.";
 recorded=false;player={qty:0,cash:capital,count:0};bot={...player};previous();view()
}
async function init(){
 if(!active()){pause();return}
 if(rows){view();return}if(busy)return;busy=true;
 try{
  const res=await fetch("/desk/chart?market=KRW-"+document.querySelector(".desk").dataset.asset+"&unit=1440");
  const list=(await res.json()).candles;if(!list||list.length<22)throw Error();
  rows=list;$("reset").textContent="처음부터";$("start").replaceChildren();rows.forEach((c,i)=>{if(i>=20)$("start").add(new Option(date(c),i))});reset();
 }catch{$("score").textContent="일봉을 받지 못했어요. 다시 시도를 눌러 주세요.";$("reset").textContent="다시 시도"}finally{busy=false}
}
const shares=[...document.querySelectorAll("[data-replay-share]")];
for(const el of [...shares,$("step"),$("play"),$("buy"),$("sell"),$("reserve")])el.disabled=true;
for(const button of shares)button.onclick=()=>{pause();share=+button.dataset.replayShare/100;view()};
$("reserve").onchange=()=>{pause();view()};
for(const id of ["opponent","start","seed"]){
 const el=$(id);
 el.addEventListener("focus",pause);
 el.onchange=()=>{
  if(active()&&rows&&(at>=first||next)&&!confirm("설정을 바꾸면 현재 연습을 처음부터 다시 시작해요. 계속할까요?")){
    el.value={opponent:mode,start:first,seed:capital}[id];return;
  }
  reset()
 };
}
$("reset").onclick=()=>rows?reset():init();
$("step").onclick=()=>{pause();step()};
$("play").onclick=()=>{if(timer)return pause();if(!rows)return;timer=setInterval(step,+$("speed").value);$("play").textContent="일시정지"};
$("speed").onchange=()=>{if(timer){pause();$("play").click()}};
for(const [id,side] of [["buy","매수"],["sell","매도"],["skip",""]])$(id).onclick=()=>{
 if(!rows||at>=rows.length-1)return;
 pause();next=side?{side,share}:null;
 if(next&&!$("reserve").checked)step();else view()
};
window.addEventListener("resize",view);document.addEventListener("screen-change",init);init()
})();
