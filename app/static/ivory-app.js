(() => {
  const el = id => document.getElementById('ib-' + id);
  const elApp = document.getElementById('ivory-app');
  const {root,count,member} = elApp.dataset;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const display = matchMedia('(display-mode: standalone), (display-mode: window-controls-overlay)');
  const standalone = display.matches || navigator.standalone === true;
  const card = document.querySelector('[data-install]');
  const device = el('device');
  if (card) {
    const invitation = card.classList.contains('ib-welcome');
    const oldKey = 'ib-later-' + root;
    const pauseKey = oldKey + ':' + member;
    const installedKey = 'ib-installed-' + root;
    const fortnight = 14 * 24 * 60 * 60 * 1000;
    const read = key => {
      try { return localStorage.getItem(key); } catch { return null; }
    };
    const save = (key,value) => {
      try { localStorage.setItem(key,String(value)); } catch {}
    };
    let promptEvent;
    const refresh = () => {
      const later = Math.max(Number(read(pauseKey)) || 0, Number(read(oldKey)) || 0);
      card.hidden = display.matches || navigator.standalone === true ||
        (invitation && (later > Date.now() || read(installedKey)==='yes'));
    };
    const snooze = () => {
      if (!invitation) return;
      save(pauseKey,Date.now()+fortnight);
      card.hidden = true;
    };
    const installed = () => {
      promptEvent = null;
      save(installedKey,'yes');
      card.hidden = true;
    };
    if (standalone) installed();
    else refresh();
    el('later')?.addEventListener('click',snooze);
    el('close')?.addEventListener('click',snooze);
    window.addEventListener('pageshow',refresh);
    window.addEventListener('storage',refresh);
    window.addEventListener('beforeinstallprompt', event => {
      event.preventDefault();
      promptEvent = event;
      // The browser is offering installation again after a previous uninstall.
      save(installedKey,'no');
      el('help').hidden = true;
      refresh();
    });
    window.addEventListener('appinstalled', installed);
    const help = () => {
      el('help').hidden = false;
      el('help').textContent = ios ?
        'In Safari, tap Share, then Add to Home Screen. Turn on Open as Web App if shown and tap Add.' :
        /Android/.test(navigator.userAgent) ?
        'Open this page in Chrome, tap the three dots, then Add to Home screen and Install. If you opened a link inside another app, choose Open in Chrome first.' :
        'In Chrome or Edge, use the install icon in the address bar or the browser menu. In Safari on Mac, choose File → Add to Dock.';
    };
    el('install').onclick = async () => {
      if (!promptEvent) return help();
      const event = promptEvent;
      promptEvent = null;
      try {
        await event.prompt();
        if ((await event.userChoice).outcome === 'accepted') installed();
        else snooze();
      } catch { help(); }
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
    if (!device) {
      if (standalone && 'PushManager' in window && 'Notification' in window) {
        const config = elApp.dataset;
        if (config.linked === '1') {
          const subscription = await registration.pushManager.getSubscription();
          if (config.standalone==='1' && subscription && Notification.permission==='granted') return;
          const form = new FormData();
          form.set('csrf', config.token);
          form.set('action',subscription && Notification.permission==='granted' ? 'installed' : 'disable');
          await fetch(root+'/notifications',{method:'POST',body:form,headers:{Accept:'application/json'}});
        } else if (el('opt-in')) el('opt-in').hidden = false;
      }
      return;
    }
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
      if (standalone) form.set('installed','1');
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
    if (linked && standalone && elApp.dataset.standalone!=='1' && sub && Notification.permission==='granted') await post('installed');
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
