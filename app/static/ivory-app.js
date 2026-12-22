(() => {
  const el = id => document.getElementById('ib-' + id);
  const {root,count} = document.getElementById('ivory-app').dataset;
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const card = document.querySelector('[data-install]');
  const device = el('device');
  const hideKey = 'ib-later-' + root;
  let promptEvent;
  if (standalone && el('inbox')) el('inbox').hidden = false;
  if (card && !standalone) {
    let later = false;
    try { later = Number(localStorage.getItem(hideKey)) > Date.now(); } catch {}
    card.hidden = !device && later;
    if (later && el('inbox')) el('inbox').hidden = false;
    el('later')?.addEventListener('click', () => {
      card.hidden = true;
      if (el('inbox')) el('inbox').hidden = false;
      try { localStorage.setItem(hideKey,String(Date.now() + 604800000)); } catch {}
    });
    window.addEventListener('beforeinstallprompt', event => {
      event.preventDefault();
      promptEvent = event;
    });
    window.addEventListener('appinstalled', () => { card.hidden = true; });
    el('install').onclick = async () => {
      if (promptEvent) {
        const event = promptEvent;
        promptEvent = null;
        await event.prompt();
        if ((await event.userChoice).outcome === 'accepted') card.hidden = true;
        return;
      }
      el('help').hidden = false;
      el('help').textContent = ios ?
        'In Safari, tap Share, choose Add to Home Screen, enable Open as Web App if shown, then tap Add. Open Ivory Bridal from its icon to allow alerts.' :
        'Use the browser menu and choose Install app or Add to Home screen. On a Mac, try Safari → File → Add to Dock. If unavailable, open in Chrome or Edge.';
    };
  }
  if ('setAppBadge' in navigator) {
    (Number(count) ? navigator.setAppBadge(Number(count)) : navigator.clearAppBadge()).catch(()=>{});
  }
  const status = message => { if (device) el('status').textContent = message; };
  if (!('serviceWorker' in navigator)) {
    status('Push is unavailable in this browser. You can still use the notification centre.');
    return;
  }
  async function setup() {
    const registration = await navigator.serviceWorker.register(root + '/worker.js', {scope:root,updateViaCache:'none'});
    if (!device) return;
    if (ios && !standalone) {
      status('Open the app from your home screen to enable alerts on iPhone or iPad.');
      return;
    }
    if (!('PushManager' in window && 'Notification' in window)) {
      status('Notifications are unavailable in this browser. Your inbox still works.');
      return;
    }
    await navigator.serviceWorker.ready;
    async function post(action,subscription) {
      const form = new FormData();
      form.set('csrf',device.dataset.token);
      form.set('action',action);
      if (subscription) form.set('subscription',JSON.stringify(subscription));
      const res = await fetch(root+'/notifications',{method:'POST',body:form,headers:{Accept:'application/json'}});
      if (res.redirected) throw Error('Sign in again to connect this device.');
      const data = await res.json();
      if (!res.ok || !data.ok) throw Error(data.error || 'Please reload this page and try again.');
    }
    function buttons(on) {
      el('test').hidden = !on;
      el('disable').hidden = !on;
      el('enable').hidden = on;
      status(on ? 'Notifications are on for this device.' :
        Notification.permission==='denied' ? 'Allow notifications in your browser or phone settings, then try again.' :
        'Enable notifications to receive updates even when the app is closed.');
    }
    const sub = await registration.pushManager.getSubscription();
    const linked = device.dataset.linked==='1';
    buttons(linked && sub && Notification.permission==='granted');
    if (linked && (!sub || Notification.permission!=='granted')) await post('disable');
    for (const action of ['enable','disable','test']) {
      el(action).onclick = async () => {
        const controls = [...device.querySelectorAll('button')];
        controls.forEach(b=>b.disabled=true);
        try {
          if (action==='enable') {
            if (await Notification.requestPermission()!=='granted') {
              buttons(false);
              return;
            }
            const key = device.dataset.key.replace(/-/g,'+').replace(/_/g,'/');
            const applicationServerKey = Uint8Array.from(atob(key),c=>c.charCodeAt(0));
            const subscription = await registration.pushManager.subscribe({applicationServerKey,userVisibleOnly:true});
            await post(action,subscription);
            buttons(true);
          } else if (action==='disable') {
            await post(action);
            buttons(false);
            await (await registration.pushManager.getSubscription())?.unsubscribe();
          } else {
            await post(action);
            status('Test queued. Look for an Ivory Bridal notification on this device.');
          }
        } catch (error) {
          status(error.name==='Error' ? error.message : 'Could not connect. Check your connection and notification permissions, then retry.');
        } finally {
          controls.forEach(b=>b.disabled=false);
        }
      };
    }
  }
  setup().catch(()=>status('Could not connect this browser. Reload when online or try opening from your home screen.'));
})();
