(() => {
  document.querySelectorAll('[data-collection-job][data-state="pending"]').forEach(panel => {
    let changed=false,checks=0;
    document.querySelectorAll('form').forEach(form => {
      form.addEventListener('input',()=>{changed=true;});
      form.addEventListener('change',()=>{changed=true;});
    });
    const message=panel.querySelector('[data-collection-message]');
    async function check(){
      if(document.hidden){setTimeout(check,3000);return;}
      try{
        const response=await fetch(panel.dataset.statusUrl,{credentials:'same-origin',headers:{Accept:'application/json'},cache:'no-store'});
        if(!response.ok||response.redirected)throw Error('Sign-in or connection changed.');
        const result=await response.json();
        if(result.message)message.textContent=result.message;
        if(result.state==='pending'){
          if(++checks<35){setTimeout(check,3000);return;}
          message.textContent='This search is taking longer than expected. You can carry on and check your collection later.';
          return;
        }
        panel.dataset.state=result.state;
        const title=panel.querySelector('[data-collection-title]'),link=panel.querySelector('[data-collection-review]');
        if(result.state==='ready'){
          const empty=!result.dresses&&!result.designers;
          title.textContent=empty?'Your dress collection':'Your website preview is ready';
          link.textContent=empty?'Try a collection page':'Review what we found';
          if(empty)message.textContent='No new dresses or designers found. You can add these later or try a direct link to your collection.';
          if(panel.dataset.autoPreview==='1'&&panel.dataset.hasPreview==='0'&&!changed)location.reload();
        }else{
          title.textContent='Your website collection';
          link.textContent='Check your collection';
        }
      }catch{
        message.textContent='We could not check the website search just now. Keep working and check your collection when you are ready.';
      }
    }
    setTimeout(check,1500);
  });
})();
