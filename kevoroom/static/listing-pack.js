"use strict";
// Project pack: textContent only; nothing posts/prices/signs up.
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
document.addEventListener("DOMContentLoaded",()=>{
  const b=$("lp-build"); if(b)b.addEventListener("click",buildListingPack);
  const c=$("lp-copy"); if(c)c.addEventListener("click",async()=>{
    if(!$("lp-markdown").value)return;
    try{await navigator.clipboard.writeText($("lp-markdown").value);
      setStatus("Markdown pack copied.");}
    catch(e){$("lp-markdown").select();setStatus("Select and copy the Markdown pack.");}});
});
