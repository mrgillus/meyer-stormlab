/* StormLab event dials (owner 2026-12-15).
 * In progress: storm clock — St. Louis hour by hour, one ring per model, colour = what is falling.
 * Ahead: model target — each model owns a slice, hazards fill outward to the bold event line;
 *        a slider steps through every stored forecast capture up to the latest, dashed = the capture before.
 * Raw deterministic model output from data/events/dials.json. Model forecasts, not probabilities.
 */
(function () {
  "use strict";
  const CT = "America/Chicago";
  const MODELS = ["GFS", "ECMWF", "GEM", "ICON"], SR = ["HRRR", "RRFS"];
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const num = x => typeof x === "number" && Number.isFinite(x);
  const TAU = 2 * Math.PI;
  const HZ = [
    {k:"snow", n:"Snow", f:"snow_in", c:"#eef6ff", fmt:v=>v.toFixed(1)+" in", x:v=>v/2},
    {k:"ice", n:"Ice", f:"ice_hours", c:"#c8a6ff", fmt:v=>v+" h", x:v=>v/3},
    {k:"rain", n:"Heavy rain", f:"precip_in", c:"#5fd3a0", fmt:v=>v.toFixed(2)+" in", x:v=>v/1.25},
    {k:"thunder", n:"Thunder", f:"thunder_hours", c:"#ff8a6b", fmt:v=>v+" h", x:v=>v/1},
    {k:"wind", n:"Wind", f:"gust_mph", c:"#f1c27e", fmt:v=>Math.round(v)+" mph", x:v=>v/45},
    {k:"cold", n:"Cold", f:"low_f", c:"#5ab8ff", fmt:v=>Math.round(v)+"°F low", x:v=>Math.max(0,50-v)/40},
    {k:"heat", n:"Heat", f:"high_f", c:"#ff6b8a", fmt:v=>Math.round(v)+"°F high", x:v=>Math.max(0,v-60)/40}];
  const KIND_HZ = {snow:"snow", light_snow:"snow", ice:"ice", freeze:"ice", precipitation:"rain",
    thunderstorm:"thunder", wind:"wind", cold:"cold", cold_stress:"cold", heat:"heat", heat_stress:"heat"};
  const TYPE_C = {snow:"#eef6ff", mix:"#c8a6ff", rain:"#5fd3a0", thun:"#ff8a6b"};
  const TYPE_N = {snow:"Snow", mix:"Mix or ice", rain:"Rain or drizzle", thun:"Thunder"};
  const ptype = c => !num(c) ? null : c >= 95 ? "thun" : [56,57,66,67].includes(c) ? "mix" :
    (c >= 71 && c <= 77) || c === 85 || c === 86 ? "snow" : (c >= 51 && c <= 65) || (c >= 80 && c <= 82) ? "rain" : null;
  const P = (cx, cy, r, a) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
  const f1 = v => v.toFixed(1);
  function arc(cx, cy, r0, r1, a0, a1) {
    const [x0,y0]=P(cx,cy,r1,a0),[x1,y1]=P(cx,cy,r1,a1),[x2,y2]=P(cx,cy,r0,a1),[x3,y3]=P(cx,cy,r0,a0),lg=a1-a0>Math.PI?1:0;
    return `M${f1(x0)},${f1(y0)}A${f1(r1)},${f1(r1)} 0 ${lg} 1 ${f1(x1)},${f1(y1)}L${f1(x2)},${f1(y2)}A${f1(r0)},${f1(r0)} 0 ${lg} 0 ${f1(x3)},${f1(y3)}Z`;
  }
  function line(cx, cy, r, a0, a1) {
    const [x0,y0]=P(cx,cy,r,a0),[x1,y1]=P(cx,cy,r,a1);
    return `M${f1(x0)},${f1(y0)}A${f1(r)},${f1(r)} 0 0 1 ${f1(x1)},${f1(y1)}`;
  }
  const stamp = s => new Intl.DateTimeFormat("en-US",{timeZone:CT,weekday:"short",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(new Date(s));
  const hourLabel = h => { h%=24; return h===0?"12 AM":h<12?h+" AM":h===12?"12 PM":(h-12)+" PM"; };
  const dayShort = d => new Intl.DateTimeFormat("en-US",{timeZone:"UTC",weekday:"short"}).format(new Date(d+"T12:00:00Z"));
  function nowKey() {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:CT,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",hourCycle:"h23"}).formatToParts(new Date()).map(x=>[x.type,x.value]));
    return {day:`${p.year}-${p.month}-${p.day}`, hour:+p.hour};
  }

  /* ---------- model target ---------- */
  const norm = (m, z) => m && num(m[z.f]) ? Math.min(1.5, Math.max(0, z.x(m[z.f]))) : null;
  function hazards(ev) {
    const peak = z => Math.max(0, ...ev.runs.flatMap(r => MODELS.map(m => norm(r.models[m], z) ?? 0)));
    const want = new Set((ev.kinds || []).map(k => KIND_HZ[k]).filter(Boolean));
    let list = HZ.filter(z => peak(z) >= 0.3 || want.has(z.k));
    if (!list.length) list = [HZ[0]];
    return list.sort((a, b) => peak(b) - peak(a)).slice(0, 4).sort((a, b) => HZ.indexOf(a) - HZ.indexOf(b));
  }
  function targetSVG(ev, ri) {
    const run = ev.runs[ri], prev = ev.runs[ri - 1], hz = hazards(ev);
    const W = 340, cx = 170, cy = 170, band = 24, R = 170 - band - 10, Ri = R * 0.24;
    const rr = v => Ri + (R - Ri) * Math.min(v, 1.5) / 1.5;
    let g = "";
    [0.5, 1, 1.5].forEach(f => g += `<circle cx="${cx}" cy="${cy}" r="${f1(rr(f))}" fill="none" stroke="${f===1?"#dcebf5":"#2b4558"}" stroke-width="${f===1?1.8:1}"/>`);
    const span = TAU / MODELS.length, pad = 0.06;
    MODELS.forEach((m, j) => {
      const a0 = j*span - span/2 + pad, a1 = (j+1)*span - span/2 - pad, w = (a1 - a0) / hz.length, mv = run.models[m];
      g += `<path d="${arc(cx,cy,R+6,R+band,a0,a1)}" fill="#1b3142"/>`;
      const mid = (a0+a1)/2, low = Math.cos(mid) < -0.2, lr = R + 6 + band/2 + (low ? -4 : 4), id = "dl"+esc(ev.group_id).replace(/\W/g,"")+j;
      const [sx,sy] = P(cx,cy,lr,low?a1:a0), [ex,ey] = P(cx,cy,lr,low?a0:a1);
      g += `<path id="${id}" d="M${f1(sx)},${f1(sy)}A${f1(lr)},${f1(lr)} 0 0 ${low?0:1} ${f1(ex)},${f1(ey)}" fill="none"/>`+
        `<text class="wx-dial-band"><textPath href="#${id}" startOffset="50%" text-anchor="middle">${esc(m)}${mv?"":" · no data"}</textPath></text>`;
      hz.forEach((z, q) => {
        const b0 = a0 + q*w + w*0.08, b1 = a0 + (q+1)*w - w*0.08, v = norm(mv, z), pv = prev ? norm(prev.models[m], z) : null;
        const tip = `${m} ${z.n}: ${mv && num(mv[z.f]) ? z.fmt(mv[z.f]) : "no data"}`;
        if (v === null) g += `<path d="${line(cx,cy,Ri+3,b0,b1)}" stroke="#4a6375" stroke-width="2" stroke-dasharray="2 3" fill="none"><title>${esc(tip)}</title></path>`;
        else if (v > 0.01) g += `<path d="${arc(cx,cy,Ri,rr(v),b0,b1)}" fill="${z.c}" fill-opacity="${v>=1?0.95:0.42}"><title>${esc(tip)}</title></path>`;
        else g += `<path d="${line(cx,cy,Ri+2,b0,b1)}" stroke="${z.c}" stroke-width="2" fill="none" opacity=".45"><title>${esc(tip)}</title></path>`;
        if (pv !== null && v !== null && Math.abs(pv - v) > 0.02) g += `<path d="${line(cx,cy,rr(Math.max(pv,0.02)),b0,b1)}" stroke="#c9d6e0" stroke-width="1.6" stroke-dasharray="4 3" fill="none"/>`;
      });
    });
    const have = MODELS.filter(m => run.models[m]), past = have.filter(m => hz.some(z => (norm(run.models[m], z) ?? 0) >= 1));
    g += `<circle cx="${cx}" cy="${cy}" r="${f1(Ri)}" fill="#0d1e2b" stroke="#2b4558"/>`+
      `<text x="${cx}" y="${cy+2}" text-anchor="middle" class="wx-dial-big">${past.length} of ${have.length}</text>`+
      `<text x="${cx}" y="${cy+17}" text-anchor="middle" class="wx-dial-small">past a line</text>`;
    const [lx, ly] = P(cx, cy, rr(1) + 6, Math.PI * 1.25);
    g += `<text x="${f1(lx)}" y="${f1(ly+8)}" text-anchor="end" class="wx-dial-small">event line</text>`;
    return `<svg viewBox="0 0 ${W} ${W}" role="img" aria-label="Model target for ${esc(ev.name)}">${g}</svg>`;
  }
  function targetTable(ev, ri) {
    const run = ev.runs[ri], hz = hazards(ev);
    return '<table class="wx-dial-table"><thead><tr><th>Model</th>'+hz.map(z=>`<th class="n">${esc(z.n)}</th>`).join("")+'</tr></thead><tbody>'+
      MODELS.map(m => { const v = run.models[m];
        return `<tr><td>${m}</td>`+hz.map(z => { const n = norm(v, z);
          return `<td class="n${n!==null&&n>=1?" past":""}">${v&&num(v[z.f])?esc(z.fmt(v[z.f])):"no data"}</td>`; }).join("")+"</tr>"; }).join("")+
      "</tbody></table>";
  }
  function runLabel(ev, ri) {
    return `Forecast pull ${ri+1} of ${ev.runs.length} · ${stamp(ev.runs[ri].captured_at)}${ri===ev.runs.length-1?" · latest":""}`;
  }
  function target(ev) {
    if (!ev?.runs?.length) return "";
    const ri = ev.runs.length - 1, hz = hazards(ev);
    return `<div class="wx-dial" data-dial="target" data-gid="${esc(ev.group_id)}">`+
      `<div class="wx-dial-head"><b>Model target</b><span>Each model's slice fills toward the bold event line · worst of the 8 towns</span></div>`+
      `<div class="wx-dial-key">${hz.map(z=>`<span><i style="background:${z.c}"></i>${esc(z.n)}</span>`).join("")}<span><i class="ghost"></i>Previous pull</span></div>`+
      `<div class="wx-dial-fig">${targetSVG(ev, ri)}</div>`+
      `<label class="wx-dial-slider"><span class="wx-dial-label">${esc(runLabel(ev, ri))}</span>`+
      `<input type="range" min="0" max="${ev.runs.length-1}" step="1" value="${ri}" aria-label="Forecast pull"></label>`+
      `<div class="wx-dial-tablewrap">${targetTable(ev, ri)}</div>`+
      `<p class="wx-dial-note">Raw model forecasts, not probabilities. Event lines: snow 2 in, ice 3 h, heavy rain 1.25 in, thunder 1 h, gusts 45 mph, low 10°F, high 100°F.</p></div>`;
  }

  /* ---------- storm clock ---------- */
  function clockModels(ev) { return [...MODELS, ...SR].filter(m => ev.clock.models[m]); }
  function clockSVG(ev, hi) {
    const ck = ev.clock, rings = clockModels(ev), n = ck.days.length * 24;
    const W = 340, cx = 170, cy = 170, Ro = 170 - 30, Ri = Ro * 0.42, gap = 1.6;
    const widths = rings.map(m => SR.includes(m) ? 0.55 : 1), unit = (Ro - Ri) / (widths.reduce((a,b)=>a+b,0) + (rings.some(m=>SR.includes(m)) ? 0.4 : 0));
    let g = "", r = Ri, srGap = false;
    rings.forEach((m, k) => {
      if (SR.includes(m) && !srGap) { r += unit * 0.4; srGap = true; }
      const r0 = r, r1 = r + unit * widths[k] - gap; r += unit * widths[k];
      ck.models[m].forEach((h, i) => {
        const a0 = i/n*TAU + 0.004, a1 = (i+1)/n*TAU - 0.004;
        let fill = "#1b3142", op = 1, tip = `${m} ${dayShort(ck.days[Math.floor(i/24)])} ${hourLabel(i)}: `;
        if (!h) { fill = "#0d1e2b"; tip += "no data"; }
        else { const t = ptype(h[2]);
          if (t) { fill = TYPE_C[t]; op = t === "snow" ? 0.28 + Math.min(1, h[0]/0.6)*0.72 : t === "rain" ? 0.3 + Math.min(1, h[1]/0.1)*0.7 : 0.9; }
          tip += t ? TYPE_N[t] + (h[0] ? `, ${h[0]} in snow` : "") + (h[1] ? `, ${h[1]} in rain` : "") : "dry"; }
        g += `<path d="${arc(cx,cy,r0,r1,a0,a1)}" fill="${fill}" fill-opacity="${op.toFixed(2)}"><title>${esc(tip)}</title></path>`;
      });
      const thin = SR.includes(m), left = thin && m === "RRFS";
      g += `<text x="${left?cx-4:cx+4}" y="${f1(cy-(r0+r1)/2+(thin?3:4))}" text-anchor="${left?"end":"start"}" class="wx-dial-ring${thin?" thin":""}">${esc(m)}</text>`;
    });
    g += `<path d="${arc(cx,cy,Ri-5,Ro+5,hi/n*TAU,(hi+1)/n*TAU)}" fill="none" stroke="#ffffff" stroke-width="2"/>`;
    const nk = nowKey(), di = ck.days.indexOf(nk.day);
    if (di >= 0) { const a = (di*24 + nk.hour + new Date().getMinutes()/60) / n * TAU, [x0,y0] = P(cx,cy,Ri-8,a), [x1,y1] = P(cx,cy,Ro+10,a);
      g += `<line x1="${f1(x0)}" y1="${f1(y0)}" x2="${f1(x1)}" y2="${f1(y1)}" stroke="#ffce83" stroke-width="2"/>`; }
    const step = n > 24 ? 6 : 3;
    for (let i = 0; i < n; i += step) { const [x,y] = P(cx,cy,Ro+17,i/n*TAU);
      g += `<text x="${f1(x)}" y="${f1(y+4)}" text-anchor="middle" class="wx-dial-small">${n>24&&i%24===0?dayShort(ck.days[i/24])+" ":""}${hourLabel(i).replace(" ","").toLowerCase()}</text>`; }
    const tot = MODELS.filter(m => ck.models[m]).map(m => ck.models[m].reduce((s,h)=>s+(h?h[0]:0),0)).sort((a,b)=>a-b);
    if (tot.length) { const mid = tot.length % 2 ? tot[(tot.length-1)/2] : (tot[tot.length/2-1] + tot[tot.length/2]) / 2;
      g += `<text x="${cx}" y="${cy-6}" text-anchor="middle" class="wx-dial-big">${mid.toFixed(1)}"</text>`+
        `<text x="${cx}" y="${cy+12}" text-anchor="middle" class="wx-dial-small">middle model snow</text>`+
        `<text x="${cx}" y="${cy+27}" text-anchor="middle" class="wx-dial-small">range ${tot[0].toFixed(1)}–${tot.at(-1).toFixed(1)} in</text>`; }
    return `<svg viewBox="0 0 ${W} ${W}" role="img" aria-label="Storm clock for ${esc(ev.name)}">${g}</svg>`;
  }
  function clockTable(ev, hi) {
    const ck = ev.clock;
    return '<table class="wx-dial-table"><thead><tr><th>Model</th><th>Type</th><th class="n">Snow</th><th class="n">Rain</th><th class="n">Event total</th></tr></thead><tbody>'+
      clockModels(ev).map(m => { const h = ck.models[m][hi], t = h ? ptype(h[2]) : null, tot = ck.models[m].reduce((s,x)=>s+(x?x[0]:0),0);
        return `<tr><td>${m}</td><td>${!h?"no data":t?`<i class="wx-dial-sw" style="background:${TYPE_C[t]}"></i>${TYPE_N[t]}`:"dry"}</td>`+
          `<td class="n">${h&&h[0]?h[0].toFixed(2)+" in":"–"}</td><td class="n">${h&&h[1]?h[1].toFixed(2)+" in":"–"}</td><td class="n">${tot.toFixed(1)} in</td></tr>`; }).join("")+
      "</tbody></table>";
  }
  const clockLabel = (ev, hi) => `${dayShort(ev.clock.days[Math.floor(hi/24)])} ${hourLabel(hi)} · St. Louis`;
  function clock(ev) {
    if (!ev?.clock) return "";
    const n = ev.clock.days.length * 24, nk = nowKey(), di = ev.clock.days.indexOf(nk.day);
    let hi = di >= 0 ? di*24 + nk.hour : 0;
    if (di < 0) { const wet = MODELS.map(m => (ev.clock.models[m]||[]).findIndex(h => h && ptype(h[2]))).filter(i => i >= 0); if (wet.length) hi = Math.min(...wet); }
    return `<div class="wx-dial" data-dial="clock" data-gid="${esc(ev.group_id)}">`+
      `<div class="wx-dial-head"><b>Storm clock</b><span>Midnight at the top, clockwise in Central time · one ring per model · St. Louis</span></div>`+
      `<div class="wx-dial-key">${Object.keys(TYPE_C).map(t=>`<span><i style="background:${TYPE_C[t]}"></i>${TYPE_N[t]}</span>`).join("")}<span><i class="now"></i>Now</span></div>`+
      `<div class="wx-dial-fig">${clockSVG(ev, hi)}</div>`+
      `<label class="wx-dial-slider"><span class="wx-dial-label">${esc(clockLabel(ev, hi))}</span>`+
      `<input type="range" min="0" max="${n-1}" step="1" value="${hi}" aria-label="Hour"></label>`+
      `<div class="wx-dial-tablewrap">${clockTable(ev, hi)}</div>`+
      `<p class="wx-dial-note">Latest forecast pull, ${esc(stamp(ev.clock.captured_at))}. Thin outer rings are the short-range models. Darker means heavier. Model forecasts, not observations.</p></div>`;
  }

  const store = {};
  function html(ev, isCurrent) {
    if (!ev) return "";
    store[ev.group_id] = ev;
    return isCurrent && ev.clock ? clock(ev) : target(ev);
  }
  document.addEventListener("input", e => {
    const input = e.target.closest?.(".wx-dial input[type=range]"); if (!input) return;
    const box = input.closest(".wx-dial"), ev = store[box.dataset.gid]; if (!ev) return;
    const i = +input.value, kind = box.dataset.dial;
    box.querySelector(".wx-dial-fig").innerHTML = kind === "clock" ? clockSVG(ev, i) : targetSVG(ev, i);
    box.querySelector(".wx-dial-tablewrap").innerHTML = kind === "clock" ? clockTable(ev, i) : targetTable(ev, i);
    box.querySelector(".wx-dial-label").textContent = kind === "clock" ? clockLabel(ev, i) : runLabel(ev, i);
  });
  window.StormDials = {html};
})();
