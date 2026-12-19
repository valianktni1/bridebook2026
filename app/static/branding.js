/* Only the preview changes until the owner explicitly saves. */
(() => {
const form=document.querySelector('[data-brand-form]');
if(!form)return;
const picker=form.querySelector('[data-brand-colour]'),code=form.querySelector('[data-brand-hex]'),preview=form.querySelector('[data-brand-preview]');
function hsl(r,g,b){r/=255;g/=255;b/=255;const max=Math.max(r,g,b),min=Math.min(r,g,b),l=(max+min)/2,d=max-min;let h=0,s=0;if(d){s=l>.5?d/(2-max-min):d/(max+min);h=max===r?(g-b)/d+(g<b?6:0):max===g?(b-r)/d+2:(r-g)/d+4;h/=6;}return [h,l,s];}
function rgb(h,l,s){const f=n=>{const k=(n+h*12)%12,a=s*Math.min(l,1-l);return l-a*Math.max(-1,Math.min(k-3,9-k,1));};return [f(0),f(8),f(4)];}
function hex(parts){return '#'+parts.map(x=>Math.round(Math.max(0,Math.min(1,x))*255).toString(16).padStart(2,'0')).join('');}
function lum(parts){return parts.map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((a,x,i)=>a+x*[.2126,.7152,.0722][i],0);}
function update(value){if(!/^#[\da-f]{6}$/i.test(value)){code.setCustomValidity('Use a colour such as #a62d66.');return;}code.setCustomValidity('');picker.value=value;code.value=value;const [h,start,sat]=hsl(...value.slice(1).match(/../g).map(x=>parseInt(x,16))),s=Math.max(.12,Math.min(sat,.72));let l=start,primary=value,parts=value.slice(1).match(/../g).map(x=>parseInt(x,16)/255);while(1.05/(lum(parts)+.05)<4.5){l=Math.max(0,l-.015);parts=rgb(h,l,s);primary=hex(parts);}const tint=(light,off=0,ss=s)=>hex(rgb((h+off+1)%1,light,ss));const tokens={plum:primary,rose:tint(.91),gold:tint(.94,-.07),lilac:tint(.92,.07),sage:tint(.94,.14),paper:tint(.985,0,.22),ink:tint(.15,0,.18),muted:tint(.34,0,.13),line:tint(.85,0,.22)};Object.entries(tokens).forEach(([k,v])=>preview.style.setProperty('--'+k,v));form.querySelectorAll('[data-brand-preset]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.brandPreset===value.toLowerCase())));}
picker.addEventListener('input',()=>update(picker.value));code.addEventListener('input',()=>update(code.value));form.querySelectorAll('[data-brand-preset]').forEach(b=>b.addEventListener('click',()=>{update(b.dataset.brandPreset);form.dispatchEvent(new Event('input',{bubbles:true}));}));
const fileInput=form.querySelector('[data-brand-logo]');
const removeLogo=form.querySelector('[name=remove_logo]');
const header=preview.querySelector('header');
const original=header.firstElementChild.cloneNode(true);
let objectURL;
function showMark(){
  if(objectURL){URL.revokeObjectURL(objectURL);objectURL=null;}
  const file=fileInput.files[0];
  fileInput.setCustomValidity('');
  let mark=original.cloneNode(true);
  if(removeLogo?.checked){
    mark=document.createElement('span');
    mark.className='monogram';
    mark.textContent=header.dataset.initials;
  }else if(file){
    if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>2*1024*1024){
      fileInput.setCustomValidity('Choose a PNG, JPEG or WebP logo up to 2 MB.');
      fileInput.reportValidity();
    }else{
      objectURL=URL.createObjectURL(file);
      mark=document.createElement('img');
      mark.className='boutique-logo';mark.alt='Your logo preview';
      mark.src=objectURL;
    }
  }
  header.firstElementChild.replaceWith(mark);
}
fileInput.addEventListener('change',()=>{
  if(fileInput.files.length&&removeLogo)removeLogo.checked=false;
  showMark();
});
removeLogo?.addEventListener('change',()=>{
  if(removeLogo.checked)fileInput.value='';
  showMark();
});
update(picker.value);
})();
// Track unsaved sections, including when leaving setup via Finish later.
(() => {
 const root=document.querySelector('.setup-content');
 if(!root)return;
 const dirty=new Set();
 root.querySelectorAll('form').forEach(form=>{
  if(form.closest('.setup-next'))return;
  for(const type of ['change','input'])form.addEventListener(type,()=>dirty.add(form));
  form.addEventListener('setup-saved',()=>dirty.delete(form));
 });
 document.addEventListener('submit',event=>{
  const form=event.target;
  const other=[...dirty].find(f=>f!==form);
  if(!other)return;
  if(!form.closest('.setup-next')&&dirty.has(form)){
   if(window.confirm('Saving this section will discard changes in another section. Continue?')){
    form.dataset.discardOthers='yes';return;
   }
  }
  event.preventDefault();
  const details=other.closest('details');if(details)details.open=true;
  let warning=other.querySelector('[data-unsaved-message]');
  if(!warning){
   warning=document.createElement('p');warning.dataset.unsavedMessage='';warning.role='alert';warning.tabIndex=-1;
   warning.textContent='Please save your changes in this section before continuing.';other.prepend(warning);
  }
  warning.focus();
 },true);
 root.addEventListener('setup-saved',event=>{if(event.target.dataset.discardOthers==='yes')dirty.clear();},true);
 window.addEventListener('beforeunload',event=>{if(dirty.size){event.preventDefault();event.returnValue=true;}});
})();
