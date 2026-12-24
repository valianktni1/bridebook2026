(() => {
  const dialog = document.getElementById('iv-renew');
  if (!dialog || !dialog.showModal) return;
  const expires = Number(dialog.dataset.end) * 1000;
  const key = 'ivory-trial-' + dialog.dataset.shop + '-' + expires;
  const now = Date.now();
  if (now >= expires || document.querySelector('dialog[open]')) return;
  try { if (Number(localStorage.getItem(key)) > now) return; } catch {}
  const remember = () => {
    try { localStorage.setItem(key, String(now + 86400000)); } catch {}
  };
  dialog.querySelector('[data-trial-close]').textContent = expires-now <= 86400000 ? 'Maybe later' : 'Show me tomorrow';
  dialog.querySelector('[data-trial-close]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close',remember);
  dialog.querySelector('a').addEventListener('click',remember);
  dialog.showModal();
})();
