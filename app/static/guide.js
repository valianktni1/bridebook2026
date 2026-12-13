(() => {
  const form = document.querySelector('.guide form');
  if (!form) return;
  const pounds = new Intl.NumberFormat('en-GB',{style:'currency',currency:'GBP'});
  const example = form.querySelector('[data-example]');
  function update() {
    for (const panel of form.querySelectorAll('[data-show]')) {
      const [key, values] = panel.dataset.show.split(':');
      const choice = form.querySelector('input[name="'+key+'"]:checked');
      panel.hidden = !choice || !values.split(',').includes(choice.value);
      for (const el of panel.querySelectorAll('select,input')) el.disabled = panel.hidden;
    }
    if (example) {
      const amount = form.elements.amount;
      const percent = form.elements.deposit.value === 'percent';
      amount.max = percent ? '100' : '999999.99';
      amount.min = '0.01';
      amount.required = true;
      const due = Math.min(1500,Math.round(amount.valueAsNumber*100)*(percent ? 15 : 1)/100);
      example.textContent = amount.validity.valid && isFinite(due)
        ? 'On a £1,500 dress, the deposit would be '+pounds.format(due)+' with '+pounds.format(1500-due)+' left.'
        : 'Enter a '+(percent ? 'percentage up to 100' : 'deposit in pounds')+' to see an example.';
    }
  }
  form.addEventListener('input', e => {
    if (e.target.name === 'deposit' && example) form.elements.amount.value = '';
    update();
  });
  update();
})();
