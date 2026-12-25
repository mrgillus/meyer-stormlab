/* StormLab day-by-day homepage (owner request 2026-12-25).
 * A vertical list of days for St. Louis. A day is marked as an event only when 2+ of the 4 global models cross
 * an event line (the bold line on the dials); tapping the event opens its dial. Events get a name only after
 * holding 2+ consecutive days of forecasts. During a named event the hourly storm clock shows at the top.
 * Data: data/events/daily.json (scripts/daily_outlook.py). Model counts are model support, not probabilities.
 */
(function () {
  "use strict";
  const URL = "https://raw.githubusercontent.com/mrgillus/meyer-stormlab/main/data/events/daily.json";
  const AI_URL = "https://raw.githubusercontent.com/mrgillus/meyer-stormlab/main/data/event_analysis/latest.json";
  const CT = "America/Chicago";
  const q = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const num = x => typeof x === "number" && Number.isFinite(x);
  const ICON = {thunder:"ϟ", freezing:"◇", snow:"❄", rain:"☂", drizzle:"☂", fog:"≋"};
  const HZ_ICON = {snow:"❄", ice:"◇", rain:"☂", thunder:"ϟ", wind:"〰", cold:"◇", heat:"☀"};
  const state = {data:null, ai:null, open:null, loadedAt:0};

  const todayCT = () => new Intl.DateTimeFormat("en-CA", {timeZone:CT}).format(new Date());
  const dayName = d => new Intl.DateTimeFormat("en-US", {timeZone:"UTC", weekday:"short"}).format(new Date(d+"T12:00:00Z"));
  const dayDate = d => new Intl.DateTimeFormat("en-US", {timeZone:"UTC", month:"short", day:"numeric"}).format(new Date(d+"T12:00:00Z"));
  const longDay = d => new Intl.DateTimeFormat("en-US", {timeZone:"UTC", weekday:"long", month:"short", day:"numeric"}).format(new Date(d+"T12:00:00Z"));
  const stamp = s => new Intl.DateTimeFormat("en-US", {timeZone:CT, weekday:"short", hour:"numeric", minute:"2-digit", timeZoneName:"short"}).format(new Date(s));
  const span = e => e.start_date === e.end_date ? longDay(e.start_date) : longDay(e.start_date)+" – "+longDay(e.end_date);
  const amt = r => !r ? null : r[1] < 0.01 ? null : r[0] === r[1] ? r[1].toFixed(2)+" in" : (r[0] < 0.01 ? "up to " : r[0].toFixed(2)+"–")+r[1].toFixed(2)+" in";
  const of = (ms, n) => ms.length+" of "+n+" model"+(n === 1 ? "" : "s");

  function dayLabel(d, today) {
    if (d === today) return "Today";
    const t = new Date(today+"T12:00:00Z"); t.setUTCDate(t.getUTCDate()+1);
    return d === t.toISOString().slice(0, 10) ? "Tomorrow" : dayName(d);
  }
  function conditionsText(row) {
    const n = row.models_available.length;
    const parts = row.conditions.map(c => c.label+" possible ("+of(c.models, n)+")");
    const snow = amt(row.snow_in), rain = amt(row.precip_in);
    if (snow) parts.push("snow "+snow);
    else if (rain) parts.push("precipitation "+rain);
    const t = parts.join(" · ");
    return t ? t[0].toUpperCase()+t.slice(1) : "Dry in every model";
  }
  function icon(row, ev) {
    if (ev) return HZ_ICON[ev.hazards[0]] || "!";
    const c = row.conditions[0];
    return c ? ICON[c.key] || "·" : "☀";
  }
  function eventTitle(ev) { return ev.name ? ev.name+" · "+ev.label : ev.label; }
  function supportText(ev) {
    return Object.entries(ev.support).map(([d, hz]) =>
      Object.entries(hz).map(([h, s]) => dayName(d)+": "+s.models.length+" of "+s.of+" models past the "+h+" line").join("; ")).join(". ");
  }
  function writeUp(ev) {
    const a = state.ai, e = a?.events?.find(x => x.homepage_event_id === ev.id);
    if (!e) return "";
    const pct = Math.max(0, Math.min(100, Number(e.overall_chance_pct) || 0));
    return '<div class="day-ai"><p class="day-ai-head">StormLab announcement · AI write-up (Claude) · '+esc(stamp(a.generated_at))+'</p>'+
      '<p class="day-ai-headline">'+esc(e.headline)+'</p>'+(e.announcement ? '<p>'+esc(e.announcement)+'</p>' : "")+
      '<p class="day-ai-chance"><b>'+pct+'%</b> chance of '+esc(e.main_weather)+', in Claude\'s judgment, not a measured probability.</p></div>';
  }
  function eventPanel(ev) {
    const dial = window.StormDials ? window.StormDials.html(ev.dial, false) : "";
    const naming = ev.name ? "Named after holding in forecasts for "+ev.streak_days+" days in a row." :
      "Unnamed: an event gets a name after it holds in forecasts 2 days in a row ("+ev.streak_days+" so far).";
    return '<div class="day-event-panel"><p class="day-event-meta"><b>'+esc(eventTitle(ev))+'</b> · '+esc(span(ev))+'</p>'+
      '<p class="day-event-meta">'+esc(supportText(ev))+'. '+esc(naming)+'</p>'+writeUp(ev)+dial+'</div>';
  }
  function row(r, today, events) {
    const ev = r.event_id ? events[r.event_id] : null;
    const hi = num(r.high_f) ? r.high_f+"°" : "—", lo = num(r.low_f) ? r.low_f+"°" : "—";
    const open = ev && state.open === r.event_id;
    const badge = ev ? '<button type="button" class="day-event-badge'+(ev.name ? " named" : "")+'" data-event="'+esc(ev.id)+'" aria-expanded="'+open+'">'+
      esc(eventTitle(ev))+' <span aria-hidden="true">'+(open ? "▴" : "▾")+'</span></button>' : "";
    const first = ev && ev.start_date === r.date;
    return '<li class="day-row'+(ev ? " is-event" : "")+(r.date === today ? " is-today" : "")+'">'+
      '<div class="day-when"><b>'+esc(dayLabel(r.date, today))+'</b><span>'+esc(dayDate(r.date))+'</span></div>'+
      '<div class="day-icon" aria-hidden="true">'+esc(icon(r, ev))+'</div>'+
      '<div class="day-temps"><b>'+hi+'</b><span>'+lo+'</span></div>'+
      '<div class="day-text">'+esc(conditionsText(r))+(badge ? '<div>'+badge+'</div>' : "")+'</div>'+
      (open && first ? '<div class="day-panel-wrap">'+eventPanel(ev)+'</div>' : "")+'</li>';
  }
  function render() {
    const box = q("dailyList"), d = state.data;
    if (!box) return;
    if (!d || !d.days?.length) { box.innerHTML = '<div class="blank-state">The day-by-day forecast is not available right now.</div>'; return; }
    const today = todayCT();
    const events = Object.fromEntries((d.events || []).map(e => [e.id, e]));
    const current = (d.events || []).find(e => e.current && e.name && e.dial?.clock);
    const nowBox = q("dailyNow");
    if (nowBox) {
      nowBox.hidden = !current;
      nowBox.innerHTML = current ? '<div class="story-heading"><div><span class="eyebrow">HAPPENING NOW</span><h2>'+esc(current.name)+'</h2></div>'+
        '<span class="outline-tag">'+esc(current.label)+'</span></div><p class="event-intro">'+esc(span(current))+'. Hour by hour at St. Louis, one ring per model.</p>'+writeUp(current)+
        (window.StormDials ? window.StormDials.html(current.dial, true) : "") : "";
    }
    const rows = d.days.filter(r => r.date >= today);
    box.innerHTML = '<ol class="day-list">'+rows.map(r => row(r, today, events)).join("")+'</ol>';
    const n = (d.events || []).length;
    const st = q("dailyStatus");
    if (st) st.textContent = n ? n+" event"+(n === 1 ? "" : "s")+" ahead" : "No events ahead";
    const src = q("dailySource");
    if (src) src.textContent = "Forecast pulled "+stamp(d.source_latest_capture)+". St. Louis highs and lows are the middle of the four global models (GFS, ECMWF, GEM, ICON). "+
      "Model counts are model support, not probabilities. An event needs at least "+d.min_models+" models past an event line: 2 in snow, 3 h ice, 1.25 in rain, thunder, 45 mph gusts, a low of 10°F or colder, or a high of 100°F or hotter.";
  }
  async function load() {
    try {
      const res = await fetch(URL+"?t="+Date.now(), {cache:"no-store", signal:AbortSignal.timeout(20000)});
      const d = res.ok ? await res.json() : null;
      state.data = d?.schema === 1 && Array.isArray(d.days) ? d : null;
    } catch (e) { state.data = null; }
    try {
      const res = await fetch(AI_URL+"?t="+Date.now(), {cache:"no-store", signal:AbortSignal.timeout(20000)});
      state.ai = res.ok ? await res.json() : null;
    } catch (e) { state.ai = null; }  // the write-up is optional; the day list never waits on it
    state.loadedAt = Date.now();
    render();
  }
  document.addEventListener("click", e => {
    const b = e.target.closest?.(".day-event-badge"); if (!b) return;
    state.open = state.open === b.dataset.event ? null : b.dataset.event;
    render();
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now()-state.loadedAt > 10*60000) load(); });
  q("refresh")?.addEventListener("click", load);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", load); else load();
})();
