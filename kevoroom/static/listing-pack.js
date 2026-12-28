"use strict";
// Project pack: textContent only; nothing posts/prices/signs up.
// Form built here (lazy on first More open) so the shell stays
// within budget;
// every field/label/copy matches the former static section.
function lpField(box,id,label,kind,opts){
  const lab=el("label",label); lab.htmlFor=id; box.append(lab);
  const n=document.createElement(kind); n.id=id;
  Object.entries(opts||{}).forEach(([k,v])=>{
    if(k==="options"){v.forEach(([val,text])=>{const o=el("option",text);o.value=val;n.append(o);});}
    else n[k]=v;});
  box.append(n); return n;
}
function buildListingForm(){
  const box=$("lp-form"); if(!box||$("lp-build"))return;
  const intro=el("p","Local only: draft, readiness gaps, valuation ");
  intro.append(el("em","method"));
  intro.append(document.createTextNode(
    " (never a price) and venue fit. Nothing is posted, priced, or signed"+
    " up for here; posting stays your decision."));
  box.append(intro);
  lpField(box,"lp-intent","Intent","select",{options:[
    ["showcase","Showcase"],["co_founder","Find a co-founder"],
    ["handover_note","Handover note"]]});
  lpField(box,"lp-name","Project name","input",
    {type:"text",maxLength:50,autocomplete:"off"});
  lpField(box,"lp-pitch","One-line pitch","input",
    {type:"text",maxLength:80,autocomplete:"off"});
  lpField(box,"lp-desc","Description","textarea",{rows:3});
  lpField(box,"lp-works","What works (one per line)","textarea",{rows:2});
  lpField(box,"lp-notworks","What does not work yet (one per line)",
    "textarea",{rows:2});
  lpField(box,"lp-transfers","What transfers (one per line)","textarea",{rows:2});
  lpField(box,"lp-stack","Stack (one per line)","textarea",{rows:2});
  lpField(box,"lp-handover","Handover notes (one per line)","textarea",{rows:2});
  lpField(box,"lp-shots","Screenshots (one per line)","textarea",{rows:2});
  lpField(box,"lp-demo","Demo link (optional)","input",
    {type:"url",autocomplete:"off",placeholder:"https://"});
  lpField(box,"lp-metric-label","One labelled number (optional): label",
    "input",{type:"text",autocomplete:"off"});
  lpField(box,"lp-metric-value","Value","input",
    {type:"text",autocomplete:"off"});
  lpField(box,"lp-metric-source","Source","select",{options:[
    ["self_reported","Self-reported"],["local_count","Local count"],
    ["provider_verified",
     "Provider-verified (your attribution; unchecked here)"]]});
  lpField(box,"lp-metric-provider","Provider (if provider-verified)",
    "input",{type:"text",autocomplete:"off"});
  lpField(box,"lp-metric-asof","As of (YYYY-MM-DD)","input",{type:"date"});
  lpField(box,"lp-revenue","Monthly revenue (fit/method only)","input",
    {type:"number",min:"0",step:"any"});
  lpField(box,"lp-revmonths","Revenue history (months)","input",
    {type:"number",min:"0",step:"any"});
  lpField(box,"lp-age","Age (months)","input",
    {type:"number",min:"0",step:"any"});
  const row=el("div","","row");
  const build=el("button","Build project pack");
  build.id="lp-build"; build.type="button"; row.append(build);
  const copy=el("button","Copy Markdown pack","secondary");
  copy.id="lp-copy"; copy.type="button"; copy.disabled=true; row.append(copy);
  box.append(row);
  const result=el("div"); result.id="lp-result";
  result.setAttribute("aria-live","polite"); box.append(result);
  lpField(box,"lp-markdown","Markdown pack (draft only)","textarea",
    {rows:10,readOnly:true});
}
function lpLines(id){return $(id).value.split("\n").map(v=>v.trim()).filter(Boolean);}
function lpNum(id){const v=$(id).value.trim();return v===""?undefined:Number(v);}
async function buildListingPack(){
  const gen=generation;
  const spec={intent:$("lp-intent").value,name:$("lp-name").value.trim(),
    pitch:$("lp-pitch").value.trim(),description:$("lp-desc").value.trim(),
    works:lpLines("lp-works"),does_not_work:lpLines("lp-notworks"),
    transfers:lpLines("lp-transfers"),stack:lpLines("lp-stack"),
    handover:lpLines("lp-handover"),screenshots:lpLines("lp-shots"),
    demo_url:$("lp-demo").value.trim()||undefined,
    monthly_revenue:lpNum("lp-revenue"),revenue_months:lpNum("lp-revmonths"),
    age_months:lpNum("lp-age")};
  const ml=$("lp-metric-label").value.trim();
  if(ml){const m={label:ml,value:$("lp-metric-value").value.trim(),
    source:$("lp-metric-source").value,as_of:$("lp-metric-asof").value};
    if(m.source==="provider_verified"){m.provider=$("lp-metric-provider").value.trim();
      if(/revenue|mrr|sales/i.test(ml))spec.revenue_verified=true;}
    spec.metrics=[m];}
  const box=$("lp-result"); box.replaceChildren();
  try{
    const d=await api("listing_draft",{spec});
    if(gen!==generation)return;
    const r=d.readiness||{};
    box.append(el("p",r.ready?"Ready: every honesty check passes.":
      "Still missing: "+(r.missing||[]).join(", ").replaceAll("_"," ")+"."));
    (d.marketplaces||[]).forEach(v=>{
      box.append(el("p",v.venue+" ("+v.source+"): "+
        (v.fits_now?"fits now":"missing "+v.missing.join(", "))+
        " \u00b7 list: "+v.listing_cost+" \u00b7 sale fee: "+v.sale_fee,"meta"));
      (v.caveats||[]).forEach(c=>box.append(el("p","Caveat: "+c+".","meta")));
      (v.warnings||[]).forEach(w=>box.append(el("p","Warning: "+w,"meta")));
    });
    ((d.valuation||{}).methods||[]).forEach(m=>box.append(el("p",
      "Valuation method \u2014 "+m.method+": "+m.basis+
      (m.range?" \u2192 "+m.range[0]+"-"+m.range[1]:" (no range)")+". "+m.note,"meta")));
    (d.screenshot_shot_list||[]).forEach(sh=>box.append(el("p",
      "Shot: "+sh.shot+" ("+sh.size+") \u2014 "+sh.shows,"meta")));
    $("lp-markdown").value=d.markdown||"";
    $("lp-copy").disabled=!d.markdown;
    setStatus("Project pack built locally. Nothing was posted or priced.");
  }catch(e){if(gen!==generation)return;box.append(el("p",e.message));setStatus(e.message);}
}
let lpWired=false;
function wireListingPack(){
  if(lpWired)return; lpWired=true;
  buildListingForm();
  const b=$("lp-build"); if(b)b.addEventListener("click",buildListingPack);
  const c=$("lp-copy"); if(c)c.addEventListener("click",async()=>{
    const gen=generation;
    if(!$("lp-markdown").value)return;
    try{await navigator.clipboard.writeText($("lp-markdown").value);
      if(gen===generation)setStatus("Markdown pack copied.");}
    catch(e){if(gen!==generation)return;$("lp-markdown").select();setStatus("Select and copy the Markdown pack.");}});
}
if(document.readyState==="loading")
  document.addEventListener("DOMContentLoaded",wireListingPack);
else wireListingPack();
