// The server renders the complete directory, including functional links and POST forms.
(() => {
  const root=document.querySelector('.platform');
  if (!root) return;
  const drawer=root.querySelector('.nav-drawer');
  const mobile=matchMedia('(max-width:760px)');
  mobile.addEventListener('change',()=>{drawer.open=!mobile.matches});
  const form=root.querySelector('.iv-filter');
  if (!form) return;
  const search=form.querySelector('[data-shop-search]');
  const select=form.querySelector('[data-shop-filter]');
  const rows=Array.from(root.querySelectorAll('.iv-row'));
  const views=root.querySelectorAll('[data-metric]');
  function filter(sync=true) {
    const term=search.value.toLowerCase().trim();
    const choice=select?.value || 'all';
    let count=0;
    for(const row of rows){
      row.hidden=!row.dataset.flags.split(' ').includes(choice) || !row.dataset.find.toLowerCase().includes(term);
      if(!row.hidden) count++;
    }
    root.querySelector('[data-result-count]').textContent=count;
    root.querySelector('[data-empty]').hidden=count>0;
    const headings=root.querySelector('.iv-columns');
    if(headings) headings.hidden=!count;
    for(const link of views){
      if(link.dataset.metric===choice) link.setAttribute('aria-current','true');
      else link.removeAttribute('aria-current');
    }
    // Keep private search terms out of the address bar and server logs.
    if(sync && location.protocol.startsWith('http')){
      const url=new URL(location.href);
      url.searchParams.delete('notice');
      url.searchParams.delete('q');
      if(choice==='all') url.searchParams.delete('filter');
      else url.searchParams.set('filter',choice);
      history.replaceState(null,'',url);
    }
  }
  search.addEventListener('input',()=>filter(false));
  select?.addEventListener('change',()=>filter());
  form.addEventListener('submit',e=>{e.preventDefault();filter()});
  for(const link of root.querySelectorAll('[data-metric],[data-reset]')){
    link.addEventListener('click',e=>{
      if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey) return;
      e.preventDefault();
      search.value='';
      if(select) select.value=link.dataset.metric||'all';
      filter();
      if(link.matches('.iv-metric') && mobile.matches) form.scrollIntoView({block:'start'});
    });
  }
  for(const f of root.querySelectorAll('[data-trial-change]')){
    const action=f.elements.namedItem('action');
    const toggle=()=>{f.querySelector('[data-extension]').hidden=action.value!=='extend'};
    action.addEventListener('change',()=>{toggle();f.elements.namedItem('confirm').checked=false});
    toggle();
  }
  for(const button of root.querySelectorAll('[data-plan-link]')){
    button.addEventListener('click',async()=>{
      try{
        await navigator.clipboard.writeText(button.dataset.planLink);
        button.textContent='Plan link copied';
      }catch{
        const input=document.createElement('input');
        input.readOnly=true;
        input.setAttribute('aria-label','Owner plan link to copy');
        input.value=button.dataset.planLink;
        button.replaceWith(input);
        input.select();
      }
    });
  }
  filter(false);
})();
