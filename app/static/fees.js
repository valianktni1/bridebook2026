(() => {
  const form = document.querySelector('[data-booking-flow]');
  const terms = form.querySelector('[data-terms]');
  const agree = terms.querySelector('input');
  const submit = form.querySelector('[data-final-submit]');
  const original = submit.textContent;
  function refresh() {
    const entry = [...form.querySelectorAll('[data-visit][data-price]')].find(el => el.dataset.visit === form.elements.type_id.value);
    const paid = Boolean(entry?.value);
    terms.hidden = !paid;
    agree.checked = false;
    agree.required = paid;
    agree.disabled = !paid;
    submit.textContent = paid ? 'Request appointment · '+entry.dataset.price : original;
    if (paid) terms.querySelector('[data-amount]').textContent = 'Fee due before confirmation · '+entry.dataset.price;
  }
  form.addEventListener('change',e => { if (e.target.name === 'type_id') refresh(); });
  refresh();
})();
