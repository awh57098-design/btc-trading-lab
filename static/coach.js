(()=>{
const $=id=>document.getElementById(id), form=$("algo"), keys=["rsi","volume","join","share","take","loss","trail"];
const fields=()=>Object.fromEntries(keys.map(k=>[k,form.elements[k].value]));
let presets=JSON.parse(localStorage.getItem("plans-v1")||"[]");
function list(name=""){
 $("preset").replaceChildren(new Option("저장한 전략 선택",""));
 for(const p of presets)$("preset").add(new Option(p.name,p.name));
 $("preset").value=name; $("forget").disabled=!name;
}
function check(){
 if(!form.reportValidity())return false;
 const f=fields();if(+f.take||+f.loss||+f.trail)return true;
 $("saveNote").textContent="매도 조건을 하나 이상 입력하세요.";return false
}
list();
$("preset").onchange=()=>{
 const p=presets.find(x=>x.name===$("preset").value);$("forget").disabled=!p;
 if(!p)return;
 keys.forEach(k=>form.elements[k].value=p.config[k]);$("planName").value=p.name;$("trial").textContent="";
 $("saveNote").textContent="조건을 불러왔어요. 실시간 주문은 시작 버튼을 눌러야 실행돼요."
};
$("keep").onclick=()=>{
 const name=$("planName").value.trim();
 if(!name){$("saveNote").textContent="전략 이름을 입력하세요.";return}
 if(!check())return;
 if(presets.some(p=>p.name===name)&&!confirm("같은 이름의 전략을 덮어쓸까요?"))return;
 presets=[{name,config:fields()},...presets.filter(p=>p.name!==name)];
 localStorage.setItem("plans-v1",JSON.stringify(presets));list(name);$("saveNote").textContent="전략 저장 완료 · 실시간 주문은 시작하지 않았어요."
};
$("forget").onclick=()=>{
 if(!confirm("이 브라우저에서 저장한 전략을 삭제할까요? 실행 중인 주문은 유지돼요."))return;
 presets=presets.filter(p=>p.name!==$("preset").value);localStorage.setItem("plans-v1",JSON.stringify(presets));list();$("planName").value="";$("saveNote").textContent="저장 목록에서 삭제했어요."
};
$("challenge").onclick=()=>{
 if(!check())return;
 $("opponent").value="custom";$("opponent").dispatchEvent(new Event("change"));location.hash="arena";
};
let chosen,seq=0;
const pct=v=>(v>0?"+":"")+v.toFixed(2)+"%",time=v=>new Date(v).toLocaleString("ko-KR",{timeZone:"Asia/Seoul",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
const out=$("coachResult");
function select(){
 document.querySelectorAll("[data-review]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.review===chosen))
}
async function analyze(id){
 chosen=id;select();const key=++seq;
 out.textContent="비슷한 과거 구간을 찾고 있어요…";
 const row=document.querySelector('[data-review="'+id+'"]');
 const label=id==="0"?"BTC 시세 예시 · 내 거래와 무관":row.querySelector("b").textContent;
 try{
  const r=await fetch("/desk/review/"+id),d=await r.json();if(key!==seq)return;
  if(d.error){out.textContent=d.error;return}
  const n=d.samples.length;
  out.replaceChildren();
  function add(tag,t,cls="",box=out){const el=document.createElement(tag);el.textContent=t;el.className=cls;box.append(el);return el}
  add("h2",label);add("p",time(d.end)+" KST 마감 · RSI "+d.rsi.toFixed(1)+" · 거래량 "+d.ratio.toFixed(2)+"배 · 5분 변화 "+pct(d.momentum));
  const metrics=add("div","","metrics");
  for(const [name,v] of [["유사 구간",n+"개"],["5분 뒤 상승",d.up+" / "+n],["유사 구간 중앙값",pct(d.median)],["전체 구간 중앙값",pct(d.baseline)]])
    add("strong",v,"",add("div",name,"",metrics));
  const msg=(d.ratio>=3?"거래량이 직전 20분 평균의 3배를 넘긴 시점이에요. ":"")+
   (d.rsi>=70?"최근 상승 강도가 높았어요. ":d.rsi<=30?"최근 하락 강도가 높았어요. ":"")+
   "비교 후보 "+d.count+"개 중 가장 비슷한 "+n+"개를 골랐어요. 5분 뒤 등락률의 중앙값은 전체보다 "+Math.abs(d.median-d.baseline).toFixed(2)+"%p "+(d.median>=d.baseline?"높았어요.":"낮았어요.");
  add("div",msg,"insight");
  const grid=add("div","","samples");
  for(const s of d.samples)add("b",pct(s.change),s.change>0?"rise":"fall",add("div",time(s.time),"",grid));
  add("p","각 구간의 시작 시각과 이후 5분간 가격 변화예요. 실제 보유 시간과 다를 수 있어요.")
 }catch{if(key===seq)out.textContent="분석을 불러오지 못했어요. 거래를 다시 선택해 주세요."}
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-review]");if(b)analyze(b.dataset.review)});
function enter(){if(location.hash==="#review"&&!chosen)analyze($("saleList").querySelector("button")?.dataset.review||"0")}
document.addEventListener("studio-refresh",select);window.addEventListener("hashchange",enter);enter();
})();
