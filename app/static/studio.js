(() => {
  const one=(s,r=document)=>r.querySelector(s),all=(s,r=document)=>[...r.querySelectorAll(s)];
  function openDialog(dialog){
    if(!dialog)return;
    if(dialog.open)dialog.removeAttribute('open');
    const heading=one('h2',dialog);
    if(heading)heading.tabIndex=-1;
    dialog.showModal();
    heading?.focus({preventScroll:true});
    dialog.scrollTop=0;
    const body=one('.dialog-body',dialog);
    if(body)body.scrollTop=0;
  }
  const setup=one('.setup-index');
  if(setup)setup.open=matchMedia('(min-width:901px)').matches;
  const visit=one('#visit-details');
  if(visit){
    one('[data-prepare]',visit)?.addEventListener('click',()=>{
      const fold=one('.prep-fold',visit);
      fold.open=true;
      one('summary',fold).focus({preventScroll:true});
      fold.scrollIntoView({block:'start'});
    });
  }
  all('dialog[data-auto-open]').forEach(dialog=>{
    openDialog(dialog);
    dialog.addEventListener('close',()=>{
      const url=new URL(location.href);
      const id=url.searchParams.get('visit')||url.searchParams.get('edit');
      const prefilled=url.searchParams.has('for_bride')||url.searchParams.has('wait');
      for(const key of ['visit','edit','new','for_bride','wait','proposed','stylist','time','bride','new_bride','new_wait'])
        url.searchParams.delete(key);
      history.replaceState(null,'',url);
      if(id){
        const original=all('.calendar-event,.visit-row,.next-visit').find(a=>a.offsetWidth && new URL(a.href).searchParams.get('visit')===id);
        original?.focus({preventScroll:true});
      }
      // An edit form is tied to its original visit. Never reuse it to add a booking.
      if(prefilled||one('input[name=exclude]',dialog))location.replace(url);
    },{once:true});
  });
  // Keep only scroll offsets in this tab. Never put search terms or names in storage.
  const planner=one('.planner-scroll'),selectedDay=one('[data-studio-root]')?.dataset.selectedDate;
  if(planner&&innerWidth<1100&&selectedDay){const column=one('.planner-column[data-date=\"'+selectedDay+'\"]',planner);if(column)planner.scrollLeft=Math.max(0,column.offsetLeft-planner.querySelector('.time-ruler').offsetWidth);}

  const studio=one('[data-studio-root]');
  if(studio?.dataset.tab==='diary'){
    const posKey='diary-scroll:'+studio.dataset.studioRoot;
    const url=new URL(location.href);
    const savePosition=()=>{
      try{sessionStorage.setItem(posKey,JSON.stringify([scrollY,planner?.scrollLeft||0,planner?.scrollTop||0]));}catch{}
    };
    document.addEventListener('click',event=>{
      const a=event.target.closest('a');
      if(a&&/[?&](visit|edit|new)=/.test(a.search))savePosition();
    },true);
    document.addEventListener('submit',event=>{if(event.target.closest('dialog'))savePosition();},true);
    if(['visit','edit','notice','new'].some(k=>url.searchParams.has(k))){
      try{
        const offsets=JSON.parse(sessionStorage.getItem(posKey)||'null');
        if(offsets)window.addEventListener('load',()=>{
          window.scrollTo(0,offsets[0]);
          if(planner){planner.scrollLeft=offsets[1];planner.scrollTop=offsets[2];}
        },{once:true});
        sessionStorage.removeItem(posKey);
      }catch{}
    }
  }

  document.addEventListener('click',event=>{
    const trigger=event.target.closest('[data-open-dialog]');
    if(trigger){const dialog=document.getElementById(trigger.dataset.openDialog);if(!dialog)return;event.preventDefault();const form=one('form',dialog);if(form && trigger.classList.contains('add-time')){
        if(form.elements.exclude){location.assign(trigger.href);return;}
        form.elements.room.value=trigger.dataset.room==='all'?'any':trigger.dataset.room;
      }
      if(form){for(const [attr,name]of[['date','date'],['time','time'],['staff','staff_id']])if(trigger.dataset[attr]){const field=form.elements.namedItem(name);if(field){if(name==='time'&&field.tagName==='SELECT'&&!all('option',field).some(o=>o.value===trigger.dataset[attr]))field.add(new Option(trigger.dataset[attr],trigger.dataset[attr]));field.value=trigger.dataset[attr];}}}openDialog(dialog);form?.dispatchEvent(new CustomEvent('refresh-times'));}
    const close=event.target.closest('[data-close-dialog]');if(close){event.preventDefault();close.closest('dialog')?.close();}
    if(event.target.matches('dialog')){const b=event.target.getBoundingClientRect();if(event.clientX<b.left||event.clientX>b.right||event.clientY<b.top||event.clientY>b.bottom)event.target.close();}
    if(event.target.closest('[data-print]'))window.print();
  });
  document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){const search=one('.workspace-search input[type=search]');if(search&&!one('dialog[open]')){event.preventDefault();search.form.classList.add('searching');search.focus();}}});
  all('[data-bride-picker]').forEach(select=>{const group=one('[data-new-bride-group]',select.closest('form'));const sync=()=>{if(!group)return;group.hidden=Boolean(select.value);all('input,select,textarea',group).forEach(field=>{field.disabled=Boolean(select.value);if(['name','email','phone'].includes(field.name))field.required=!select.value;});};select.addEventListener('change',sync);sync();});
  all('form[data-staff-schedule]').forEach(form=>{const inherit=one('[name=inherit]',form);const sync=()=>all('.staff-week fieldset',form).forEach(group=>group.disabled=inherit.checked);inherit.addEventListener('change',sync);sync();});
  all('form[data-availability]').forEach(form=>{
    const slots=one('[data-slots]',form),hint=one('[data-availability-hint]',form);
    if(!slots)return;
    const next=one('[data-next-step]',form),choices=one('[data-alternatives]',form);
    const field=name=>form.elements.namedItem(name);
    let generation=0,preferred='',searchFrom='',controller;
    const dateLabel=day=>new Intl.DateTimeFormat('en-GB',{weekday:'short',day:'numeric',month:'short',year:'numeric'}).format(new Date(day+'T12:00:00'));
    function args(){
      return new URLSearchParams({date:field('date').value,type_id:field('type_id')?.value||'',
        staff_id:field('staff_id')?.value||'any',room:field('room')?.value||'any',exclude:field('exclude')?.value||''});
    }
    function action(mode){
      form.dataset.slotState=mode;
      if(!next)return;
      next.disabled=['loading','invalid'].includes(mode);
      next.textContent=({loading:'Checking…',empty:'Find next available',error:'Retry availability'})[mode]||'Continue';
    }
    async function get(params){
      const response=await fetch(form.dataset.availability+'?'+params,{credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json'}});
      if(!response.ok)throw Error();
      return response.json();
    }
    async function alternatives(){
      if(!choices || !searchFrom)return;
      const id=generation,p=args();p.set('next','1');p.set('date',searchFrom);
      choices.replaceChildren();action('loading');hint.textContent='Finding the next available dates…';
      try{
        const data=await get(p);
        if(id!==generation)return;
        hint.textContent=data.dates.length?'Choose a date below to see all its times.':'No openings through '+dateLabel(data.through)+'.';
        data.dates.forEach(item=>{
          const button=document.createElement('button');
          button.type='button';button.className='outline';button.textContent=dateLabel(item.date)+' from '+item.time;
          button.addEventListener('click',()=>{
            field('date').value=item.date;
            field('date').dispatchEvent(new Event('change',{bubbles:true}));
            hint.tabIndex=-1;hint.focus();
          });
          choices.append(button);
        });
        searchFrom=data.dates.length?data.dates[data.dates.length-1].date:data.through;action('empty');
        next.textContent='Look further ahead';
        if(searchFrom>=field('date').max){next.disabled=true;hint.textContent+=' End of the booking period.';}
        (choices.firstElementChild||field('date')).focus();
      }catch(error){
        if(id===generation){hint.textContent='Could not check later dates. Please retry.';action('empty');}
      }
    }
    form.addEventListener('find-dates',alternatives);
    async function refresh(event){
      const unavailable=event?.detail?.unavailable;
      const id=++generation,p=args(),day=p.get('date'),type=p.get('type_id');
      controller?.abort();controller=new AbortController();
      if(slots.value)preferred=slots.value;
      choices?.replaceChildren();searchFrom=day;
      slots.replaceChildren(new Option('Choose an available time',''));
      hint.classList.remove('slot-invalid');
      slots.setAttribute('aria-busy','true');action('loading');
      const request=one('[data-request-space]',form);
      if(request){
        const url=new URL(request.href);
        url.searchParams.set('body','Please add me to the cancellation list for '+(one('[name=type_id]:checked',form)?.closest('label').querySelector('strong').textContent||'a visit')+' around '+day+'.');
        request.href=url.href;
      }
      all('[data-gown-window]',form).forEach(n=>n.textContent=n.dataset.from&&n.dataset.from<=day&&day<=n.dataset.until?'Sample unavailable on this visit date — your stylist can suggest alternatives.':'');
      if(!day||!type||!field('date').validity.valid){
        slots.removeAttribute('aria-busy');action('invalid');hint.textContent='Choose a valid visit and date.';return;
      }
      hint.textContent='Checking the boutique diary…';
      try{
        const data=await get(p);if(id!==generation)return;
        if(unavailable)data.times=data.times.filter(time=>time!==unavailable);
        slots.replaceChildren(new Option(data.times.length?'Choose an available time':'No times on this date',''));
        data.times.forEach(time=>slots.add(new Option(time,time)));
        slots.value=data.times.includes(preferred)?preferred:'';
        preferred='';
        const guests=field('guests');
        let reduced=false;
        if(guests?.tagName==='SELECT'){
          const previous=guests.value;guests.replaceChildren();
          for(let n=0;n<=data.maxGuests;n++)guests.add(new Option(n===0?'Just me':n+' '+(n===1?'guest':'guests'),String(n)));
          reduced=Number(previous)>data.maxGuests;
          if(reduced){guests.add(new Option('Choose a new guest count','',false,true));guests.required=true;}
          else guests.value=previous;
        }else if(guests)guests.max=String(data.maxGuests);
        action(data.times.length?'ready':'empty');
        if(reduced)hint.classList.add('slot-invalid');
        hint.textContent=data.times.length?'UK time · Up to '+data.maxGuests+' guests.'+(reduced?' Please update your guest count.':''):'No times on this date. '+(next?'Find the next opening below or choose another date.':'Choose another date, room or stylist.');
      }catch(error){
        if(id===generation){action('error');hint.textContent='Availability could not be checked. Try again or change the date.';}
      }finally{if(id===generation)slots.removeAttribute('aria-busy');}
    }
    form.addEventListener('change',event=>{if(['date','type_id','staff_id','room'].includes(event.target.name))refresh();});
    form.addEventListener('refresh-times',refresh);
    if(!form.closest('dialog')||form.closest('dialog').open)refresh();
  });

  all('form[data-booking-flow]').forEach(form=>{
    form.noValidate=true;
    const steps=all('[data-booking-step]',form),progress=all('[data-step-jump]',form);
    const next=one('[data-next-step]',form),back=one('[data-previous-step]',form),submit=one('[data-final-submit]',form);
    let current=0;
    const slots=one('[data-slots]',form),grid=one('.time-buttons',form);
    const hint=one('[data-availability-hint]',form);
    const selected=one('.chosen-type',form),types=one('.visit-type-options',form);
    const later=one('.more-times',form),summary=one('.chosen-time',form);
    const date=form.elements.namedItem('date');
    const type=()=>one('[name=type_id]:checked',form);
    const heading=one('.slot-heading',form);
    const format=(d,short=false)=>new Intl.DateTimeFormat('en-GB',{weekday:short?'short':'long',day:'numeric',month:short?'short':'long'}).format(new Date(d+'T12:00:00'));
    const dateText=document.createElement('span');
    dateText.className='date-caption';
    date.before(dateText);
    function updateTime(){
      dateText.textContent=date.value?format(date.value):'Choose a date';
      summary.hidden=current!==0||!type()||!slots.value||!date.value;
      if(!summary.hidden){
        const [h,m]=slots.value.split(':').map(Number);
        const end=h*60+m+Number(type().dataset.minutes);
        one('span',summary).textContent=format(date.value,true);
        one('strong',summary).textContent=slots.value+' – '+String(Math.floor(end/60)).padStart(2,'0')+':'+String(end%60).padStart(2,'0');
      }
      for(const b of all('button',grid))b.setAttribute('aria-pressed',String(b.value===slots.value));
    }
    function describe(){
      const radio=type();
      if(!radio)return;
      const label=radio.closest('label');
      one('strong',selected).textContent=one('strong',label).textContent;
      one('small',selected).textContent=one('small',label).textContent;
      selected.hidden=false;
      selected.setAttribute('aria-expanded','false');
      types.hidden=true;
      const price=all('[data-visit][data-price]',form).find(n=>n.dataset.visit===radio.value);
      one('[data-summary-fee]',form).textContent=price?.value?'Fee due before confirmation · '+price.dataset.price:
        (form.dataset.autoConfirm==='1'?'Available visits are confirmed straight away.':'The boutique will confirm your request by email.')+' No payment is taken here.';
      const terms=one('[data-first-terms]',form);
      if(terms)terms.hidden=!price?.value;
    }
    selected.addEventListener('click',()=>{
      types.hidden=!types.hidden;
      selected.setAttribute('aria-expanded',String(!types.hidden));
      if(!types.hidden)type()?.focus();
    });
    // Keep the named select and the server-side recheck as the source of truth.
    function paintTimes(){
      const times=Array.from(slots.options).filter(o=>o.value);
      grid.replaceChildren();
      slots.closest('label').hidden=true;
      heading.hidden=!times.length;
      later.hidden=times.length<=8;
      const expanded=times.findIndex(o=>o.selected)>=8;
      function expand(show){
        later.textContent=show?'Fewer times':'Later times';
        later.setAttribute('aria-expanded',String(show));
        Array.from(grid.children).forEach((b,i)=>b.hidden=i>=8&&!show);
      }
      for(const option of times){
        const b=document.createElement('button');
        b.type='button';b.className='outline';b.textContent=option.text;b.value=option.value;
        b.addEventListener('click',()=>{
          slots.value=b.value;
          if(form.elements.guests.value!=='')hint.classList.remove('slot-invalid');
          slots.dispatchEvent(new Event('change',{bubbles:true}));
          if(form.elements.guests.value!=='')hint.textContent='Selected '+b.value+' UK time.';
        });
        grid.append(b);
      }
      expand(expanded);
      later.onclick=()=>{
        const show=later.getAttribute('aria-expanded')!=='true';
        expand(show);
        if(show)grid.children[8]?.focus();
      };
      updateTime();
    }
    new MutationObserver(paintTimes).observe(slots,{childList:true});
    form.addEventListener('change',e=>{
      if(e.target.name==='type_id'){describe();selected.focus({preventScroll:true});}
      if(e.target.name==='guests'&&slots.value)hint.classList.remove('slot-invalid');
      updateTime();
    });
    describe();
    paintTimes();

    function validStep(n){
      if(n===0 && form.dataset.slotState!=='ready'){
        if(current!==0)show(0);
        if(form.dataset.slotState==='empty')form.dispatchEvent(new Event('find-dates'));
        if(form.dataset.slotState==='error')form.dispatchEvent(new Event('refresh-times'));
        return false;
      }
      const invalid=all('input,select,textarea',steps[n]).find(f=>!f.disabled&&!f.checkValidity());
      if(!invalid)return true;
      if(n!==current)show(n);
      for(let el=invalid.parentElement;el&&el!==form;el=el.parentElement)if(el.tagName==='DETAILS')el.open=true;
      if(invalid===slots){
        hint.classList.add('slot-invalid');hint.textContent='Choose a time to continue.';
        one('button',grid)?.focus();
      }else{invalid.focus();invalid.reportValidity();}
      return false;
    }
    function show(n,focus=true){
      current=n;
      form.dataset.step=String(n);
      updateTime();
      steps.forEach((s,i)=>s.hidden=i!==n);
      progress.forEach((b,i)=>{b.disabled=i>n;b.classList.toggle('selected',i===n);b.setAttribute('aria-current',i===n?'step':'false');});
      back.hidden=n===0;next.hidden=n===steps.length-1;submit.hidden=n!==steps.length-1;
      const note=one('[data-current-visit]',form);
      note.textContent='';
      if(n>0){
        const v=new FormData(form),type=one('[name=type_id]:checked',form);
        const fmt=d=>d?new Intl.DateTimeFormat('en-GB',{weekday:'short',day:'numeric',month:'short',year:'numeric'}).format(new Date(d+'T12:00:00')):'Not added';
        const time=v.get('time'),[h,m]=time.split(':').map(Number),end=h*60+m+Number(type.dataset.minutes);
        const data={visit:type.closest('label').querySelector('strong').textContent,date:fmt(v.get('date')),
          time:time+'–'+String(Math.floor(end/60)).padStart(2,'0')+':'+String(end%60).padStart(2,'0'),
          stylist:form.elements.namedItem('staff_id').selectedOptions[0].textContent,
          name:v.get('name'),email:v.get('email'),phone:v.get('phone'),guests:v.get('guests'),
          wedding:v.get('wedding')?fmt(v.get('wedding')):'',budget:v.get('budget'),size:v.get('size'),style:v.get('style'),
          contact:v.get('contact_method')||'No preference',comfort:v.get('comfort'),notes:v.get('notes'),
          favourites:all('[name=dress_ids]:checked',form).map(c=>c.closest('label').querySelector('strong').textContent).join(', ')||'Open to ideas'};
        if(n===1)note.textContent=data.date+' · '+data.time;
        all('[data-review]',form).forEach(node=>{
          const text=data[node.dataset.review]||'';
          node.textContent=text;
          node.hidden=node.previousElementSibling.hidden=!text.trim();
        });
      }
      if(focus){
        const heading=one('h2',steps[n]);heading.focus({preventScroll:true});
        steps[n].scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
      }
    }
    next.addEventListener('click',()=>{if(validStep(current))show(current+1);});
    back.addEventListener('click',()=>show(Math.max(0,current-1)));
    progress.forEach(b=>b.addEventListener('click',()=>{if(Number(b.dataset.stepJump)<current)show(Number(b.dataset.stepJump));}));
    all('[data-edit-step]',form).forEach(b=>b.addEventListener('click',()=>show(Number(b.dataset.editStep))));
    form.addEventListener('submit',event=>{
      for(let n=0;n<=current;n++)if(!validStep(n)){event.preventDefault();event.stopImmediatePropagation();return;}
      if(current<steps.length-1){event.preventDefault();event.stopImmediatePropagation();show(current+1);}
    });
    form.addEventListener('slot-conflict',()=>{
      show(0,false);
      const lost=slots.value;
      slots.value='';
      const suggest=new MutationObserver(()=>{
        if(slots.hasAttribute('aria-busy'))return;
        suggest.disconnect();
        const asMinutes=t=>Number(t.slice(0,2))*60+Number(t.slice(3));
        const buttons=all('button',grid).sort((a,b)=>Math.abs(asMinutes(a.value)-asMinutes(lost))-Math.abs(asMinutes(b.value)-asMinutes(lost)));
        if(!buttons.length){
          if(form.dataset.slotState==='empty')form.dispatchEvent(new Event('find-dates'));
          return;
        }
        if(buttons[0].hidden)later.click();
        hint.textContent='Closest available times: '+buttons.slice(0,3).map(b=>b.value).join(', ')+'. Choose a new time to continue.';
        hint.classList.add('slot-invalid');
      });
      suggest.observe(slots,{attributes:true,childList:true});
      form.dispatchEvent(new CustomEvent('refresh-times',{detail:{unavailable:lost}}));
    });
    form.classList.add('wizard-ready');show(0,false);
  });
  // Keep the original inputs and selected files when a setup/settings save fails.
  all('.setup-content form, [data-setup-save]').forEach(form=>form.setAttribute('data-enhanced',''));
  document.addEventListener('submit',async event=>{
    const form=event.target;if(!form.matches('form[data-enhanced]')||event.defaultPrevented)return;event.preventDefault();if(form.dataset.saving==='true')return;
    if(form.dataset.confirm&&!window.confirm(form.dataset.confirm))return;
    all('[data-field-error]',form).forEach(node=>node.remove());all('[aria-invalid="true"]',form).forEach(node=>node.removeAttribute('aria-invalid'));
    const data=new FormData(form);if(event.submitter?.name)data.append(event.submitter.name,event.submitter.value);
    let alert=one('.form-alert',form);if(!alert){alert=document.createElement('div');alert.className='form-alert';alert.setAttribute('role','alert');form.prepend(alert);}alert.hidden=true;form.dataset.saving='true';form.setAttribute('aria-busy','true');const buttons=all('button[type=submit],button:not([type])',form);buttons.forEach(b=>b.disabled=true);
    try{const response=await fetch(form.getAttribute('action')||location.href,{method:'POST',body:data,credentials:'same-origin',headers:{Accept:'application/json'}});if(response.redirected){if(response.ok)form.dispatchEvent(new Event('setup-saved'));location.assign(response.url);return;}let result;try{result=await response.json();}catch{result={error:'The request could not be completed. Reload the page and check your sign-in.'};}if(!response.ok){const error=Error(result.error||result.detail||'Please check the details and try again.');error.field=result.field;throw error;}form.dispatchEvent(new Event('setup-saved'));location.reload();
    }catch(error){
      if(form.hasAttribute('data-booking-flow')&&/no longer available|already a visit for this bride/i.test(error.message)){
        form.dispatchEvent(new Event('slot-conflict'));
      }
      alert.textContent=error instanceof TypeError?'The connection was interrupted. Check your diary before sending again, in case the change was saved.':error.message;alert.hidden=false;alert.tabIndex=-1;const field=error.field?form.elements.namedItem(error.field):null;if(field?.focus){field.setAttribute('aria-invalid','true');const note=document.createElement('span');note.className='field-error';note.dataset.fieldError='';note.textContent=error.message;field.after(note);field.focus();field.scrollIntoView({block:'center'});}else{alert.focus();alert.scrollIntoView({block:'nearest'});}}finally{form.dataset.saving='false';form.removeAttribute('aria-busy');buttons.forEach(b=>b.disabled=false);}
  });
})();
