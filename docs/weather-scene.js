/* StormLab animated weather scene (owner request 2026-12-04: "big improvements to the animated graphics").
   A canvas scene for the AI announcement panel. It reads data-wx (comma list of featured weather) and
   data-level (wet intensity 1 drizzle .. 4 thunderstorm) from each .wx-scene element, and draws a small
   town under the expected weather: parallax clouds, rain with depth and splashes, branching lightning,
   drifting snow that settles, sleet and glaze, fog banks, wind streaks with leaves, heat shimmer, frost.
   Sky follows the Central-time hour (day, dusk, night). Purely decorative: the facts are in the text.
   Pauses off-screen and in hidden tabs; draws one still frame under prefers-reduced-motion. */
(function(){
  "use strict";
  const reduce=matchMedia("(prefers-reduced-motion: reduce)");
  const TAU=Math.PI*2;
  function rng(seed){let s=seed>>>0||1;return()=>((s=Math.imul(s^s>>>15,1|s),s^=s+Math.imul(s^s>>>7,61|s),((s^s>>>14)>>>0)/4294967296))}
  function centralHour(){
    try{const p=new Intl.DateTimeFormat("en-US",{timeZone:"America/Chicago",hour:"numeric",minute:"numeric",hour12:false}).formatToParts(new Date());
      const h=+p.find(x=>x.type==="hour").value%24,m=+p.find(x=>x.type==="minute").value;return h+m/60}catch(e){return new Date().getHours()}
  }
  const mix=(a,b,t)=>a.map((v,i)=>Math.round(v+(b[i]-v)*t));
  const rgb=(c,a=1)=>"rgba("+c[0]+","+c[1]+","+c[2]+","+a+")";

  function Scene(el){
    this.el=el;
    this.types=(el.dataset.wx||"").split(",").filter(Boolean);
    this.level=Math.max(0,Math.min(4,+el.dataset.level||0));
    this.has=t=>this.types.includes(t);
    this.canvas=document.createElement("canvas");
    this.canvas.className="sx-canvas";this.canvas.setAttribute("aria-hidden","true");
    el.insertBefore(this.canvas,el.firstChild);
    this.ctx=this.canvas.getContext("2d");
    this.visible=true;this.t=0;this.last=0;this.raf=0;
    this.resize();
    this.ro=new ResizeObserver(()=>{this.resize();if(reduce.matches)this.still()});this.ro.observe(el);
    this.io=new IntersectionObserver(es=>{this.visible=es[0].isIntersecting;this.kick()},{rootMargin:"60px"});this.io.observe(el);
    if(reduce.matches)this.still();else this.kick();
  }
  Scene.prototype.resize=function(){
    const r=this.el.getBoundingClientRect(),dpr=Math.min(2,devicePixelRatio||1);
    this.W=Math.max(200,r.width);this.H=Math.max(100,r.height);
    this.canvas.width=Math.round(this.W*dpr);this.canvas.height=Math.round(this.H*dpr);
    this.ctx.setTransform(dpr,0,0,dpr,0,0);
    this.build();
  };
  Scene.prototype.build=function(){
    const W=this.W,H=this.H,R=rng(7+this.types.join("").length*131+this.level*17);
    const wet=this.has("rain")||this.has("drizzle")||this.has("thunderstorm");
    const lvl=this.level||(this.has("thunderstorm")?4:this.has("rain")?2:this.has("drizzle")?1:0);
    this.lvl=lvl;this.wet=wet;
    this.ground=H*0.80;
    this.wind=this.has("wind")?1:0;
    this.slant=(this.wind?0.55:0.12)+(lvl>=3?0.12:0);
    // How overcast: precipitation and fog bring heavy cloud, heat and cold leave clear skies.
    const precip=wet||this.has("snow")||this.has("ice");
    this.cover=precip?Math.min(1,0.55+lvl*0.12+(this.has("snow")||this.has("ice")?0.25:0)):this.has("fog")?0.6:this.has("heat")?0.12:this.wind?0.4:0.15;
    this.dark=precip?Math.min(1,0.25+lvl*0.18):0;
    // Clouds: three parallax layers of puff clusters.
    this.clouds=[0,1,2].map(layer=>{
      const n=Math.round(this.cover*(4+this.cover*6)*(W/600)+(this.cover>0.3?1:0));
      return Array.from({length:n},()=>{
        const w=(70+R()*120)*(1+layer*0.35)*(0.6+this.cover*0.6),x=R()*(W+w*2)-w,y=H*(0.02+layer*0.08)+R()*H*0.14;
        const np=5+Math.floor(R()*4),puffs=Array.from({length:np},(_,i)=>({dx:(i/(np-1)-0.5)*w,dy:-Math.sin(i/(np-1)*Math.PI)*w*0.18*(0.6+R()*0.6)+R()*6,r:w*(0.16+R()*0.12)}));
        return {x,y,w,puffs,speed:(4+layer*6)*(1+this.wind*3)};
      });
    });
    // Town: hills, houses, trees, a church spire and a water tower; lights for the night.
    this.hills=[0,1].map(k=>Array.from({length:9},(_,i)=>({x:i/8*W,y:this.ground-(14+k*-6)-R()*16})));
    this.buildings=[];let x=-10;
    while(x<W+20){
      const kind=R();let b;
      if(kind<0.55){const w=26+R()*22,h=18+R()*14;b={type:"house",x,w,h,roof:10+R()*8}}
      else if(kind<0.82){const r=8+R()*7;b={type:"tree",x:x+r,w:r*2,h:20+R()*16,r}}
      else if(kind<0.9){b={type:"spire",x,w:18,h:34+R()*12}}
      else if(kind<0.95){b={type:"tower",x,w:22,h:42+R()*10}}
      else{const w=34+R()*18;b={type:"block",x,w,h:30+R()*20}}
      b.lights=Array.from({length:4},()=>R()<0.55);b.phase=R()*TAU;
      this.buildings.push(b);x+=b.w+4+R()*14;
    }
    this.stars=Array.from({length:60},()=>({x:R()*W,y:R()*this.ground*0.7,r:R()*1.2+0.3,p:R()*TAU}));
    // Precipitation particles, counts scaled by intensity and width.
    const area=W/600;
    const rainN=!wet?0:Math.round(area*[0,70,170,300,360][lvl]);
    this.rain=Array.from({length:rainN},()=>this.newDrop(R,true));
    this.splashes=[];this.ripples=[];
    this.snow=this.has("snow")?Array.from({length:Math.round(area*160)},()=>({x:R()*W,y:R()*H,z:0.3+R()*0.7,p:R()*TAU})):[];
    this.sleet=this.has("ice")?Array.from({length:Math.round(area*110)},()=>({x:R()*W,y:R()*H,z:0.4+R()*0.6,vy:0})):[];
    this.bounces=[];
    this.fog=this.has("fog")?Array.from({length:6},(_,i)=>({y:this.ground-10-i*H*0.09+R()*8,h:20+R()*26,x:R()*W,s:6+R()*10,a:0.16+R()*0.14})):[];
    this.gusts=this.wind?Array.from({length:Math.round(area*14)},()=>({x:R()*W*1.5-W*0.5,y:R()*this.ground*0.9,len:60+R()*120,s:180+R()*220,amp:4+R()*10,p:R()*TAU})):[];
    this.leaves=this.wind?Array.from({length:Math.round(area*14)},()=>({x:R()*W,y:R()*this.ground,s:90+R()*120,rot:R()*TAU,vr:(R()-0.5)*8,p:R()*TAU,c:[[210,140,60],[180,90,50],[200,170,70]][Math.floor(R()*3)]})):[];
    this.frost=this.has("cold")?Array.from({length:6},(_,i)=>({x:i%2?W-R()*40:R()*40,y:i<2?R()*30:i<4?H*0.5+R()*20:this.H-R()*30,size:16+R()*22,a:R()*TAU})):[];
    this.glints=this.has("ice")||this.has("cold")?Array.from({length:Math.round(area*24)},()=>({x:R()*W,y:this.ground+2+R()*(H-this.ground-4),p:R()*TAU})):[];
    this.snowDepth=this.has("snow")?3:0;
    this.bolt=null;this.flash=0;this.nextBolt=1.2+R()*2;this.R=R;
  };
  Scene.prototype.newDrop=function(R,anywhere){
    const z=0.35+R()*0.65;
    return {x:R()*(this.W+80)-40,y:anywhere?R()*this.H:-20-R()*40,z,len:(this.lvl<=1?5:10+this.lvl*3)*z,v:(this.lvl<=1?160:420+this.lvl*90)*z};
  };
  Scene.prototype.kick=function(){
    if(reduce.matches)return;
    const run=this.visible&&!document.hidden;
    if(run&&!this.raf){this.last=performance.now();this.raf=requestAnimationFrame(n=>this.frame(n))}
    if(!run&&this.raf){cancelAnimationFrame(this.raf);this.raf=0}
  };
  Scene.prototype.frame=function(now){
    if(!this.el.isConnected){this.destroy();return}
    const dt=Math.min(0.05,(now-this.last)/1000);this.last=now;this.t+=dt;
    this.step(dt);this.draw();
    this.raf=requestAnimationFrame(n=>this.frame(n));
  };
  Scene.prototype.still=function(){
    this.t=3;for(let i=0;i<40;i++)this.step(0.03);
    if(this.has("thunderstorm")){this.bolt=this.makeBolt();this.flash=0.15}
    this.draw();
  };
  Scene.prototype.destroy=function(){scenes.delete(this);cancelAnimationFrame(this.raf);this.raf=0;this.ro.disconnect();this.io.disconnect()};

  Scene.prototype.makeBolt=function(){
    const R=this.R,x0=this.W*(0.2+R()*0.6),pts=[[x0,this.H*0.12]],branches=[];
    let x=x0,y=this.H*0.12;const end=this.ground-4-R()*20;
    while(y<end){y+=6+R()*10;x+=(R()-0.5)*18;pts.push([x,y]);
      if(R()<0.16){const b=[[x,y]];let bx=x,by=y;const dir=R()<0.5?-1:1;for(let k=0;k<4+R()*5;k++){by+=5+R()*8;bx+=dir*(4+R()*10);b.push([bx,by])}branches.push(b)}}
    return {pts,branches,life:0.45,age:0};
  };
  Scene.prototype.step=function(dt){
    const W=this.W,H=this.H,g=this.ground,R=this.R;
    for(const layer of this.clouds)for(const c of layer){c.x+=c.speed*dt;if(c.x-c.w>W)c.x=-c.w*1.2}
    for(const d of this.rain){
      d.y+=d.v*dt;d.x+=d.v*this.slant*dt;
      const floor=g+(1-d.z)*(-14)+ (H-g)*d.z*0.9;
      if(d.y>floor){
        if(this.lvl>=2&&d.z>0.55&&this.splashes.length<160)this.splashes.push({x:d.x,y:floor,age:0,life:0.28,s:d.z});
        if(this.lvl>=2&&R()<0.05&&this.ripples.length<30)this.ripples.push({x:d.x,y:g+4+R()*(H-g-6),age:0});
        Object.assign(d,this.newDrop(R,false));
      }
      if(d.x>W+40)d.x-=W+80;
    }
    this.splashes=this.splashes.filter(s=>(s.age+=dt)<s.life);
    this.ripples=this.ripples.filter(r=>(r.age+=dt)<1.1);
    for(const f of this.snow){
      f.y+=(18+28*f.z)*dt;f.x+=(Math.sin(this.t*1.3+f.p)*14*f.z+(this.wind?60:6)*f.z)*dt;
      if(f.y>g+(H-g)*f.z){f.y=-6;f.x=R()*W}
      if(f.x>W+8)f.x=-8;
    }
    if(this.snowDepth)this.snowDepth=Math.min(9,this.snowDepth+dt*0.15);
    for(const s of this.sleet){
      s.y+=(260+200*s.z)*dt;s.x+=(this.wind?140:30)*s.z*dt;
      if(s.y>g+(H-g)*s.z*0.9){if(this.bounces.length<60&&R()<0.5)this.bounces.push({x:s.x,y:s.y,vy:-60*s.z,age:0});s.y=-10;s.x=R()*W}
      if(s.x>W)s.x=0;
    }
    this.bounces=this.bounces.filter(b=>{b.age+=dt;b.vy+=400*dt;b.y+=b.vy*dt;return b.age<0.35});
    for(const f of this.fog){f.x+=f.s*dt;if(f.x>W)f.x-=W}
    for(const q of this.gusts){q.x+=q.s*dt;if(q.x-q.len>W){q.x=-q.len-R()*W*0.5;q.y=R()*g*0.9}}
    for(const l of this.leaves){l.x+=l.s*dt;l.y+=Math.sin(this.t*2+l.p)*30*dt+10*dt;l.rot+=l.vr*dt;if(l.x>W+10||l.y>H){l.x=-10;l.y=R()*g*0.8}}
    if(this.has("thunderstorm")){
      this.nextBolt-=dt;
      if(this.nextBolt<=0){this.bolt=this.makeBolt();this.flash=1;this.nextBolt=(this.lvl>=4?1.8:3)+R()*3.5;this.restrike=R()<0.5?0.12:0}
      if(this.restrike>0&&(this.restrike-=dt)<=0){this.flash=0.8;this.restrike=0}
      if(this.bolt&&(this.bolt.age+=dt)>this.bolt.life)this.bolt=null;
      this.flash=Math.max(0,this.flash-dt*3.2);
    }
  };

  Scene.prototype.sky=function(){
    const h=centralHour();
    // 0 night .. 1 day, with dusk/dawn tints.
    const day=h>=7.5&&h<=16.5?1:h<6||h>18.5?0:h<7.5?(h-6)/1.5:(18.5-h)/2;
    const dusk=h>16&&h<18.8?Math.sin((h-16)/2.8*Math.PI):h>5.6&&h<7.8?Math.sin((h-5.6)/2.2*Math.PI)*0.7:0;
    let top=mix([8,16,30],[64,120,170],day),bot=mix([20,38,56],[150,190,215],day);
    if(this.has("heat")){top=mix(top,[200,120,70],0.35*day+0.1);bot=mix(bot,[240,180,110],0.45)}
    if(this.has("cold")){top=mix(top,[40,70,120],0.3);bot=mix(bot,[120,170,220],0.25*day+0.1)}
    if(dusk>0){bot=mix(bot,[230,140,90],dusk*0.55);top=mix(top,[90,60,110],dusk*0.35)}
    const grey=Math.min(0.85,this.cover*0.9);
    top=mix(top,mix([40,48,58],[110,120,130],day),grey);bot=mix(bot,mix([46,56,66],[140,150,158],day),grey);
    top=mix(top,[14,18,24],this.dark*0.6);bot=mix(bot,[24,30,38],this.dark*0.55);
    return {day,dusk,top,bot};
  };
  Scene.prototype.draw=function(){
    const c=this.ctx,W=this.W,H=this.H,g=this.ground,t=this.t,S=this.sky();
    const fl=this.flash;
    let grad=c.createLinearGradient(0,0,0,g);
    grad.addColorStop(0,rgb(mix(S.top,[230,235,255],fl*0.7)));grad.addColorStop(1,rgb(mix(S.bot,[240,240,255],fl*0.6)));
    c.fillStyle=grad;c.fillRect(0,0,W,H);
    // Stars and moon when the sky is dark and mostly clear.
    const starA=(1-S.day)*(1-this.cover);
    if(starA>0.05){for(const s of this.stars){c.fillStyle=rgb([230,240,255],starA*(0.5+0.5*Math.sin(t*2+s.p)));c.beginPath();c.arc(s.x,s.y,s.r,0,TAU);c.fill()}
      c.fillStyle=rgb([240,240,225],starA);c.beginPath();c.arc(W*0.82,H*0.22,11,0,TAU);c.fill();
      c.fillStyle=rgb(S.top,starA);c.beginPath();c.arc(W*0.82+5,H*0.2,10,0,TAU);c.fill()}
    // Sun for heat (or a clear day).
    if(S.day>0.3&&(this.has("heat")||this.cover<0.3)){
      const sx=W*0.8,sy=H*0.26,pulse=1+Math.sin(t*1.5)*0.04,hot=this.has("heat");
      const halo=c.createRadialGradient(sx,sy,4,sx,sy,hot?90:50);halo.addColorStop(0,"rgba(255,220,150,.75)");halo.addColorStop(1,"rgba(255,180,90,0)");
      c.fillStyle=halo;c.fillRect(0,0,W,g);
      if(hot){c.save();c.translate(sx,sy);c.rotate(t*0.15);c.strokeStyle="rgba(255,215,140,.45)";c.lineWidth=2;
        for(let i=0;i<12;i++){c.rotate(TAU/12);c.beginPath();c.moveTo(22,0);c.lineTo(34+Math.sin(t*3+i)*5,0);c.stroke()}c.restore()}
      c.fillStyle="#ffe6b0";c.beginPath();c.arc(sx,sy,15*pulse,0,TAU);c.fill();
    }
    if(this.has("heat")&&S.day<=0.3){const hg=c.createLinearGradient(0,this.ground-60,0,this.ground);hg.addColorStop(0,"rgba(230,130,70,0)");hg.addColorStop(1,"rgba(230,130,70,.35)");c.fillStyle=hg;c.fillRect(0,this.ground-60,W,60)}
    // Clouds, back to front, lit by lightning.
    const base=mix([70,80,92],[205,210,218],S.day*(1-this.dark*0.7));
    this.clouds.forEach((layer,li)=>{
      const col=mix(mix(base,[40,46,54],this.dark*(0.3+li*0.25)),[245,245,255],fl*(0.75-li*0.15));
      const a=Math.min(1,0.2+this.cover*0.7+li*0.08);
      for(const cl of layer){
        for(const p of cl.puffs){
          const x=cl.x+p.dx,y=cl.y+p.dy;
          const rg=c.createRadialGradient(x,y-p.r*0.3,p.r*0.2,x,y,p.r);
          rg.addColorStop(0,rgb(mix(col,[255,255,255],0.12+S.dusk*0.1),a));rg.addColorStop(0.75,rgb(col,a*0.92));rg.addColorStop(1,rgb(col,0));
          c.fillStyle=rg;c.beginPath();c.arc(x,y,p.r,0,TAU);c.fill();
        }
      }
    });
    // Rain shafts under heavy cells.
    if(this.lvl>=3){for(let i=0;i<3;i++){const x=((t*12+i*W/3)%(W+120))-60;const sg=c.createLinearGradient(x-20,0,x+90+g*this.slant*0.6,0);const sa=0.1+this.lvl*0.03;
      sg.addColorStop(0,"rgba(30,40,52,0)");sg.addColorStop(0.5,rgb([30,40,52],sa));sg.addColorStop(1,"rgba(30,40,52,0)");c.fillStyle=sg;c.beginPath();c.moveTo(x,H*0.2);c.lineTo(x+70,H*0.2);c.lineTo(x+70+g*this.slant*0.6,g);c.lineTo(x+g*this.slant*0.6-20,g);c.closePath();c.fill()}}
    // Lightning.
    if(this.bolt){
      const a=Math.max(0,1-this.bolt.age/this.bolt.life);
      const path=pts=>{c.beginPath();c.moveTo(pts[0][0],pts[0][1]);for(const p of pts)c.lineTo(p[0],p[1]);c.stroke()};
      c.save();c.lineCap="round";c.lineJoin="round";
      c.shadowColor="rgba(190,200,255,.9)";c.shadowBlur=18;c.strokeStyle="rgba(200,210,255,"+0.5*a+")";c.lineWidth=5;path(this.bolt.pts);
      c.shadowBlur=6;c.strokeStyle="rgba(255,255,255,"+a+")";c.lineWidth=1.8;path(this.bolt.pts);
      c.lineWidth=1;c.strokeStyle="rgba(230,235,255,"+0.75*a+")";this.bolt.branches.forEach(path);
      c.restore();
    }
    this.drawTown(S);
    // Fog banks over the town.
    for(const f of this.fog){
      for(const dx of [f.x-W,f.x]){const fg=c.createLinearGradient(0,f.y-f.h,0,f.y+f.h);const fc=mix([150,165,180],[215,222,230],S.day);
        fg.addColorStop(0,rgb(fc,0));fg.addColorStop(0.5,rgb(fc,f.a+0.1));fg.addColorStop(1,rgb(fc,0));
        c.fillStyle=fg;c.beginPath();c.ellipse(dx+W*0.5,f.y,W*0.65,f.h,0,0,TAU);c.fill()}
    }
    // Rain: three depths, drizzle as fine mist.
    if(this.rain.length){
      const rc=mix([150,190,215],[200,225,240],S.day);
      c.lineCap="round";
      for(const d of this.rain){c.strokeStyle=rgb(rc,(this.lvl<=1?0.35:0.25)+d.z*0.45);c.lineWidth=this.lvl<=1?0.8:0.6+d.z*0.9;
        c.beginPath();c.moveTo(d.x,d.y);c.lineTo(d.x-d.len*this.slant,d.y-d.len);c.stroke()}
      if(this.lvl<=1){c.fillStyle=rgb(rc,0.08);c.fillRect(0,0,W,H)}
      c.strokeStyle=rgb(rc,0.6);c.lineWidth=0.8;
      for(const s of this.splashes){const k=s.age/s.life,r=2+k*5*s.s;c.globalAlpha=1-k;c.beginPath();c.arc(s.x,s.y,r,Math.PI*1.1,Math.PI*1.9);c.stroke()}
      c.globalAlpha=1;
    }
    for(const r of this.ripples){const k=r.age/1.1;c.strokeStyle="rgba(200,225,240,"+0.5*(1-k)+")";c.lineWidth=0.7;c.beginPath();c.ellipse(r.x,r.y,2+k*12,1+k*3,0,0,TAU);c.stroke()}
    // Snow.
    for(const f of this.snow){c.fillStyle="rgba(245,250,255,"+(0.45+f.z*0.55)+")";c.beginPath();c.arc(f.x,f.y,0.8+f.z*2.2,0,TAU);c.fill()}
    // Sleet and bounces.
    c.fillStyle="rgba(220,238,255,.85)";
    for(const s of this.sleet){c.fillRect(s.x,s.y,1.2+s.z,2+s.z*2)}
    for(const b of this.bounces){c.fillRect(b.x,b.y,1.5,1.5)}
    // Wind streaks and leaves.
    c.lineCap="round";
    for(const q of this.gusts){c.strokeStyle="rgba(220,235,245,.35)";c.lineWidth=1.2;c.beginPath();
      for(let i=0;i<=12;i++){const x=q.x-q.len+q.len*i/12,y=q.y+Math.sin(x*0.03+q.p)*q.amp;i?c.lineTo(x,y):c.moveTo(x,y)}c.stroke();
      const ex=q.x,ey=q.y+Math.sin(ex*0.03+q.p)*q.amp;c.beginPath();c.arc(ex+6,ey-6,6,Math.PI*0.5,Math.PI*1.8);c.stroke()}
    for(const l of this.leaves){c.save();c.translate(l.x,l.y);c.rotate(l.rot);c.fillStyle=rgb(l.c,0.9);c.beginPath();c.ellipse(0,0,4,1.8,0,0,TAU);c.fill();c.restore()}
    // Heat shimmer above the ground.
    if(this.has("heat")){c.strokeStyle="rgba(255,210,160,.18)";c.lineWidth=1.5;
      for(let k=0;k<5;k++){c.beginPath();const y=g-6-k*6;for(let x=0;x<=W;x+=6){const yy=y+Math.sin(x*0.05+t*4+k)*2;x?c.lineTo(x,yy):c.moveTo(x,yy)}c.stroke()}}
    // Frost creeping in from the edges.
    for(const f of this.frost){this.crystal(f.x,f.y,f.size*(0.85+Math.sin(t*0.6+f.a)*0.15),f.a+t*0.05)}
    for(const gl of this.glints){const a=Math.max(0,Math.sin(t*2.5+gl.p));if(a>0.6){c.fillStyle="rgba(255,255,255,"+(a-0.6)*2.5+")";c.fillRect(gl.x-1.5,gl.y,3,0.8);c.fillRect(gl.x,gl.y-1.5,0.8,3)}}
    // Lightning flash wash.
    if(fl>0){c.fillStyle="rgba(235,240,255,"+fl*0.22+")";c.fillRect(0,0,W,H)}
    // Vignette.
    const v=c.createLinearGradient(0,0,W,0);v.addColorStop(0,"rgba(5,12,20,.35)");v.addColorStop(0.15,"rgba(5,12,20,0)");v.addColorStop(0.85,"rgba(5,12,20,0)");v.addColorStop(1,"rgba(5,12,20,.35)");
    c.fillStyle=v;c.fillRect(0,0,W,H);
  };
  Scene.prototype.crystal=function(x,y,s,a){
    const c=this.ctx;c.save();c.translate(x,y);c.rotate(a);c.strokeStyle="rgba(200,230,255,.55)";c.lineWidth=1;
    for(let i=0;i<6;i++){c.rotate(TAU/6);c.beginPath();c.moveTo(0,0);c.lineTo(s,0);
      for(const k of [0.4,0.7]){c.moveTo(s*k,0);c.lineTo(s*k+s*0.18,s*0.18);c.moveTo(s*k,0);c.lineTo(s*k+s*0.18,-s*0.18)}c.stroke()}
    c.restore();
  };
  Scene.prototype.drawTown=function(S){
    const c=this.ctx,W=this.W,H=this.H,g=this.ground,t=this.t,fl=this.flash;
    const far=mix(mix([30,44,58],[90,110,125],S.day),[180,190,210],fl*0.4),near=mix(mix([12,20,30],[40,52,62],S.day),[90,100,120],fl*0.3);
    // Distant hills.
    this.hills.forEach((pts,k)=>{c.fillStyle=rgb(k?near:far,k?1:0.9);c.beginPath();c.moveTo(0,H);
      pts.forEach((p,i)=>{const prev=pts[i-1];if(!prev)c.lineTo(p.x,p.y);else c.quadraticCurveTo(prev.x,prev.y,(prev.x+p.x)/2,(prev.y+p.y)/2)});c.lineTo(W,H);c.fill()});
    const night=1-S.day,sway=this.wind?Math.sin(t*2.2)*4:Math.sin(t*0.8)*0.6;
    for(const b of this.buildings){
      const x=b.x,base=g+2;c.fillStyle=rgb(near);
      if(b.type==="house"){c.fillRect(x,base-b.h,b.w,b.h);c.beginPath();c.moveTo(x-3,base-b.h);c.lineTo(x+b.w/2,base-b.h-b.roof);c.lineTo(x+b.w+3,base-b.h);c.fill();
        c.fillRect(x+b.w*0.68,base-b.h-b.roof*0.8,4,b.roof*0.6);
        if(this.snowDepth){c.fillStyle="rgba(240,246,252,.9)";c.beginPath();c.moveTo(x-3,base-b.h);c.lineTo(x+b.w/2,base-b.h-b.roof);c.lineTo(x+b.w+3,base-b.h);c.lineTo(x+b.w/2,base-b.h-b.roof+Math.min(4,this.snowDepth*0.5));c.fill()}
        this.windows(b,x+4,base-b.h+4,b.w-8,b.h-8,2,night)}
      else if(b.type==="block"){c.fillRect(x,base-b.h,b.w,b.h);this.windows(b,x+3,base-b.h+4,b.w-6,b.h-8,3,night)}
      else if(b.type==="spire"){c.fillRect(x+3,base-b.h*0.55,12,b.h*0.55);c.beginPath();c.moveTo(x+2,base-b.h*0.55);c.lineTo(x+9,base-b.h);c.lineTo(x+16,base-b.h*0.55);c.fill()}
      else if(b.type==="tower"){c.fillRect(x+5,base-b.h*0.6,2,b.h*0.6);c.fillRect(x+15,base-b.h*0.6,2,b.h*0.6);c.beginPath();c.ellipse(x+11,base-b.h*0.68,11,8,0,0,TAU);c.fill();
        if(night>0.3){c.fillStyle="rgba(255,80,70,"+(0.5+0.5*Math.sin(t*3))*night+")";c.beginPath();c.arc(x+11,base-b.h*0.68-9,1.6,0,TAU);c.fill()}}
      else if(b.type==="tree"){c.fillRect(x-1.5,base-b.h*0.45,3,b.h*0.45);const s=sway*(b.r/12);c.beginPath();c.ellipse(x+s,base-b.h*0.6,b.r,b.h*0.42,s*0.02,0,TAU);c.fill();
        if(this.snowDepth){c.fillStyle="rgba(240,246,252,.75)";c.beginPath();c.ellipse(x+s,base-b.h*0.6-b.h*0.36,b.r*0.55,2,0,0,TAU);c.fill()}}
    }
    // Ground: wet sheen with reflected lights, settled snow, or glaze.
    const gg=c.createLinearGradient(0,g,0,H);gg.addColorStop(0,rgb(mix(near,[0,0,0],0.2)));gg.addColorStop(1,rgb(mix(near,[0,0,0],0.5)));
    c.fillStyle=gg;c.fillRect(0,g+2,W,H-g);
    if(this.wet&&this.lvl>=2){c.fillStyle=rgb(mix(S.bot,[200,220,240],fl),0.12+fl*0.25);c.fillRect(0,g+3,W,H-g)}
    if(this.has("ice")){const ig=c.createLinearGradient(0,g,W,H);ig.addColorStop(0,"rgba(190,225,255,.25)");ig.addColorStop(0.5,"rgba(240,250,255,.4)");ig.addColorStop(1,"rgba(190,225,255,.2)");c.fillStyle=ig;c.fillRect(0,g+2,W,H-g)}
    if(this.snowDepth){c.fillStyle="rgba(236,243,250,.95)";c.beginPath();c.moveTo(0,H);c.lineTo(0,g+2-this.snowDepth*0.4);
      for(let x=0;x<=W;x+=20)c.lineTo(x,g+2-this.snowDepth*0.4-Math.sin(x*0.05)*1.5);c.lineTo(W,H);c.fill()}
  };
  Scene.prototype.windows=function(b,x,y,w,h,cols,night){
    if(night<0.25&&!this.dark)return;
    const c=this.ctx,on=Math.max(night,this.dark*0.8);
    const cw=Math.max(3,(w-(cols-1)*3)/cols),rows=Math.max(1,Math.floor(h/9));
    let k=0;for(let r=0;r<rows;r++)for(let q=0;q<cols;q++,k++){if(!b.lights[k%4])continue;
      const flick=0.85+0.15*Math.sin(this.t*0.7+b.phase+k);c.fillStyle="rgba(255,205,120,"+on*0.85*flick+")";c.fillRect(x+q*(cw+3),y+r*9,cw,5);
      if(this.wet&&this.lvl>=2){c.fillStyle="rgba(255,205,120,"+on*0.18*flick+")";c.fillRect(x+q*(cw+3),this.ground+6+r*4,cw,6)}}
  };

  const scenes=new Set();
  function mountAll(root){
    (root.querySelectorAll?root:document).querySelectorAll(".wx-scene[data-wx]:not([data-sx])").forEach(el=>{el.dataset.sx="1";try{scenes.add(new Scene(el))}catch(e){console.warn("StormLab scene",e)}});
  }
  window.StormLabScene={mountAll};
  const start=()=>{mountAll(document);new MutationObserver(()=>mountAll(document)).observe(document.body,{childList:true,subtree:true})};
  document.addEventListener("visibilitychange",()=>{for(const sc of scenes)sc.kick()});
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",start);else start();
})();
