(() => {
  document.querySelectorAll('[data-import-scan], [data-import-save]').forEach(form => {
    form.addEventListener('submit', () => {
      const button=form.querySelector('button[type=submit],button:not([type])');
      button.disabled=true;
      const scanning=form.hasAttribute('data-import-scan');
      button.textContent=scanning?'Looking through your website…':'Adding your choices…';
      form.querySelector('[data-import-status]').textContent=scanning?'Checking public collection pages. Please keep this page open while we prepare your preview.':'Saving your selected details and photos. Please keep this page open.';
    });
  });
  const grid=document.querySelector('.collection-import-grid');
  if(grid && grid.children.length){
    const review=document.createElement('div');
    review.className='import-review';
    const selected=document.createElement('output');
    selected.setAttribute('aria-live','polite');
    const label=document.createElement('label');
    label.className='check';
    const check=document.createElement('input');
    check.type='checkbox';
    label.append(check,' Show selected only');
    review.append(selected,label);
    grid.before(review);
    function update(){
      const items=[...grid.querySelectorAll('input[name=selected]')];
      const count=items.filter(i=>i.checked).length;
      if(!count)check.checked=false;
      check.disabled=!count;
      selected.textContent=count+' of '+items.length+' gowns selected';
      for(const input of items)input.closest('article').hidden=check.checked && !input.checked;
    }
    grid.addEventListener('change',update);
    check.addEventListener('change',update);
    update();
  }
  document.querySelectorAll('[data-import-photo]').forEach(photo => {
    const unavailable=() => {
      photo.hidden=true;
      const frame=photo.closest('.image-opener')||photo;
      if(frame.nextElementSibling?.hasAttribute('data-photo-unavailable'))return;
      const note=document.createElement('p');
      note.className='help';
      note.dataset.photoUnavailable='';
      note.textContent='Photo preview unavailable. Check the original page; you can add a photo manually after importing.';
      frame.after(note);
    };
    photo.addEventListener('error',unavailable);
    if(photo.complete&&!photo.naturalWidth)unavailable();
  });
})();
