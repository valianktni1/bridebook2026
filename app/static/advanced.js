(() => {
  const dialog = document.getElementById('advanced-info');
  if (dialog) {
    document.querySelector('[data-adv-open]')?.addEventListener('click', event => {
      event.preventDefault();
      dialog.showModal();
    });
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
