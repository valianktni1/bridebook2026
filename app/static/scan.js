// ZXing JS 0.21.3, Apache-2.0. Loaded from this app only on camera request.
// See /static/zxing-LICENSE.txt. No frames are sent to a server.
(() => {
  let button = document.querySelector('[data-scan]');
  if (!button) return;
  const dialog = document.createElement('dialog');
  dialog.style.cssText = 'width:min(92vw,440px);max-height:90dvh;padding:20px;border:0;border-radius:18px;color:inherit';
  dialog.setAttribute('aria-label','Scan a stock code');
  dialog.innerHTML = `<form method="dialog"><button class="outline" style="float:right">Close</button></form>
    <h2>Scan stock</h2>
    <video muted playsinline style="width:100%;max-height:40dvh;background:#222"></video>
    <p role="status">Hold the code steady in the centre of the picture.</p>
    <form data-manual><label>Or enter the stock code<input maxlength="200" required autocomplete="off"></label>
    <button>Use code</button></form>`;
  document.body.append(dialog);
  const video = dialog.querySelector('video');
  const status = dialog.querySelector('p');
  const input = dialog.querySelector('input');
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d',{willReadFrequently:true});
  let session = 0, timer, loading;
  function stop() {
    session++;
    clearTimeout(timer);
    video.srcObject?.getTracks().forEach(t => t.stop());
    video.srcObject = null;
    canvas.width = 0;
  }
  dialog.addEventListener('close',stop);
  window.addEventListener('pagehide',stop);
  document.addEventListener('visibilitychange',() => {
    if (document.hidden && dialog.open) dialog.close();
  });
  function use(code) {
    code = code.trim();
    if (!code || code.length > 200) {
      status.textContent = 'Use a stock code of up to 200 characters.';
      return;
    }
    const form = button.closest('form');
    if (form) {
      const added = !button.dispatchEvent(new CustomEvent('stock-scan',{detail:code,cancelable:true,bubbles:true}));
      if (!added) {
        status.textContent = 'Unable to add this code. Check the active stock code and quantity.';
        input.value = code;
        return;
      }
    } else {
      const find = document.querySelector('input[name=q]').form;
      find.elements.q.value = code;
      find.requestSubmit();
    }
    dialog.close();
  }
  dialog.querySelector('[data-manual]').onsubmit = e => { e.preventDefault(); use(input.value); };
  function loadReader() {
    if (!loading) loading = new Promise((resolve,reject) => {
      const script = document.createElement('script');
      script.src = '/static/zxing-0.21.3.min.js';
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
    return loading;
  }
  for (const trigger of document.querySelectorAll('[data-scan]')) trigger.onclick = async () => {
    button = trigger;
    const current = ++session;
    input.value = '';
    dialog.showModal();
    status.textContent = 'Allow camera access, then centre the barcode or QR code.';
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1280}}
      });
      if (current !== session) { stream.getTracks().forEach(t => t.stop()); return; }
      video.srcObject = stream;
      await Promise.all([video.play(),loadReader()]);
      if (current !== session) return;
      const reader = new ZXing.BrowserMultiFormatReader();
      function tick() {
        if (current !== session) return;
        let code;
        if (video.videoWidth) {
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          ctx.drawImage(video,0,0);
          try {
            const source = new ZXing.HTMLCanvasElementLuminanceSource(canvas);
            code = reader.decodeBitmap(new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(source))).getText();
          } catch (_) { /* No readable code in this frame. */ }
        }
        if (code) { stop(); use(code); }
        else timer = setTimeout(tick,300);
      }
      tick();
    } catch (_) {
      if (current !== session) return;
      stop();
      status.textContent = 'Camera unavailable. Check camera permissions or enter the code below.';
      input.focus();
    }
  };
})();
