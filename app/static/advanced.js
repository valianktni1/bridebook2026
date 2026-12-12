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
