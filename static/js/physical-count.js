(() => {
  const search = document.getElementById('count-search');
  if (!search) return;
  const form = document.getElementById('count-form');
  const filter = document.getElementById('count-filter');
  const message = document.getElementById('count-results');
  const progress = document.getElementById('count-progress');
  const codes = JSON.parse(document.getElementById('count-codes').textContent);
  const rows = Array.from(form.querySelectorAll('tr[data-variant]'), row => {
    const ids = [row.dataset.sku, ...(codes[row.dataset.variant] || [])].map(s => s.toLowerCase());
    return {row, ids, input:row.querySelector('input'), text:[...ids, row.cells[0].innerText,
      row.cells[1].innerText].join(' ').toLowerCase()};
  });
  function show(scan = false) {
    const q = search.value.trim().toLowerCase();
    const exact = scan && q ? rows.filter(r => r.ids.includes(q)) : [];
    if (scan) filter.value = 'all';
    const matches = [];
    for (const item of rows) {
      const {row, input} = item;
      const scope = filter.value;
      const visible = (exact.length ? exact.includes(item) : item.text.includes(q)) &&
        (scope === 'all' || (scope === 'blank' && !input.value) ||
          (scope === 'variance' && row.hasAttribute('data-variance')) ||
          (scope === 'changed' && row.hasAttribute('data-changed')));
      row.hidden = !visible;
      if (visible) matches.push(item);
    }
    message.textContent = matches.length ? matches.length + ' of ' + rows.length + ' lines shown' :
      'No matching lines on this count sheet.';
    if (scan && matches.length === 1 && matches[0].input) {
      matches[0].input.focus();
      matches[0].input.select();
    } else if (scan) {
      if (matches.length > 1) message.textContent = 'Multiple matches. Choose the correct product and lot below.';
      search.select();
    }
  }
  search.oninput = () => show();
  filter.onchange = () => show();
  search.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      show(true);
    }
  };
  if (!rows[0].input) return;
  form.addEventListener('input', () => {
    progress.textContent = rows.filter(item => item.input.value !== '').length + ' of ' + rows.length + ' counted';
  });
  form.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.target.type === 'number') {
      event.preventDefault();
      if (!event.target.reportValidity()) return;
      search.value = '';
      search.focus();
      show();
    }
  });
  form.addEventListener('invalid', event => {
    if (event.target.closest('tr[hidden]')) {
      search.value = '';
      filter.value = 'all';
      show();
    }
  }, true);
  // One field keeps large sheets within Django's form field limit.
  form.addEventListener('formdata', event => {
    const entries = {};
    for (const {input} of rows) {
      entries[input.name] = input.value;
      event.formData.delete(input.name);
    }
    event.formData.set('entries', JSON.stringify(entries));
  });
})();
