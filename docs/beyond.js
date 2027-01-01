/* Beyond the Horizon: notable U.S. weather board (data/national_watch/latest.json). */
(() => {
  const URL = "https://raw.githubusercontent.com/mrgillus/meyer-stormlab/main/data/national_watch/latest.json";
  const KIND = {tornado:"Tornadoes",severe:"Severe storms",flood:"Flooding",winter:"Winter storm",ice:"Ice",tropical:"Tropical",wind:"Wind",fire:"Fire weather",heat:"Heat",cold:"Cold",other:"Weather"};
  const STATUS = {ongoing:"Happening now",aftermath:"Aftermath",forecast:"Coming up"};
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const $ = id => document.getElementById(id);
  // "How unusual" lines: preview only (?norms=1) until the owner OKs them for the page.
  const NORMS = new URLSearchParams(location.search).has("norms");
  function norms(s){
    if(!NORMS||(!s.norm_records&&!s.norm_judgment))return "";
    let h=`<div class="beyond-norms"><span class="beyond-norms-head">How unusual</span>`;
    if(s.norm_records) h+=`<p>${esc(s.norm_records)} <small>From NWS warning records (event numbers; approximate).</small></p>`;
    if(s.norm_judgment) h+=`<p>${esc(s.norm_judgment)} <small>In Claude's judgment, not a measured statistic.</small></p>`;
    return h+"</div>";
  }
  function ago(iso){const m=Math.round((Date.now()-Date.parse(iso))/60000);if(!isFinite(m))return"";if(m<60)return m+" min ago";const h=Math.floor(m/60);return h<48?h+" h ago":Math.floor(h/24)+" days ago"}
  function stat(n,label,note,hot){return `<div class="beyond-stat${hot?" hot":""}"><strong>${n}</strong><span>${esc(label)}</span>${note?`<small>${esc(note)}</small>`:""}</div>`}
  function render(d){
    const st=d.stats||{}, t=st.reports_today, y=st.reports_yesterday, w=st.warnings_now||{};
    let h="";
    if(t) h+=stat(t.tornado,"Tornado reports today","SPC, since 6 AM CT",t.tornado>0);
    if(y) h+=stat(y.tornado,"Tornado reports yesterday","prior 24-h day",y.tornado>0);
    if(t) h+=stat(t.wind+t.hail,"Wind + hail reports today",`${t.wind} wind · ${t.hail} hail`);
    if(w["Tornado Warning"]!=null) h+=stat(w["Tornado Warning"],"Tornado warnings now","",w["Tornado Warning"]>0);
    if(w["Flash Flood Warning"]!=null) h+=stat(w["Flash Flood Warning"],"Flash flood warnings now","");
    const su=st.states_under||{};
    if(su.tornado_watch) h+=stat(su.tornado_watch,"States under tornado watch","",true);
    if(su.winter) h+=stat(su.winter,"States with winter warnings","blizzard · winter storm · ice");
    if(su.wind) h+=stat(su.wind,"States with wind warnings","");
    if(su.fire) h+=stat(su.fire,"States with red flag warnings","");
    $("beyondStats").innerHTML=h;
    const sits=d.situations||[];
    const stale=(Date.now()-Date.parse(d.generated_at))>3*3600e3;
    let body=`<div class="beyond-head">${esc(d.headline)}</div>`;
    body+= sits.length ? sits.map(s=>`<article class="beyond-card k-${esc(s.kind)}${s.tone==="sober"?" sober":""}">
      <div class="beyond-top"><span class="beyond-pill s-${esc(s.status)}">${esc(STATUS[s.status]||s.status)}</span><span class="beyond-pill">${esc(KIND[s.kind]||s.kind)}</span><span class="beyond-states">${esc((s.states||[]).join(" · "))}</span></div>
      <h3>${esc(s.title)}</h3><p>${esc(s.summary)}</p>${s.next?`<p class="next">Next: ${esc(s.next)}</p>`:""}${norms(s)}</article>`).join("")
      : `<div class="blank-state">${esc(d.quiet_note||"Nothing notable elsewhere right now.")}</div>`;
    const miss=(d.unavailable||[]).length?` · Unavailable this hour: ${esc(d.unavailable.join("; "))}`:"";
    body+=`<div class="beyond-age${stale?" stale":""}">Written ${esc(ago(d.generated_at))}${stale?" (older than usual; the next hourly update is due)":""}${miss}</div>`;
    const so=d.social_unverified;
    if(so&&so.posts&&so.posts.length){
      body+=`<details class="beyond-social"><summary>From the meteorologists <small>${so.posts.length} recent Bluesky posts · unverified</small></summary>
        <p class="beyond-social-note">Public posts from forecasters StormLab follows, shown as written. Commentary, not official warnings or counts.</p>`+
        so.posts.map(p=>`<div class="beyond-post"><div class="beyond-post-head"><b>${esc(p.name)}</b> <span>@${esc(p.handle)} · ${esc(p.time_ct)}</span></div><p>${esc(p.text)}</p><a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">View on Bluesky ↗</a></div>`).join("")+
        `</details>`;
    }
    $("beyondList").innerHTML=body;
    $("beyondStatus").textContent=sits.length?`${sits.length} situation${sits.length>1?"s":""}`:"Quiet nationally";
  }
  async function load(){
    if(!$("beyondList"))return;
    try{const r=await fetch(URL+"?t="+Date.now(),{cache:"no-store",signal:AbortSignal.timeout(20000)});
      if(!r.ok)throw new Error(r.status);render(await r.json());}
    catch(e){$("beyondList").innerHTML=`<div class="blank-state">The national board hasn't been published yet.</div>`;$("beyondStatus").textContent="Awaiting first board";}
  }
  document.addEventListener("DOMContentLoaded",load);
  document.getElementById("refresh")?.addEventListener("click",load);
  setInterval(load,15*60e3);
})();
