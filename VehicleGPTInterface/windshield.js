// Decorative 3D landscape. No motion, position or speed is inferred from telemetry.
(() => {
  const canvas = document.getElementById('sky');
  const view = document.getElementById('view');
  const ctx = canvas.getContext('2d');
  let head = 0;
  function paint() {
    const w = view.clientWidth, h = view.clientHeight;
    const scale = Math.min(devicePixelRatio || 1, 2);
    canvas.width = w * scale; canvas.height = h * scale;
    ctx.scale(scale, scale);
    const horizon = h * .325, cx = w * .51, focal = w * .54;
    function gradient(top, bottom, stops) {
      const g = ctx.createLinearGradient(0, top, 0, bottom);
      stops.forEach(([at,color]) => g.addColorStop(at,color));
      return g;
    }
    function poly(points, fill) {
      ctx.beginPath();
      for (const [x,y] of points) ctx.lineTo(x,y);
      ctx.closePath(); ctx.fillStyle = fill; ctx.fill();
    }
    ctx.fillStyle = gradient(0,horizon,[[0,'#111b40'],[.36,'#524f8d'],[.75,'#e68b93'],[1,'#ffcd8e']]);
    ctx.fillRect(0,0,w,horizon+1);
    for (let i=0; i<62; i++) {
      ctx.fillStyle='rgba(230,248,255,'+(.14+(i%7)*.06)+')';
      ctx.fillRect(w*((i*71)%127)/127,horizon*((i*139)%233)/410,1.5,1.3);
    }
    const sun = [cx + .052*w - head*3,horizon*.76];
    const halo = ctx.createRadialGradient(...sun,0,...sun,horizon*.97);
    halo.addColorStop(0,'#fff8b9'); halo.addColorStop(.24,'#ffbd80a0'); halo.addColorStop(1,'#ff815400');
    ctx.fillStyle=halo; ctx.fillRect(0,0,w,horizon);
    ctx.fillStyle='#fff6c8'; ctx.beginPath();ctx.arc(...sun,horizon*.159,0,Math.PI*2);ctx.fill();
    // Ridges recede towards the valley, with independent parallax.
    ['#906181','#523f69','#292c4b','#171e36'].forEach((tone,k)=>{
      const p=[[-50,horizon+1]];
      for(let i=-4;i<106;i++){
        const u=i/100, rise=Math.min(1,Math.abs(u-.51)*3.4);
        let y= .6+.16*Math.sin(17*u+5*k)+.08*Math.sin(48*u+2*k)+.045*Math.cos(i*32+k);
        p.push([u*w-head*k*5,horizon*(1-rise*y*(.96-.19*k))]);
      }
      p.push([w+50,horizon+1]);poly(p,tone);
    });
    ctx.fillStyle=gradient(horizon,h*.54,[[0,'#39334d'],[1,'#101421']]);
    ctx.fillRect(0,horizon,w,h*.24);
    // World space in metres. Project the asphalt, paint and illuminated guard posts.
    function project(x,y,z){
      return [cx+focal*(x-head*.31)/z,horizon+focal*(1.32-y)/z];
    }
    function strip(x1,x2,y,z1,z2,color){
      poly([project(x1,y,z1),project(x2,y,z1),project(x2,y,z2),project(x1,y,z2)],color);
    }
    strip(-6,6,0,1,700,gradient(horizon,h*.53,[[0,'#9f777b'],[.34,'#49455b'],[1,'#1d2133']]));
    strip(-.5,.5,0,1,750,gradient(horizon,h*.53,[[0,'#ffcd9570'],[1,'#ff856000']]));
    for(const side of [-1,1]){
      strip(side*5.8,side*5.9,0,1,700,'#e9d0aa');
      for(let z=145;z>0;z-=8){
        strip(side*1.89,side*2,0,z,z+3.8,'#fff2d3');
        const x=side*6.2;
        const [a,b]=project(x,.95,z),[c,d]=project(x,0,z);
        ctx.fillStyle='#131827';ctx.fillRect(a,b,Math.max(1,focal*.09/z),d-b);
        ctx.fillStyle='#ffba78';ctx.fillRect(a,b,Math.max(1,focal*.11/z),Math.max(1,(d-b)*.24));
      }
      poly([project(side*6.3,.52,1),project(side*6.3,.56,300),
            project(side*6.3,.73,300),project(side*6.3,.73,1)],'#848098');
    }
  }
  new ResizeObserver(paint).observe(view);
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    view.addEventListener('pointermove',e=>{
      head = (e.clientX - view.getBoundingClientRect().left)/view.clientWidth * 2 - 1;
      paint();
    });
    view.addEventListener('pointerleave',()=>{head=0;paint()});
  }
})();