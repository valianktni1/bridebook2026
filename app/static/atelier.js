// Progressive enhancements. Only the colour preference is stored on the device.
(() => {
  const one = (q, host = document) => host.querySelector(q);
  const all = (q, host = document) => [...host.querySelectorAll(q)];
  const element = (tag, label = '') => {
    const el = document.createElement(tag);
    el.textContent = label;
    return el;
  };
  const button = (text, action) => {
    const b = element('button', text);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  };
  function theme(){
    if (!one('.workspace')) return;
    const key = 'ivory-appearance';
    const toggle = button('', () => {
      apply(!document.body.classList.contains('evening'));
      try { localStorage.setItem(key, document.body.classList.contains('evening')?'dark':'light'); } catch {}
    });
    function apply(dark) {
      document.body.classList.toggle('evening',dark);
      toggle.textContent = dark ? 'Light mode' : 'Dark mode';
    }
    toggle.className='mode-switch';
    let dark=false;
    try { dark=localStorage.getItem(key)==='dark'; } catch {}
    apply(dark);
    one('.nav-drawer nav')?.append(toggle);
  }

  function setupBooking(form){
    const get = key => form.elements.namedItem(key);
    const day=get('date'), strip=one('.availability-days',form);
    if (!day || !get('type_id') || !strip) return;
    const fmt = (d,opt) => new Date(d+'T12:00:00Z').toLocaleDateString('en-GB',{...opt,timeZone:'UTC'});
    const plus = (s,n) => new Date(Date.parse(s+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
    const [prev,next]=all('button',strip);
    const title=one('strong',strip), days=one('.day-options',strip);
    let first=day.value, pending;
    async function dates(start){
      if (!start || start<day.min || start>day.max) return;
      first=start;
      pending?.abort();
      const task = new AbortController();
      pending=task;
      const query=new URLSearchParams({date:first,week:1,type_id:get('type_id').value,staff_id:get('staff_id').value});
      title.textContent='Checking dates…';
      days.replaceChildren();
      strip.hidden=false;
      prev.disabled=first<=day.min;
      next.disabled=plus(first,7)>day.max;
      try {
        const res=await fetch(form.dataset.availability+'?'+query,{signal:task.signal,cache:'no-store'});
        if(!res.ok) throw Error();
        const result=await res.json();
        if (pending!==task) return;
        const month=d=>fmt(d,{month:'short',year:'numeric'});
        const last=result.days.at(-1)?.day||first;
        title.textContent=month(first)===month(last)?fmt(first,{month:'long',year:'numeric'}):month(first)+' – '+month(last);
        for (const opt of result.days){
          const b=button('',()=>{
            day.value=opt.day;
            day.dispatchEvent(new Event('change',{bubbles:true}));
          });
          b.append(element('span',fmt(opt.day,{weekday:'short'})),element('b',String(Number(opt.day.slice(8)))));
          b.setAttribute('aria-label',fmt(opt.day,{weekday:'long',day:'numeric',month:'long'})+(opt.free?' · available':' · unavailable'));
          b.setAttribute('aria-pressed',String(day.value===opt.day));
          b.dataset.date=opt.day;
          b.disabled=!opt.free;
          days.append(b);
        }
      } catch(e) {
        if(!task.signal.aborted) strip.hidden=true;
      }
    }
    prev.onclick=()=>dates(plus(first,-7)<day.min?day.min:plus(first,-7));
    next.onclick=()=>dates(plus(first,7));
    form.addEventListener('change', e=>{
      if(e.target===day && one('[data-date="'+day.value+'"]',days)){
        for(const b of days.children)b.setAttribute('aria-pressed',String(b.dataset.date===day.value));
      }else if(['date','type_id','staff_id'].includes(e.target.name))dates(day.value);
    });
    dates(day.value);
    const join=one('[data-wait-open]',form), dlg=one('#join-queue');
    if(join && dlg && dlg.showModal) {
      join.hidden=false;
      one('[data-request-space]',form).hidden=true;
      join.onclick=()=>{
        const f=one('form[method=post]',dlg).elements;
        f.type_id.value=get('type_id').value;
        f.guests.value=get('guests').value||'0';
        f.from_date.value=day.value;
        f.to_date.value=day.value;
        one('[data-wait-info]',dlg).textContent=one('.chosen-type strong',form).textContent+' · '+get('guests').selectedOptions[0].textContent;
        dlg.showModal();
      };
    }
    const time=one('[data-slots]',form);
    const grid=one('.time-buttons',form);
    const toggle=one('.more-times',form);
    const period=element('div');
    period.className='periods';
    grid.before(period);
    function periods(){
      const opts=all('button',grid);
      period.replaceChildren();
      if(!opts.some(b=>b.value<'12:00') || !opts.some(b=>b.value>='12:00'))return;
      toggle.hidden=true;
      for(const b of opts)b.hidden=false;
      for(const [title,part] of [['All times',0],['Morning',1],['Afternoon',2]]){
        const pick=button(title,()=>{
          for(const b of opts)b.hidden=part===1?b.value>='12:00':part===2?b.value<'12:00':false;
          for(const b of period.children)b.setAttribute('aria-pressed',String(pick===b));
          toggle.hidden=true;
          pick.focus({preventScroll:true});
        });
        pick.setAttribute('aria-pressed',String(!part));
        period.append(pick);
      }
    }
    new MutationObserver(periods).observe(grid,{childList:true});
    periods();
    const recap=element('div');
    recap.className='recap';
    one('.booking-stepper',form).after(recap);
    const summary=()=>{
      recap.hidden=!time.value || form.dataset.step!=='1';
      recap.textContent=[one('.chosen-type strong',form)?.textContent,day.value&&fmt(day.value,{weekday:'short',month:'short',day:'numeric'}),time.value,get('staff_id').selectedOptions[0]?.textContent,get('guests').selectedOptions[0]?.textContent].join(' · ');
    };
    new MutationObserver(summary).observe(form,{attributes:true,attributeFilter:['data-step']});
    form.addEventListener('change',summary);
    summary();
  }

  function collection(filters){
    const cards=all('.dress-card[data-gown]');
    const query=one('[data-query]',filters),price=one('[data-budget]',filters);
    const ready=one('[data-ready]',filters), loved=one('[data-loved]',filters);
    const choices=all('select',filters);
    const gallery=element('dialog');
    gallery.className='zoom-view';
    document.body.append(gallery);
    function show(card){
      const d=card.dataset;
      const close=button('Close',()=>gallery.close());
      gallery.replaceChildren(close);
      const img=one('img',card);
      if(img)gallery.append(img.cloneNode());
      gallery.append(element('h2',d.gown),element('p',[d.designer,d.shape,d.fit&&'Size '+d.fit].filter(Boolean).join(' · ')),
        element('p',d.description),element('p',[
          Number(d.price)>0?(Number(d.price)/100).toLocaleString('en-GB',{style:'currency',currency:'GBP'}):'Price on request',
          d.available==='1'?'Sample available':'Sample unavailable'
        ].join(' · ')));
      const related=cards.filter(other=>other!==card&&other.dataset.available==='1').map(other=>{
        const v=other.dataset;
        return [other,3*Number(d.shape&&d.shape===v.shape||false)+2*Number(d.designer&&d.designer===v.designer||false)+Number(d.fit&&d.fit===v.fit||false)];
      }).filter(pair=>pair[1]).sort((a,b)=>b[1]-a[1]).slice(0,3);
      if(related.length){
        gallery.append(element('h3','Similar gowns to try'));
        for(const [other] of related)gallery.append(button(other.dataset.gown,()=>show(other)));
      }
      if(!gallery.open)gallery.showModal();
      gallery.scrollTop=0;
      close.focus({preventScroll:true});
    }
    for(const card of cards){
      const opener=button('Quick view',()=>show(card));
      opener.className='outline quick-look';
      one('h2,h3',card)?.after(opener);
      const photo=one('img',card);
      if(photo)photo.onclick=()=>show(card);
    }
    for(const sel of choices){
      const values=[...new Set(cards.map(c=>c.dataset[sel.dataset.choice]).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
      for(const value of values)sel.add(new Option(value,value));
    }
    function filter(){
      let count=0;
      const term=query.value.trim().toLowerCase();
      for(const card of cards){
        const d=card.dataset;
        card.hidden= ![d.gown,d.description,d.designer,d.shape].join(' ').toLowerCase().includes(term) ||
          (ready.checked && d.available!=='1') || (loved?.checked && d.favourite!=='1') ||
          (price.value!=='' && (!Number(d.price)||Number(d.price)>Number(price.value)*100)) ||
          choices.some(s=>s.value && s.value!==d[s.dataset.choice]);
        if(!card.hidden)count++;
      }
      one('output',filters).textContent=count+' of '+cards.length+' gowns';
    }
    filters.oninput=filter;
    filters.onchange=filter;
    one('button',filters).onclick=()=>{
      for(const input of [query,price,...choices])input.value='';
      ready.checked=false;
      if(loved)loved.checked=false;
      filter();
    };
    if(loved)one('[data-my-list]')?.addEventListener('click',()=>{loved.checked=cards.some(c=>c.dataset.favourite==='1');filter();});
    filters.hidden=cards.length===0;
    filter();
  }

  function diary(){
    const controls=one('.diary-controls');
    if(!controls || !one('.diary-main'))return;
    let point=null;
    const board=one('.diary-main');
    board.addEventListener('touchstart',e=>{
      point=e.touches.length===1 && !e.target.closest('a,button,select,input,.planner-scroll,.date-strip')?e.touches[0]:null;
    },{passive:true});
    board.addEventListener('touchend',e=>{
      if(!point || e.touches.length)return;
      const dx=e.changedTouches[0].clientX-point.clientX,dy=e.changedTouches[0].clientY-point.clientY;
      point=null;
      if(Math.abs(dx)>80 && Math.abs(dx)>Math.abs(dy)*2)one(dx>0?'[aria-label="Previous diary period"]':'[aria-label="Next diary period"]',controls)?.click();
    },{passive:true});
  }
  function protectDraft(form){
    let dirty=false;
    function warn(e){if(dirty){e.preventDefault();e.returnValue='';}}
    form.addEventListener('input',()=>dirty=true);
    window.addEventListener('beforeunload',warn);
    form.addEventListener('submit',event=>queueMicrotask(()=>{if(!event.defaultPrevented)dirty=false;}));
    form.addEventListener('reset',()=>dirty=false);
  }
  theme();
  diary();
  all('form[data-booking-flow]').forEach(setupBooking);
  all('.gown-filters').forEach(collection);
  all('.setup-content form:not([data-enhanced]),#join-queue form[method=post]').forEach(protectDraft);
  for(const img of all('img[data-zoom]')){
    if(img.hidden)continue;
    const opener=button('',()=>{
      const viewer=element('dialog');
      viewer.className='zoom-view';
      viewer.append(button('Close',()=>viewer.close()),img.cloneNode());
      viewer.onclose=()=>viewer.remove();
      document.body.append(viewer);
      viewer.showModal();
    });
    img.replaceWith(opener);
    opener.className='image-opener';
    opener.append(img);
  }
  for(const copy of all('[data-copy-return]'))copy.onclick=async()=>{
    try {
      await navigator.clipboard.writeText(copy.dataset.copyReturn);
      copy.textContent='Setup link copied';
    }catch{
      const field=element('input');
      field.value=copy.dataset.copyReturn;
      field.readOnly=true;
      copy.replaceWith(field);
      field.select();
    }
  };
})();
