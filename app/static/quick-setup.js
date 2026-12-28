(() => {
  const root = document.querySelector('[data-quick-setup]');
  if (!root) return;
  const welcome = root.querySelector('#signup-welcome');
  if(welcome && typeof welcome.showModal==='function'){
    // Without JS the open dialog stays in the page and the native button works.
    welcome.removeAttribute('open');
    welcome.showModal();
    welcome.addEventListener('close',()=>{
      const heading=root.querySelector('.qs-head h1');
      heading.tabIndex=-1;
      heading.focus({preventScroll:true});
    },{once:true});
    window.addEventListener('pageshow',event=>{
      if(event.persisted && welcome.open)welcome.close();
    });
  }
  const form = root.querySelector('[data-profile],[data-hours]');
  if (!form) return;
  const field = key => form.elements.namedItem(key);
  let edited = false;
  form.addEventListener('input', () => edited=true);
  form.addEventListener('setup-saved', () => edited=false);
  root.querySelector('.qs-head form').addEventListener('submit', e => {
    if (edited && !window.confirm('Leave this screen without saving your latest edits? Previous steps are saved.')) {
      e.preventDefault();
      return;
    }
    edited=false;
  });
  window.addEventListener('beforeunload', e => {
    if(edited) { e.preventDefault(); e.returnValue=true; }
  });

  if(form.hasAttribute('data-hours')){
    const days = Array.from(form.querySelectorAll('[data-day]'), row => {
      const [open,from,to]=row.querySelectorAll('input');
      const times=row.querySelector('.qs-times');
      const refresh=() => {
        times.hidden=!open.checked;
        row.querySelector('[data-closed]').hidden=open.checked;
        from.disabled=to.disabled=!open.checked;
      };
      open.addEventListener('change',refresh);
      row.addEventListener('input',()=>{
        row.removeAttribute('data-imported');
        row.querySelector('[data-found]')?.remove();
      });
      refresh();
      return {row,open,from,to,refresh};
    });
    const repeat=form.querySelector('[data-repeat]');
    repeat.hidden=false;
    repeat.addEventListener('click',()=>{
      const active=days.filter(d=>d.open.checked);
      if(active.length<2) return;
      if(!confirm('Copy '+active[0].from.value+' to '+active[0].to.value+' across all open days?')) return;
      for(const item of active.slice(1)){
        item.from.value=active[0].from.value;
        item.to.value=active[0].to.value;
        item.row.removeAttribute('data-imported');
        item.row.querySelector('[data-found]')?.remove();
      }
      edited=true;
    });
    const revert=form.querySelector('[data-revert]');
    if(revert){
      revert.hidden=false;
      revert.addEventListener('click',()=>{
        for(const d of days){
          const [a,b,open]=d.row.dataset.previous.split(' ');
          d.open.checked=open==='1';
          d.from.value=a; d.to.value=b;
          d.row.removeAttribute('data-imported');
          d.row.querySelector('[data-found]')?.remove();
          d.refresh();
        }
        edited=true;
        revert.parentElement.textContent='Your previous hours are shown. Check them before saving.';
      });
    }
    return;
  }

  const site=field('website'), find=form.querySelector('[data-find]');
  const status=form.querySelector('[data-result]'), choices=form.querySelector('[data-suggestions]');
  const mark=form.querySelector('[data-mark]'), initial=mark.firstElementChild.cloneNode(true);
  const title=form.querySelector('[data-title]'), swatch=form.querySelector('[data-swatch]');
  const logoChoice=form.querySelector('[data-logo-choice]');
  const filled=new Map();
  let request, localLogo, attempted=site.value.trim();
  function preview(){
    title.textContent=field('name').value;
    const colour=field('colour').value;
    const rgb=colour.match(/[a-f0-9]{2}/gi).map(v=>parseInt(v,16)/255)
      .map(v=>v<.04045?v/12.92:((v+.055)/1.055)**2.4);
    swatch.style.backgroundColor=colour;
    swatch.style.color=(.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2])>.179?'#000':'#fff';
    const source=localLogo||(field('use_logo').checked && field('site_logo').value?'data:image/png;base64,'+field('site_logo').value:'');
    if(source){
      const img=document.createElement('img');
      img.src=source;img.alt='Boutique logo preview';mark.replaceChildren(img);
    } else {
      const copy=initial.cloneNode(true);
      if(copy.classList.contains('monogram'))copy.textContent=title.textContent.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join('').toUpperCase();
      mark.replaceChildren(copy);
    }
  }
  function clear(){
    request?.abort(); request=null;
    find.disabled=false;find.textContent='Find details';
    for(const [key,old] of filled){
      if(field(key).value===old.suggested)field(key).value=old.original;
    }
    filled.clear();
    for(const name of ['source','site_hours','check_days','site_logo']) field(name).value='';
    field('use_logo').checked=false;
    choices.hidden=logoChoice.hidden=true;choices.replaceChildren();
    status.textContent='Leave blank to enter your details yourself.';
    preview();
  }
  site.addEventListener('input',()=>{clear();attempted='';});
  site.addEventListener('change',()=>{
    if(!request && site.value.trim() && attempted!==site.value.trim())find.click();
  });
  field('name').addEventListener('input',preview);
  field('colour').addEventListener('input',preview);
  field('use_logo').addEventListener('change',preview);
  field('logo').addEventListener('change',()=>{
    if(localLogo)URL.revokeObjectURL(localLogo);
    const file=field('logo').files[0];
    localLogo=file?URL.createObjectURL(file):null;
    field('logo').setCustomValidity(file && (file.size>2097152||!['image/jpeg','image/png','image/webp'].includes(file.type))?'Use a PNG, JPG or WebP up to 2 MB.':'');
    field('use_logo').disabled=!!file;
    preview();
  });
  find.hidden=false;
  site.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();find.click();}});
  find.addEventListener('click',async()=>{
    if(!site.value.trim()){status.textContent='Enter your website or continue with your details below.';site.focus();return;}
    clear();
    attempted=site.value.trim();
    const ctrl=new AbortController(); request=ctrl;
    const timeout=setTimeout(()=>ctrl.abort(),14000);
    const body=new FormData();
    body.set('csrf',field('csrf').value);body.set('website',site.value);
    status.textContent='Looking for boutique details… You can keep typing.';
    find.disabled=true;find.textContent='Looking…';
    try{
      const resp=await fetch(form.dataset.lookup,{method:'POST',body,signal:ctrl.signal,headers:{Accept:'application/json'}});
      const result=await resp.json();
      if(request!==ctrl) return;
      if(!resp.ok){status.textContent=result.error||'Check the website address or continue by hand.';return;}
      const found=[];
      for(const [name,label] of Object.entries({name:'boutique name',phone:'phone',address:'address',email:'contact email',colour:'colour'})){
        const input=field(name),value=result[name];
        if(!value||input.value===value)continue;
        const apply=()=>{
          filled.set(name,{suggested:value,original:input.value});
          input.value=value;edited=true;preview();
        };
        if(!input.value || (name==='colour' && input.value==='#563b50' && input.value===input.defaultValue)){
          apply();
        } else {
          const button=document.createElement('button');
          button.type='button';button.className='outline';button.textContent='Use '+label+' · '+value;
          button.addEventListener('click',()=>{apply();button.remove();choices.hidden=!choices.childElementCount;});
          choices.append(button);choices.hidden=false;
        }
        found.push(label);
      }
      if(result.logo){
        field('site_logo').value=result.logo;
        field('use_logo').checked=initial.tagName!=='IMG';
        logoChoice.hidden=false;
        found.push('logo');
      }
      field('source').value=site.value;
      field('site_hours').value=JSON.stringify(result.hours||{});
      field('check_days').value=(result.check||[]).join(',');
      if(Object.keys(result.hours||{}).length) found.push('opening hours for the next step');
      if(result.check?.length)found.push('days to double-check');
      status.textContent=found.length?'Found '+found.join(', ')+'. Review before saving.':'We couldn’t find any new details. Check the fields below and carry on.';
      if(found.length)edited=true;
      preview();
    }catch{
      if(request===ctrl)status.textContent='We couldn’t read that site. Enter your details below or try another page.';
    }finally{
      clearTimeout(timeout);
      if(request===ctrl){request=null;find.disabled=false;find.textContent='Find details';}
    }
  });
  form.addEventListener('submit',e=>{
    if(site.value.trim() && attempted!==site.value.trim()){e.preventDefault();find.click();site.focus();return;}
    if(request){
      e.preventDefault();status.textContent='Still looking. Wait a moment, or clear the website to skip the search.';
      site.focus();
    }
  });
  preview();
})();
