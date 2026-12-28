"use strict";
window.loadTwins=async()=>{const s=await api("twin_snapshot").catch(()=>null);if(!s)return;
$("tw-counts").textContent=Object.entries(s.pipeline.stages).map(([k,v])=>k+" "+v.count).join(" · ")+" I:"+Object.values(s.board.counts).reduce((a,b)=>a+b,0);};
[["contact",v=>({name:v})],["issue",v=>({title:v})],
["note",v=>({page:"notes",type:"text",text:v}),"block_add"],
["dict",v=>({target:"note",raw:v,source:"pasted"}),"dictation_insert",
o=>{$("tw-dict-out").textContent=o.cleaned;}]].forEach(([k,f,a,after])=>{
$("tw-"+k+"-add").addEventListener("click",async()=>{try{
const o=await api("twin_"+(a||k+"_add"),f($("tw-"+k).value));
if(after)after(o);await loadTwins();
}catch(e){setStatus(e.message);}});});
