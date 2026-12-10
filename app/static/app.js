if(window.matchMedia('(max-width:760px)').matches)document.querySelector('.nav-drawer')?.removeAttribute('open');
document.querySelectorAll('[data-filter]').forEach(input=>input.addEventListener('input',()=>{const q=input.value.trim().toLowerCase();document.querySelectorAll('.searchable').forEach(item=>item.hidden=!item.textContent.toLowerCase().includes(q));}));
document.querySelectorAll('form[data-confirm]').forEach(form=>form.addEventListener('submit',event=>{if(!window.confirm(form.dataset.confirm))event.preventDefault();}));
document.querySelectorAll('[data-copy]').forEach(button=>button.addEventListener('click',async()=>{const input=document.getElementById(button.dataset.copy);try{await navigator.clipboard.writeText(input.value);button.textContent='Copied — ready to paste';}catch{input.select();button.textContent='Select and copy the code above';}}));
document.querySelectorAll('[data-back]').forEach(button=>button.addEventListener('click',()=>history.back()));
