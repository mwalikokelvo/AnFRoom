"use strict";
window.loadTwins=async()=>{const s=await api("twin_counts").catch(()=>null);if(!s)return;
$("tw-counts").textContent=Object.entries(s.stages).map(([k,v])=>k+" "+v).join(" · ")+" C:"+s.contacts+" I:"+s.issues+" N:"+s.notes+" F:"+s.flows;};
[["contact",v=>({name:v})],["issue",v=>({title:v})],
["note",v=>({page:"notes",type:"text",text:v}),"block_add"],
["dict",v=>({target:"note",raw:v,source:"pasted"}),"dictation_insert",
o=>{$("tw-dict-out").textContent=o.cleaned;}]].forEach(([k,f,a,after])=>{
$("tw-"+k+"-add").addEventListener("click",async()=>{try{
const o=await api("twin_"+(a||k+"_add"),f($("tw-"+k).value));
if(after)after(o);await loadTwins();
}catch(e){setStatus(e.message);}});});
