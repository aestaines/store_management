// Keep Django's authorized multiple select as the submitted value and no-JS fallback.
(() => {
  const $ = id => document.getElementById(id);
  const select = $('id_products');
  if (!select || !select.multiple) return;
  const prices = JSON.parse($('promotion-prices').textContent);
  const products = Array.from(select.options, option => ({
    option, lines:prices[option.value] || [],
    terms:[option.text, ...(prices[option.value] || []).map(line => line[0])].join(' ').toLowerCase()
  }));
  const search = document.createElement('input');
  search.type = 'search';
  search.id = 'promoSearch';
  search.className = 'form-control';
  search.placeholder = 'Search products by name or SKU';
  search.autocomplete = 'off';
  search.setAttribute('aria-label', search.placeholder);
  const results = document.createElement('div');
  results.className = 'list-group overflow-auto mt-1';
  results.style.maxHeight = '14rem';
  Array.from(select.labels).forEach(label => label.htmlFor = search.id);
  select.hidden = true;
  select.after(search, results);
  $('promoPreview').hidden = false;

  function suggest() {
    const q = search.value.trim().toLowerCase();
    results.replaceChildren();
    const matches = products.filter(p => !p.option.selected && p.terms.includes(q));
    for (const p of matches.slice(0,30)) {
      const add = document.createElement('button');
      add.type = 'button';
      add.className = 'list-group-item list-group-item-action';
      add.textContent = [p.option.text, p.lines.map(line => line[0]).join(', ')].filter(Boolean).join(' · ');
      add.onclick = () => {
        p.option.selected = true;
        select.dispatchEvent(new Event('change', {bubbles:true}));
        search.value = '';
        search.focus();
        results.replaceChildren();
      };
      results.append(add);
    }
    if (!matches.length) results.textContent = 'No more matching products.';
  }
  search.oninput = search.onfocus = search.onclick = suggest;
  search.onkeydown = e => {
    if (e.key === 'Enter' || e.key === 'ArrowDown') {
      e.preventDefault();
      if (e.key === 'Enter') results.firstElementChild?.click();
      else results.firstElementChild?.focus();
    }
    if (e.key === 'Escape') results.replaceChildren();
  };
  document.addEventListener('click', e => {
    if (e.target !== search && !results.contains(e.target)) results.replaceChildren();
  });
  search.parentElement.addEventListener('focusout', e => {
    if (!search.parentElement.contains(e.relatedTarget)) results.replaceChildren();
  });

  const cents = value => Math.round(Number(value) * 100);
  const format = value => (value / 100).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
  function render() {
    const rows = $('promoRows');
    rows.replaceChildren();
    const percent = $('id_discount_type').value === 'percent';
    const rate = Math.max(0, cents($('id_discount_value').value) || 0);
    const selected = products.filter(p => p.option.selected);
    $('promoCount').textContent = selected.length;
    for (const p of selected) {
      const lines = p.lines.length ? p.lines : [['No active variants', null]];
      lines.forEach(([sku, retail], index) => {
        const row = rows.insertRow();
        row.insertCell().textContent = p.option.text + ' · ' + sku;
        const price = cents(retail);
        const reduction = Math.min(price, percent ? Math.round(price * Math.min(rate, 10000) / 10000) : rate);
        for (const amount of [price, reduction, price - reduction]) {
          row.insertCell().textContent = retail === null ? '—' : format(amount);
        }
        if (index) return;
        const cell = row.insertCell();
        cell.rowSpan = lines.length;
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn btn-sm btn-outline-danger';
        remove.title = 'Remove ' + p.option.text;
        remove.setAttribute('aria-label', remove.title);
        remove.innerHTML = '<i class="fa-solid fa-trash"></i>';
        remove.onclick = () => {
          p.option.selected = false;
          select.dispatchEvent(new Event('change', {bubbles:true}));
          search.focus();
        };
        cell.append(remove);
      });
    }
  }
  select.addEventListener('change', render);
  $('id_discount_type').addEventListener('change', render);
  $('id_discount_value').addEventListener('input', render);
  render();
})();
