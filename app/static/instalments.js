document.querySelectorAll('[data-plan]').forEach(form => {
  const rows = form.querySelector('[data-rows]');
  const button = form.querySelector('[data-more]');
  button.onclick = () => {
    if (rows.children.length >= 24) return;
    const line = rows.firstElementChild.cloneNode(true);
    line.querySelectorAll('input').forEach(input => input.value = '');
    rows.append(line);
    line.querySelector('input').focus();
    button.disabled = rows.children.length >= 24;
  };
});
