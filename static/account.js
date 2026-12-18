(()=>{
 const cfg=document.querySelector("#account-config").dataset;
 const prefs=JSON.parse(cfg.prefs);
 let queue=Promise.resolve();
 window.deskStore={
   getItem(key){
     if(cfg.member==="0")return localStorage.getItem(key);
     if(!(key in prefs))return null;
     return key==="stars"?prefs[key]:JSON.stringify(prefs[key]);
   },
   setItem(key,raw){
     if(cfg.member==="0")return localStorage.setItem(key,raw);
     prefs[key]=key==="stars"?raw:JSON.parse(raw);
     const body=new URLSearchParams({key,value:JSON.stringify(prefs[key]),token:cfg.token});
     queue=queue.then(async()=>{
       const r=await fetch("/desk/preferences",{method:"POST",body,keepalive:true});
       if(!r.ok)throw Error();
     }).catch(()=>alert("계정에 설정을 저장하지 못했어요. 새로고침 후 다시 시도해 주세요."));
   }
 };
 const dialog=document.getElementById("restart-dialog");
 document.addEventListener("click",e=>{
   if(e.target.closest("[data-restart]")){dialog.querySelector("form").reset();dialog.showModal()}
   if(e.target.id==="dismiss")dialog.close();
 });
 window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
})();

document.addEventListener("submit",e=>{
 if(e.target.matches(".exit-position")&&!confirm(e.target.dataset.title+" 포지션을 전부 종료할까요? 최신 시세와 종료 수수료를 반영한 금액이 원화 잔고로 돌아와요."))e.preventDefault();
});
