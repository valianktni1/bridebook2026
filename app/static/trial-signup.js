(() => {
 const form=document.querySelector('[data-trial-signup]');if(!form)return;
 const steps=[...form.querySelectorAll('[data-trial-step]')],labels=[...form.querySelectorAll('[data-trial-step-label]')],next=form.querySelector('[data-trial-next]'),back=form.querySelector('[data-trial-back]'),submit=form.querySelector('[data-trial-submit]');let step=0;
 const fields=s=>[...steps[s].querySelectorAll('input,select,textarea')];
 function show(index,focus=false){step=index;steps.forEach((s,i)=>{s.hidden=i!==index;fields(i).forEach(input=>input.disabled=i!==index);});labels.forEach((l,i)=>{l.classList.toggle('selected',i===index);if(i===index)l.setAttribute('aria-current','step');else l.removeAttribute('aria-current');});back.hidden=index===0;next.hidden=index===1;submit.hidden=index===0;if(focus)fields(index)[0]?.focus();}
 const valid=()=>fields(step).every(input=>input.reportValidity());
 next.addEventListener('click',()=>{if(valid())show(1,true);});back.addEventListener('click',()=>show(0,true));
 form.addEventListener('keydown',event=>{if(event.key==='Enter'&&step===0){event.preventDefault();if(valid())show(1,true);}});
 const password=form.querySelector('[name=password]'),confirm=form.querySelector('[name=confirm]');
 const reveal=form.querySelector('[data-reveal-password]');
 reveal.hidden=false;
 function toggle(on){
  password.type=confirm.type=on?'text':'password';
  reveal.setAttribute('aria-pressed',String(on));reveal.textContent=on?'Hide passwords':'Show passwords';
 }
 reveal.addEventListener('click',()=>toggle(password.type==='password'));
 back.addEventListener('click',()=>toggle(false));
 window.addEventListener('pageshow',()=>toggle(false));
 function match(){confirm.setCustomValidity(confirm.value&&confirm.value!==password.value?'The two passwords must match.':'');}
 password.addEventListener('input',match);confirm.addEventListener('input',match);
 form.addEventListener('submit',event=>{if(step===0){event.preventDefault();if(valid())show(1,true);return;}match();if(!valid()){event.preventDefault();return;}fields(0).forEach(input=>input.disabled=false);submit.disabled=true;submit.textContent='Creating your boutique…';});window.addEventListener('pageshow',()=>{submit.disabled=false;submit.textContent='Start my free 30-day trial';});show(0);
})();
