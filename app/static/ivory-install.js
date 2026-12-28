// The offer belongs to this boutique and device. It never requests push permission.
(() => {
  const {root,member} = document.getElementById('ivory-install').dataset;
  const el = id => document.getElementById('ib-' + id);
  const card = document.querySelector('[data-install]');
  const menu = document.querySelector('[data-install-link]');
  const invitation = card?.classList.contains('ib-welcome');
  const display = matchMedia('(display-mode: standalone), (display-mode: window-controls-overlay)');
  const standalone = () => display.matches || navigator.standalone === true;
  const legacy = 'ib-later-' + root;
  const pauseKey = legacy + ':' + member;
  const installedKey = 'ib-installed-' + root;
  const read = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const save = (key,value) => { try { localStorage.setItem(key,String(value)); } catch {} };
  let offer, busy = false, installedHere = false;
  const welcome = document.getElementById('signup-welcome');
  const guide = el('help');
  const closeGuide = () => {
    if (guide?.open) {
      if (typeof guide.close === 'function') guide.close();
      else guide.removeAttribute('open');
    }
  };
  function refresh() {
    const running = standalone();
    const installed = running || installedHere || read(installedKey) === 'yes';
    if (menu) menu.hidden = running || installedHere;
    if (!card) return;
    const later = Math.max(Number(read(pauseKey)) || 0, Number(read(legacy)) || 0);
    // Keep settings available in the browser, even after a dismissal or uninstall.
    card.hidden = running || installedHere || (invitation &&
      (installed || later > Date.now() || welcome?.open));
    if (card.hidden) closeGuide();
    if (el('installed')) {
      el('installed').hidden = !(running || installedHere);
      el('installed').textContent = running ? 'You’re using the installed app.' : 'Ivory Bridal is installed on this device.';
    }
  }
  function installed() {
    installedHere = true;
    offer = null;
    save(installedKey,'yes');
    refresh();
  }
  function later() {
    if (!invitation) return;
    save(pauseKey,Date.now()+14*86400000);
    card.hidden = true;
  }
  if (standalone()) installed(); else refresh();
  window.addEventListener('appinstalled',installed);
  display.addEventListener?.('change',()=>standalone() ? installed() : refresh());
  window.addEventListener('storage',refresh);
  window.addEventListener('pageshow',refresh);
  welcome?.addEventListener('close',refresh);
  if (!card) return;

  const ua = navigator.userAgent;
  const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform==='MacIntel' && navigator.maxTouchPoints>1);
  const android = /Android/.test(ua);
  const samsung = /SamsungBrowser/.test(ua);
  const embedded = /FBAN|FBAV|Instagram|; wv\)|Gmail|LinkedInApp|TikTok|Line\//i.test(ua);
  const mac = !ios && /Mac/.test(navigator.platform);
  const phone = ios || android;
  if (!phone) el('benefit').textContent = 'Open your diary in its own window.';
  el('later')?.addEventListener('click',later);
  el('close')?.addEventListener('click',later);
  el('done').onclick = closeGuide;
  guide.addEventListener('close',()=>{ if (!card.hidden) el('install').focus({preventScroll:true}); });
  window.addEventListener('beforeinstallprompt',event=>{
    if (standalone()) return;
    event.preventDefault();
    offer = event;
    installedHere = false;
    save(installedKey,'no');
    el('prompt').hidden = false;
    refresh();
  });

  function help() {
    let platform, steps;
    if (embedded) {
      const browser=ios ? 'Safari' : 'Chrome';
      platform = 'Open in ' + browser + ' first';
      steps = ['Copy your boutique link below.', 'Paste it into ' + browser + ' and sign in if asked.', 'Tap Install app in your boutique.'];
    } else if (ios) {
      platform = 'In Safari';
      steps = ['Tap Share. If it’s hidden, open the page menu first.', 'Choose Add to Home Screen.', 'Keep Open as Web App on if shown, then tap Add.'];
    } else if (samsung) {
      platform = 'In Samsung Internet';
      steps = ['Tap the menu at the bottom of the screen.', 'Choose Add page to, then Home screen.', 'Tap Add to confirm.'];
    } else if (android) {
      platform = 'In Chrome on Android';
      steps = ['Tap the three dots in the top corner.', 'Choose Add to Home screen, then Install if offered.', 'Confirm to add Ivory Bridal to your home screen.'];
    } else if (mac && /Safari/.test(ua) && !/Chrome|Chromium|Edg|OPR/.test(ua)) {
      platform = 'In Safari on Mac';
      steps = ['Open the File menu.', 'Choose Add to Dock, then Add.'];
    } else {
      platform = 'In Chrome or Edge';
      steps = ['Select the install icon in the address bar, or find Install in the browser menu.', 'Choose Install to open Ivory Bridal in its own window.'];
    }
    el('platform').textContent = platform;
    el('steps').replaceChildren(...steps.map(text=>{
      const li=document.createElement('li');
      li.textContent=text;
      return li;
    }));
    el('prompt').hidden = !offer;
    el('copy').hidden = !embedded;
    el('copied').hidden = true;
    if (!guide.open) {
      if (typeof guide.showModal==='function') guide.showModal();
      else guide.setAttribute('open','');
    }
  }
  el('copy').onclick = async () => {
    // Copy the normal sign-in page only, never the active page or a session link.
    const url = new URL(root,location.origin).href;
    const feedback = el('copied');
    try {
      await navigator.clipboard.writeText(url);
      feedback.textContent='Boutique link copied.';
    } catch {
      feedback.textContent=url;
    }
    feedback.hidden=false;
  };
  async function install() {
    if (busy) return;
    if (!offer) return help();
    const current = offer;
    offer = null;
    busy = true;
    closeGuide();
    try {
      await current.prompt();
      if ((await current.userChoice).outcome==='accepted') installed();
      else later();
    } catch {
      if (!card.hidden) help();
    } finally { busy = false; }
  }
  el('install').onclick = el('prompt').onclick = install;
})();
