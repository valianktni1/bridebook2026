// Default for all shops. Classic layout is a per-tab fallback. No personal or appointment data in storage.
(() => {
  const root = document.querySelector('[data-studio-root]');
  if (!root) return;
  const {studioRoot, tab, today, selectedDate, start} = root.dataset;
  const key = 'boutique-layout:' + studioRoot;
  const url = new URL(location.href);
  const preference = url.searchParams.get('studio_preview');
  let classic = preference === '0';
  try {
    if (preference === '0') sessionStorage.setItem(key, 'classic');
    else if (preference === '1') sessionStorage.removeItem(key);
    else classic = sessionStorage.getItem(key) === 'classic';
    if (preference !== null) {
      url.searchParams.delete('studio_preview');
      history.replaceState(history.state, '', url);
    }
  } catch { /* Storage may be disabled. Keep the new workspace as default. */ }
  const toggle = document.createElement('a');
  toggle.textContent = classic ? 'New layout' : 'Classic layout';
  toggle.className = 'exit-preview';
  const destination = new URL(url);
  destination.searchParams.set('studio_preview', classic ? '1' : '0');
  toggle.href = destination.href;
  document.querySelector('.topbar')?.append(toggle);
  if (classic) {
    document.querySelector('.nav-drawer nav')?.append(toggle);
    return;
  }

  const find = (s, el = root) => el.querySelector(s);
  function node(tag, text, name = '') {
    const el = document.createElement(tag);
    el.className = name;
    el.textContent = text;
    return el;
  }
  function button(text, fn) {
    const b = node('button', text, 'outline compact');
    b.type = 'button';
    b.addEventListener('click', fn);
    return b;
  }
  document.body.classList.add('boutique-preview');
  const titles={overview:'Your day',diary:matchMedia('(max-width:760px)').matches?'Diary':'Appointment diary',brides:'Brides',dresses:'Dress collection',
    waitlist:'Waiting list',messages:'Messages',settings:'Boutique settings',website:'Website booking form',invoices:'Invoices'};
  find('.studio-heading h1').textContent=titles[tab];
  const drawer=document.querySelector('.nav-drawer');
  const menu=find('nav',drawer);
  const more=node('details','','more-links');
  more.append(node('summary','More'));
  const icons={overview:'home',diary:'calendar',brides:'users',dresses:'dress',waitlist:'clock',messages:'mail'};
  function icon(name){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('aria-hidden','true');
    svg.setAttribute('viewBox','0 0 24 24');
    const use=document.createElementNS(svg.namespaceURI,'use');
    use.setAttribute('href','/static/icons.svg#'+name);
    svg.append(use);
    return svg;
  }
  for(const link of [...menu.children]){
    const section=link.dataset.section;
    if(icons[section]){
      link.textContent=({diary:'Diary',dresses:'Gowns'})[section]||titles[section];
      link.prepend(icon(icons[section]));
    }else if(link.matches('a'))more.append(link);
  }
  const exportLink=find('.export-link');
  if(exportLink)more.append(exportLink.cloneNode(true));
  const help=node('a','Help and guides');
  help.href=studioRoot+'?tab=overview#help';
  more.append(help,toggle);
  const version=document.querySelector('.topbar .version');
  if(version)more.append(version);
  if(find('.selected',more))more.open=true;
  menu.prepend(node('span','Workspace','nav-title'));
  menu.append(more);
  const search=document.querySelector('.workspace-search');
  if(search){
    const input=find('[type=search]',search);
    const opener=button('',()=>{
      search.classList.toggle('searching');
      if(search.classList.contains('searching'))input.focus();
    });
    opener.setAttribute('aria-label','Search appointments');
    opener.append(icon('search'));
    document.querySelector('.sidebar').prepend(opener);
    opener.className='search-toggle';
    search.prepend(icon('search'));
    search.addEventListener('keydown',e=>{
      if(e.key==='Escape'){search.classList.remove('searching');opener.focus();}
    });
    find('.heading-actions').prepend(search);
  }
  const nav=node('nav','','quick-nav');
  nav.setAttribute('aria-label','Boutique shortcuts');
  for(const [id,label] of [['overview','Today'],['diary','Diary'],['add','New appointment'],['brides','Brides']]){
    const link=node('a',id==='add'?'':label);
    link.href=studioRoot+'?tab='+(id==='add'?'diary&new=1&date='+selectedDate:id);
    link.prepend(icon(icons[id]||'plus'));
    if(id===tab)link.setAttribute('aria-current','page');
    if(id==='add'){
      link.setAttribute('aria-label',label);
      if(find('#visit-editor')&&!find('#visit-editor input[name=exclude]'))link.dataset.openDialog='visit-editor';
      if(!['overview','diary'].includes(tab)){
        const add=link.cloneNode(true);
        add.className='button outline desktop-add';
        add.textContent=label;
        find('.heading-actions').append(add);
      }
    }
    nav.append(link);
  }
  const menuButton=button('More',()=>{
    if(drawer.open){
      drawer.open=false;
      menuButton.focus();
      return;
    }
    drawer.open=true;
    more.open=true;
    drawer.scrollIntoView({block:'start'});
    find('summary',drawer).focus();
  });
  menuButton.prepend(icon('settings'));
  nav.append(menuButton);
  menuButton.setAttribute('aria-expanded','false');
  drawer.addEventListener('toggle',()=>menuButton.setAttribute('aria-expanded',String(drawer.open)));
  root.append(nav);
  const compact=matchMedia('(max-width: 1000px)');
  function resizeMenu(){drawer.open=!compact.matches;}
  resizeMenu();
  const phone=matchMedia('(max-width:760px)');
  function screenChanged(){
    if(tab==='diary')find('.studio-heading h1').textContent=phone.matches?'Diary':'Appointment diary';
    search?.classList.remove('searching');
  }
  phone.addEventListener('change',screenChanged);
  compact.addEventListener('change',resizeMenu);
  if(tab==='overview'&&location.hash==='#help'){
    find('#help').open=true;
    find('#help').scrollIntoView();
  }

  const picker=find('#visit-editor [data-bride-picker]');
  if(picker){
    const form=picker.form,f=form.elements;
    const search=node('input','');
    search.type='search';
    search.placeholder='Find an existing bride by name or email';
    search.setAttribute('aria-label',search.placeholder);
    search.autocomplete='off';
    const matches=node('div','','bride-results');
    matches.setAttribute('aria-live','polite');
    const choice=node('div','','bride-choice');
    const label=picker.closest('label'),group=find('[data-new-bride-group]',form);
    const name=f.namedItem('name');
    const add=button('Add new bride',()=>select('',true));
    label.before(node('h3','1. Bride'),search,matches,add,choice);
    label.hidden=true;
    function select(value,creating=false){
      picker.value=value;
      picker.dispatchEvent(new Event('change',{bubbles:true}));
      matches.replaceChildren();
      choice.replaceChildren();
      const selected=Boolean(value)||creating;
      search.hidden=add.hidden=selected;
      search.required=!selected;
      search.value='';
      group.hidden=!creating;
      group.querySelectorAll('input,select,textarea').forEach(el=>el.disabled=!creating);
      if(selected){
        choice.append(node('strong',creating?'New bride':picker.selectedOptions[0].text),button('Change',()=>{
          select('');search.focus();
        }));
        if(creating)name.focus();
      }
      review();
    }
    search.addEventListener('input',()=>{
      const q=search.value.trim().toLowerCase();
      matches.replaceChildren();
      if(!q)return;
      const list=Array.from(picker.options).filter(o=>o.value&&o.text.toLowerCase().includes(q));
      for(const option of list.slice(0,6))matches.append(button(option.text,()=>{
        select(option.value);find('button',choice).focus();
      }));
      if(!list.length)matches.textContent='No matches. Check the spelling or add a new bride.';
    });
    search.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();find('button',matches)?.focus();}});
    form.addEventListener('submit',e=>{
      if(!picker.value&&group.hidden){
        e.preventDefault();search.focus();matches.textContent='Select a bride or choose Add new bride.';
      }
    });
    f.type_id.closest('.form-grid').before(node('h3','2. Date and time'));
    const summary=node('p','','visit-review');
    summary.setAttribute('aria-live','polite');
    f.notes.closest('label').before(node('h3','3. Review appointment'),summary);
    const slot=node('small','','slot-note');
    find('.dialog-heading',form.closest('dialog')).firstElementChild.append(slot);
    function review(){
      const info=[f.date.value.split('-').reverse().join('/'),f.time.value||'Choose a time',
        f.staff_id.selectedOptions[0]?.text,f.room.selectedOptions[0]?.text].filter(Boolean);
      slot.textContent=info.join(' · ');
      summary.textContent=[picker.value?picker.selectedOptions[0].text:group.hidden?'':name.value,
        f.type_id.selectedOptions[0]?.text,...info,f.status.selectedOptions[0]?.text].filter(Boolean).join(' · ');
    }
    form.addEventListener('input',review);
    form.addEventListener('change',review);
    new MutationObserver(review).observe(f.time,{childList:true,attributes:true});
    select(picker.value);
  }

  const journey = find('#bride-editor select[name=journey]');
  if (journey) {
    const steps = node('ol','','journey-strip');
    journey.closest('form').querySelector('.dialog-body').prepend(steps);
    function paint() {
      steps.replaceChildren();
      for (const option of journey.options) {
        const item = node('li',option.text);
        if (option.selected) item.setAttribute('aria-current','step');
        steps.append(item);
      }
    }
    journey.addEventListener('change',paint);
    paint();
  }

  const notes = find('#visit-details textarea[name=staff_notes]');
  if (notes) {
    const panel = node('section','','consultation');
    panel.append(node('h3','Consultation'),node('p','Record each reaction in private visit notes. Save visit preparation when finished.'));
    const gown = node('input','');
    gown.placeholder = 'Designer and gown';
    gown.setAttribute('aria-label','Designer and gown');
    const suggestions = node('datalist','');
    suggestions.id = 'shortlisted-gowns';
    for (const name of root.querySelectorAll('.brief-dresses div span strong:first-child'))
      suggestions.append(new Option(name.textContent,name.textContent));
    gown.setAttribute('list', suggestions.id);
    panel.append(gown,suggestions);
    const reactions = node('div','','reactions');
    const feedback = node('small','');
    feedback.setAttribute('role','status');
    for (const choice of ['Loved it','Maybe','Not for me','The one']) {
      reactions.append(button(choice,()=>{
        const name = gown.value.trim();
        if (!name) { feedback.textContent = 'Enter a dress first.'; gown.focus(); return; }
        const result = [notes.value,name+' — '+choice].filter(Boolean).join('\n');
        if (result.length>5000) { feedback.textContent='Notes are full. Shorten them before adding a reaction.'; return; }
        notes.value = result;
        notes.dispatchEvent(new Event('input',{bubbles:true}));
        feedback.textContent = name+' — '+choice+' added. Save visit preparation to keep it.';
        gown.value = '';
        gown.focus();
      }));
    }
    gown.addEventListener('keydown',e=>{if(e.key==='Enter') e.preventDefault();});
    panel.append(reactions,feedback);
    panel.hidden = true;
    notes.closest('label').before(panel);
    const launch = button('Start consultation',()=>{
      find('.prep-fold').open=true;
      panel.hidden = false;
      panel.scrollIntoView({block:'center'});
      gown.focus({preventScroll:true});
    });
    find('.prep-fold .preparation-form').prepend(launch);
  }

  // Use a separate modal containing only the public-facing gown name and image.
  const dresses = root.querySelectorAll('.brief-dresses div span strong:first-child');
  if (dresses.length) {
    const gallery = node('dialog','','gown-view');
    gallery.setAttribute('aria-label','Favourite gowns');
    const finish = button('Return to staff view',()=>gallery.close());
    gallery.append(finish);
    for (const name of dresses) {
      const article = node('article','');
      const photo = name.parentElement.parentElement.querySelector('img');
      if (photo) article.append(photo.cloneNode());
      article.append(node('h2',name.textContent));
      gallery.append(article);
    }
    root.append(gallery);
    find('.gallery-launch').append(button('Show gowns only',()=>gallery.showModal()));
  }

  // Read-only monthly totals. Open a day in the existing diary.
  if (tab === 'diary') {
    const totals = JSON.parse(find('#month-counts').content.textContent);
    const calendar = node('dialog','','month-picker');
    calendar.setAttribute('aria-label','Monthly diary');
    const grid = node('div','','month-grid');
    const title = node('h2','');
    const controls = node('div','','month-controls');
    let month = new Date(selectedDate+'T12:00:00Z');
    month.setUTCDate(1);
    function paintMonth(delta) {
      month.setUTCMonth(month.getUTCMonth()+delta);
      title.textContent = month.toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'});
      grid.replaceChildren();
      for (const label of ['Mo','Tu','We','Th','Fr','Sa','Su']) grid.append(node('strong',label));
      const day = new Date(month);
      while (day.getUTCMonth()===month.getUTCMonth()) {
        const date = day.toISOString().slice(0,10);
        const link = node('a',String(day.getUTCDate()));
        link.href = studioRoot+'?tab=diary&date='+date;
        link.style.gridColumn = String((day.getUTCDay()+6)%7+1);
        if (date===selectedDate) link.setAttribute('aria-current','date');
        link.append(node('small',String(totals[date]||0)));
        grid.append(link);
        day.setUTCDate(day.getUTCDate()+1);
      }
    }
    controls.append(button('Previous',()=>paintMonth(-1)),button('Next',()=>paintMonth(1)),
      button('Close',()=>calendar.close()));
    calendar.append(controls,title,node('p','All stylists · Visits per day, excluding cancellations. Choose a date to open it.'),grid);
    root.append(calendar);
    function showMonth(){paintMonth(0);calendar.showModal();}
    find('[data-month]')?.addEventListener('click',showMonth);
    find('.segmented').insertBefore(button('Month',showMonth),find('[data-layout=agenda]'));
    if(find('.auto-layout')){
      const mode=matchMedia('(max-width: 760px)');
      function switchLayout(){
        const view=mode.matches?'agenda':'day';
        for(const link of root.querySelectorAll('[data-layout]')){
          const selected=link.dataset.layout===view;
          link.classList.toggle('selected',selected);
          if(selected)link.setAttribute('aria-current','page');
          else link.removeAttribute('aria-current');
        }
        for(const input of root.querySelectorAll('.filter-form [name=view],input[name=return_view]'))input.value=view;
        for(const link of root.querySelectorAll('.agenda-list .visit-row')){
          const href=new URL(link.href);
          href.searchParams.set('view','agenda');
          link.href=href;
        }
      }
      switchLayout();
      mode.addEventListener('change',switchLayout);
    }
  }

  // A drop opens a proposal only. Keep all availability checks and explicit Save.
  let moving;
  for (const event of root.querySelectorAll('.calendar-event.confirmed,.calendar-event.requested')) {
    event.addEventListener('dragstart',e=>{
      moving = new URL(event.href).searchParams.get('visit');
      e.dataTransfer.effectAllowed = 'move';
    });
    event.addEventListener('dragend',()=>moving=null);
  }
  for (const slot of root.querySelectorAll('.add-time')) {
    slot.addEventListener('dragover',e=>{if(moving) e.preventDefault();});
    slot.addEventListener('drop',e=>{
      if (!moving) return;
      e.preventDefault();
      const params = new URLSearchParams({tab:'diary',view:root.dataset.view,date:slot.dataset.date,
        edit:moving,proposed:slot.dataset.time,stylist:slot.dataset.staff||''});
      for(const key of ['staff','status','room','type','q','scope']){
        if(url.searchParams.has(key))params.set(key,url.searchParams.get(key));
      }
      location.assign(studioRoot+'?'+params);
    });
  }
  const proposal = url.searchParams.get('proposed');
  const edit = find('#visit-editor input[name=exclude]')?.form;
  if (edit && /^\d\d:\d\d$/.test(proposal||'')) {
    const f = edit.elements;
    const stylist = url.searchParams.get('stylist');
    if (stylist && Array.from(f.staff_id.options).some(o=>o.value===stylist)) f.staff_id.value=stylist;
    f.date.value=selectedDate;
    f.time.replaceChildren(new Option('Check availability',''));
    const hint = node('p','Proposed move to '+selectedDate+' at '+proposal+'. Checking availability…','visit-review');
    find('.dialog-body',edit).prepend(hint);
    const check = new MutationObserver(()=>{
      if (f.time.hasAttribute('aria-busy')) return;
      check.disconnect();
      f.time.value=proposal;
      hint.textContent = f.time.value ? 'Review the new date, time, room and stylist before saving.' :
        'The proposed time could not be confirmed. Choose another time or cancel.';
    });
    check.observe(f.time,{attributes:true,childList:true});
    f.date.dispatchEvent(new Event('change',{bubbles:true}));
  }
  const column = find('.planner-column');
  if (column) {
    const clock = new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/London',hour:'2-digit',minute:'2-digit'});
    function update() {
      root.querySelectorAll('.now-line').forEach(el=>el.remove());
      const time = clock.format(new Date());
      const [h,m] = time.split(':').map(Number);
      const y = (60*h+m-Number(start))*Number(find('.diary-layout').dataset.scale);
      for (const col of root.querySelectorAll('.planner-column')) {
        if (col.dataset.date !== today || y<0 || y>=col.offsetHeight) continue;
        const line = node('div','','now-line');
        line.style.top = y+'px';
        col.append(line);
      }
    }
    update();
    setInterval(update,60000);
  }
})();
