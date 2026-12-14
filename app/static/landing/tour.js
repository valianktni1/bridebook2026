// Boutique cookies stay scoped to /shop. A failed check leaves the public page usable.
fetch('/shop?landing=1', {cache:'no-store', redirect:'error'})
  .then(response => response.ok ? response.json() : null)
  .then(data => {
    if (data?.resume && !location.hash && window.scrollY === 0) location.replace('/shop');
  })
  .catch(() => {});

const motion=document.querySelector('#motion'),scene=document.querySelector('.scene');
motion.onclick=()=>{let pause=scene.style.animationPlayState!=='paused';scene.style.animationPlayState=pause?'paused':'running';motion.textContent=pause?'Play':'II';motion.setAttribute('aria-label',pause?'Pause motion':'Play motion')};
const shot=document.querySelector('.stage img'),src=[shot.src,'/static/landing/brides.webp','/static/landing/prep.webp'],buttons=document.querySelectorAll('.options button');
buttons.forEach((b,i)=>b.onclick=()=>{buttons.forEach(x=>x.setAttribute('aria-pressed',x===b));shot.src=src[i];shot.alt=b.querySelector('strong').textContent+' in the sample boutique';if(!matchMedia('(prefers-reduced-motion: reduce)').matches)shot.animate([{opacity:.4,transform:'translateY(9px)'},{opacity:1,transform:'none'}],{duration:380})})
