(()=>{
const $=id=>document.getElementById(id), money=n=>Math.round(n).toLocaleString()+"원",active=()=>!document.querySelector('[data-screen="arena"]').hidden;
let rows,at,first,player,bot,timer,next="",events=[],busy=false;
let mode="ma",rules,recorded=false;
const standard=$("arenaRules").textContent;
const pct=n=>(n>0?"+":"")+n.toFixed(2)+"%";
const recordKey="duels-"+document.querySelector(".desk").dataset.asset;
function previous(){
 const records=JSON.parse(localStorage.getItem(recordKey)||"[]");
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
 const stats=[["내 수익률",pct((value(player)-1e6)/1e4)],["내 체결",player.count+"건"]];
 if(mode!=="solo")stats.push(["자동 수익률",pct((value(bot)-1e6)/1e4)],["내 자산 차이",money(diff)]);
 for(const [label,v] of stats){const item=document.createElement("div"),b=document.createElement("strong");b.textContent=v;item.textContent=label;item.append(b);$("stats").append(item)}
 if(done&&!recorded&&mode!=="solo"){
   recorded=true;
   const saved=JSON.parse(localStorage.getItem(recordKey)||"[]");
   saved.unshift(date(rows[first])+" ~ "+date(c)+" · "+(mode==="ma"?"이동평균":"지표 전략")+" · "+$("score").textContent);
   localStorage.setItem(recordKey,JSON.stringify(saved.slice(0,10)));previous()
 }
 $("balance").textContent="종가 "+money(c.close)+" · 보유 원화 "+money(player.cash)+" · 수량 "+player.qty.toFixed(8)+" · 예약 "+(next||"없음");
 $("log").textContent=events.slice(0,6).join("  /  ");
 $("buy").disabled=done||!!player.qty;$("sell").disabled=done||!player.qty;$("skip").disabled=!next;
 $("play").disabled=$("step").disabled=done;
 const canvas=$("race"),w=canvas.clientWidth,h=canvas.clientHeight,d=devicePixelRatio;
 canvas.width=w*d;canvas.height=h*d;const g=canvas.getContext("2d");g.scale(d,d);
 const history=rows.slice(Math.max(0,at-69),at+1),lo=Math.min(...history.map(c=>c.low)),hi=Math.max(...history.map(c=>c.high)),dx=(w-70)/history.length;
 const y=p=>h-25-(p-lo)/(hi-lo||1)*(h-55);
 g.font="11px Arial";g.fillStyle="#8692aa";
 for(let i=0;i<=4;i++){let v=lo+(hi-lo)*i/4;g.fillText(money(v),w-68,y(v));g.globalAlpha=.22;g.fillRect(0,y(v),w-70,1);g.globalAlpha=1}
 history.forEach((r,i)=>{g.fillStyle=r.close>=r.open?"#e44152":"#2175e3";g.fillRect((i+.5)*dx,y(r.high),1,Math.max(1,y(r.low)-y(r.high)));g.fillRect((i+.17)*dx,Math.min(y(r.open),y(r.close)),dx*.66,Math.max(1,Math.abs(y(r.open)-y(r.close))))});
 g.fillStyle="#8491aa";g.fillText(date(history[0]),0,h-4);g.fillText(date(c),w-140,h-4)
}
function trade(a,side,p,name,share=1){
 if(side==="매수"&&a.cash){const budget=a.cash*share;a.qty=budget/1.0005/p;a.cash-=budget;a.peak=p;a.cost=p*1.0005}
 else if(side==="매도"&&a.qty){a.cash+=a.qty*p*.9995;a.qty=0}
 else return;
 a.count++;events.unshift(date(rows[at])+" "+name+" "+side+" "+money(p))
}
function pause(){clearInterval(timer);timer=null;$("play").textContent="재생"}
function step(){
 if(!rows||!active()||at>=rows.length-1){pause();return}
 const c=rows[at],p=rows[++at].open;
 trade(player,next,p,"나");next="";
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
 if(!rows)return;pause();next="";events=[];first=+$("start").value;at=first-1;
 mode=$("opponent").value;
 const form=$("algo");
 if(mode==="custom"){
   rules=Object.fromEntries(new FormData(form));
   if(!form.checkValidity()||!(+rules.take||+rules.loss||+rules.trail)){
     mode="ma";$("opponent").value=mode;alert("지표 전략의 매수·매도 조건을 확인해 주세요. 기본 이동평균으로 시작해요.")
   }
 }
 $("arenaRules").textContent=mode==="ma"?standard:mode==="solo"?"100만 원으로 시작해요. 예약 후 하루 진행을 누르면 다음 날 시가에 전액 거래해요. 수수료는 0.05%예요.":
 "일봉 기준 · RSI "+rules.rsi+" 이하 "+(rules.join==="and"?"및":"또는")+" 거래량 "+rules.volume+"배 이상이면 잔고 "+rules.share+"% 매수 · 익절 "+(rules.take||"미사용")+" / 손절 "+(rules.loss||"미사용")+" / 추적 "+(rules.trail||"미사용")+" (단위 %) · 전일 종가로 판정하고 다음 시가에 체결해요. 수수료 0.05%, 각 100만 원으로 시작해요.";
 recorded=false;player={qty:0,cash:1e6,count:0};bot={...player};previous();view()
}
async function init(){
 if(!active()){pause();return}
 if(rows){view();return}if(busy)return;busy=true;
 try{
  const res=await fetch("/desk/chart?market=KRW-"+document.querySelector(".desk").dataset.asset+"&unit=1440");
  const list=(await res.json()).candles;if(!list||list.length<22)throw Error();
  rows=list;rows.forEach((c,i)=>{if(i>=20)$("start").add(new Option(date(c),i))});reset();
 }catch{$("score").textContent="일봉 조회 실패 · 새 대결을 눌러 다시 시도하세요."}finally{busy=false}
}
$("opponent").onchange=reset;$("start").onchange=reset;$("reset").onclick=()=>rows?reset():init();
$("step").onclick=()=>{pause();step()};
$("play").onclick=()=>{if(timer)return pause();if(!rows)return;timer=setInterval(step,+$("speed").value);$("play").textContent="일시정지"};
$("speed").onchange=()=>{if(timer){pause();$("play").click()}};
for(const [id,side] of [["buy","매수"],["sell","매도"],["skip",""]])$(id).onclick=()=>{next=side;view()};
window.addEventListener("resize",view);document.addEventListener("screen-change",init);init()
})();
