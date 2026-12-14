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
  if (classic) return;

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
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = '/static/boutique-preview.css?v=1';
  document.head.append(css);
  document.body.classList.add('boutique-preview');
  const titles = {overview:'Your day',brides:'Brides',dresses:'Dress collection',
    waitlist:'Waiting list',messages:'Messages',settings:'Boutique settings',
    website:'Website booking form',invoices:'Invoices'};
  if (titles[tab]) find('.studio-heading h1').textContent = titles[tab];
  const nav = node('nav','','quick-nav');
  nav.setAttribute('aria-label','Boutique shortcuts');
  for (const [id,label] of [['overview','Today'],['diary','Diary'],['add','+ Add'],['brides','Brides']]) {
    const link = node('a',label);
    link.href = studioRoot + '?tab=' + (id === 'add' ? 'diary&new=1' : id);
    if (id === tab) link.setAttribute('aria-current','page');
    if (id === 'add' && find('#visit-editor') && !find('#visit-editor input[name=exclude]'))
      link.dataset.openDialog = 'visit-editor';
    nav.append(link);
    if (id === 'add' && !['overview','diary'].includes(tab)) {
      const add = link.cloneNode(true);
      add.className = 'button outline desktop-add';
      add.textContent = 'New appointment';
      find('.heading-actions').append(add);
    }
  }
  nav.append(button('More', () => {
    const menu = document.querySelector('.nav-drawer');
    menu.open = true;
    menu.scrollIntoView();
    find('summary',menu).focus();
  }));
  root.append(nav);

  if (tab === 'overview') {
    const grid = find('.overview-grid');
    const aside = find('.overview-aside');
    const tasks = find('.daily-actions');
    find('h2',tasks).textContent = 'Needs attention';
    find('.diary-preview h2').textContent = 'Appointments';
    find('.studio-stat.gold span').firstChild.textContent = 'Pending requests';
    find('.overview-grid.bottom .panel').id = 'pending-requests';
    find('.studio-stat.gold').href = studioRoot+'?tab=diary&view=agenda&scope=all&status=requested';
    find('.studio-stat').href = studioRoot + '?tab=diary&view=day&date=' + selectedDate;
    const next = find('.next-visit');
    if (next) {
      find('.eyebrow',next).textContent = 'NEXT APPOINTMENT';
      aside.prepend(next);
    }
    const welcome = find('.welcome-panel');
    aside.append(tasks,welcome);
    if (matchMedia('(max-width: 760px)').matches && next) grid.prepend(next);
  }

  const picker = find('#visit-editor [data-bride-picker]');
  if (picker) {
    const search = node('input','');
    search.type = 'search';
    search.placeholder = 'Find an existing bride by name or email';
    search.setAttribute('aria-label',search.placeholder);
    const matches = node('div','','bride-results');
    const label = picker.closest('label');
    label.before(node('h3','1. Bride'), search, matches);
    search.addEventListener('input', () => {
      const query = search.value.trim().toLowerCase();
      matches.replaceChildren();
      if (!query) return;
      const options = Array.from(picker.options).filter(o=>o.value && o.text.toLowerCase().includes(query));
      for (const option of options.slice(0,5)) {
        matches.append(button(option.text, () => {
          picker.value = option.value;
          picker.dispatchEvent(new Event('change',{bubbles:true}));
          matches.replaceChildren();
          search.value = '';
          picker.focus();
        }));
      }
      if (!options.length) matches.textContent = 'No match. Check the spelling or add a new bride below.';
    });
    search.addEventListener('keydown',e=>{if(e.key==='Enter') e.preventDefault();});
    const form = picker.form;
    form.elements.type_id.closest('.form-grid').before(node('h3','2. Date and time'));
    const summary = node('p','','visit-review');
    summary.setAttribute('aria-live','polite');
    form.elements.notes.closest('label').before(node('h3','3. Review appointment'),summary);
    function review() {
      const f = form.elements;
      summary.textContent = [picker.value ? picker.selectedOptions[0].text : f.namedItem('name').value,
        f.type_id.selectedOptions[0]?.text,f.date.value.split('-').reverse().join('/'),
        f.time.value || 'Choose a time',f.staff_id.selectedOptions[0]?.text,
        f.room.selectedOptions[0]?.text,f.status.selectedOptions[0]?.text].filter(Boolean).join(' · ');
    }
    form.addEventListener('input',review);
    form.addEventListener('change',review);
    new MutationObserver(review).observe(form.elements.time,{childList:true,attributes:true});
    review();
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
      panel.hidden = false;
      panel.scrollIntoView({block:'center'});
      gown.focus({preventScroll:true});
    });
    find('.detail-actions').prepend(launch);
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
    find('.detail-actions').append(button('Show gowns only',()=>gallery.showModal()));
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
        link.href = studioRoot+'?tab=diary&view=day&date='+date;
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
    find('.planner-subbar').before(button('Month',()=>{ paintMonth(0); calendar.showModal(); }));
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
      const y = (60*h+m-Number(start))*1.4;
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
