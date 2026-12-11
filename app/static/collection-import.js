(() => {
  document.querySelectorAll('[data-import-scan], [data-import-save]').forEach(form => {
    form.addEventListener('submit', () => {
      const button=form.querySelector('button');
      button.disabled=true;
      const scanning=form.hasAttribute('data-import-scan');
      button.textContent=scanning?'Looking through your website…':'Adding your choices…';
      form.querySelector('[data-import-status]').textContent=scanning?'Checking public collection pages. Please keep this page open while we prepare your preview.':'Saving your selected details and photos. Please keep this page open.';
    });
  });
  document.querySelectorAll('[data-import-photo]').forEach(photo => {
    const unavailable=() => {
      photo.hidden=true;
      if(photo.nextElementSibling?.hasAttribute('data-photo-unavailable'))return;
      const note=document.createElement('p');
      note.className='help';
      note.dataset.photoUnavailable='';
      note.textContent='Photo preview unavailable. Check the original page; you can add a photo manually after importing.';
      photo.after(note);
    };
    photo.addEventListener('error',unavailable);
    if(photo.complete&&!photo.naturalWidth)unavailable();
  });
})();
