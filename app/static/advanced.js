(() => {
  const dialog = document.getElementById('advanced-info');
  if (dialog) {
    document.querySelector('[data-adv-open]')?.addEventListener('click', event => {
      event.preventDefault();
      dialog.showModal();
    });
    const enquire = dialog.querySelector('[data-adv-enquire]');
    if (enquire) {
      const title = dialog.querySelector('#adv-title');
      const fields = dialog.querySelector('[data-adv-fields]');
      const overview = dialog.querySelector('[data-adv-overview]');
      function showForm(open) {
        overview.hidden = enquire.hidden = open;
        fields.hidden = !open;
        title.textContent = open ? 'Enquire about Advanced' : 'Explore Advanced';
        dialog.scrollTop = 0;
        title.focus({preventScroll: true});
      }
      enquire.onclick = () => showForm(true);
      dialog.querySelector('[data-adv-back]').onclick = () => showForm(false);
    }
    dialog.querySelector('[data-adv-close]').onclick = () => dialog.close();
  }
  for (const form of document.querySelectorAll('[data-quote]')) {
    const fields = form.querySelector('fieldset');
    function refresh() {
      fields.hidden = fields.disabled = form.elements.stage.value !== 'Price agreed';
      const {base, extra} = form.elements;
      const total = Math.round(base.valueAsNumber * 100) + Math.round(extra.valueAsNumber * 100);
      form.querySelector('output').textContent = Number.isFinite(total) && total >= 0
        ? 'New monthly total £' + (total / 100).toFixed(2) : '';
    }
    form.addEventListener('input', refresh);
    refresh();
  }
})();
document.querySelector('[data-item-form] select[name=dress]')?.addEventListener('change', event => {
  const select = event.target;
  if (!select.value) return;
  for (const key of ['name', 'designer', 'size', 'retail']) {
    select.form.elements.namedItem(key).value = select.selectedOptions[0].dataset[key] || '';
  }
});
document.querySelector('[data-print]')?.addEventListener('click', () => window.print());
document.querySelector('[data-orders-search]')?.addEventListener('input', e => {
  const q = e.target.value.trim().toLowerCase();
  document.querySelectorAll('[data-order-row]').forEach(row => row.hidden = !row.textContent.toLowerCase().includes(q));
});
for (const form of document.querySelectorAll('[data-order-form]')) {
  const f = form.elements;
  function refreshOrder() {
    const stock = f.source.value === 'stock';
    for (const section of form.querySelectorAll('[data-route]')) {
      section.hidden = section.disabled = section.dataset.route !== f.source.value;
    }
    const newSupplier = form.querySelector('[data-new-supplier]');
    newSupplier.hidden = f.new_supplier.disabled = stock || f.supplier.value !== 'new';
    for (const opt of f.stage.options) opt.disabled = stock && opt.index < 3;
    if (f.stage.selectedIndex < 3 && stock) f.stage.value = 'Arrived';
    const money = key => Math.round(f[key].valueAsNumber * 100);
    if (f.stage.value === 'Cancelled') {
      form.querySelector('output').textContent = 'Cancelled · no refund will be issued automatically.';
      return;
    }
    const balance = money('total') - money('paid');
    const profit = money('total') - money('cost');
    form.querySelector('output').textContent = [balance,profit].every(Number.isFinite)
      ? 'Balance £' + (balance/100).toFixed(2) + ' · Gross profit £' + (profit/100).toFixed(2) : '';
  }
  form.addEventListener('change', e => {
    if (['item','dress'].includes(e.target.name) && e.target.value) {
      for (const [k,v] of Object.entries(e.target.selectedOptions[0].dataset)) f.namedItem(k).value = v;
    }
    refreshOrder();
  });
  form.addEventListener('submit', event => {
    if (f.stage.value === 'Cancelled' && f.source.value === 'stock' && f.stage.querySelector('option[selected]')?.value !== 'Cancelled') {
      if (!window.confirm('Cancel this order and add one unit back to inventory?')) event.preventDefault();
    }
  });
  form.addEventListener('input', refreshOrder);
  refreshOrder();
}
