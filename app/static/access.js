// Keep native labels, password-manager hints and the non-JavaScript form intact.
(() => {
  const forms = document.querySelectorAll('.ib-auth form, form[data-account-password]');
  for (const form of forms) {
    const fields = [...form.querySelectorAll('input[type="password"]:not([name="setup_key"])')];
    if (!fields.length) {
      // A double tap on the request form would immediately replace the first link.
      const send = form.querySelector('button');
      if (send && form.action.endsWith('/forgot')) {
        form.addEventListener('submit', event => {
          if (send.disabled) event.preventDefault();
          send.disabled = true;
        });
        window.addEventListener('pageshow', () => { send.disabled = false; });
      }
      continue;
    }
    const control = document.createElement('button');
    control.type = 'button';
    control.className = 'ib-reveal';
    for (const input of fields) input.id ||= 'ib-pass-' + input.name;
    control.setAttribute('aria-controls', fields.map(input => input.id).join(' '));
    const reveal = show => {
      for (const input of fields) input.type = show ? 'text' : 'password';
      control.textContent = (show ? 'Hide' : 'Show') + (fields.length > 1 ? ' passwords' : ' password');
      control.setAttribute('aria-pressed', String(show));
    };
    reveal(false);
    control.addEventListener('click', () => reveal(fields[0].type === 'password'));
    fields.at(-1).closest('label').after(control);
    form.addEventListener('submit', () => reveal(false));
    window.addEventListener('pagehide', () => reveal(false));
    if (form.elements.confirm) {
      const match = () => form.elements.confirm.setCustomValidity(
        form.elements.confirm.value && form.elements.confirm.value !== form.elements.password.value
          ? 'The two passwords must match.' : '');
      form.addEventListener('input', match);
      form.addEventListener('change', match);
    }
  }
})();
