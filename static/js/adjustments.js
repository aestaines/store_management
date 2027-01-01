(() => {
  const byId = id => document.getElementById(id);
  const form = byId('adjustments');
  const warehouse = byId('id_warehouse');
  const search = byId('adjust-search');
  const results = byId('adjust-results');
  const message = byId('adjust-message');
  const table = byId('adjust-table');
  const body = table.tBodies[0];
  const field = (row, key) => row.querySelector('[name$="-' + key + '"]');
  let generation = 0, timer, location = warehouse.value;
  function close() {
    generation++;
    clearTimeout(timer);
    results.replaceChildren();
    results.hidden = true;
  }
  function sync() {
    const count = body.rows.length;
    byId('id_rows-TOTAL_FORMS').value = count;
    byId('adjust-count').textContent = count;
    byId('adjust-empty').hidden = count > 0;
    table.hidden = count === 0;
    form.querySelectorAll('[type=submit]').forEach(button => button.disabled = !count || !warehouse.value);
    Array.from(body.rows).forEach((row, index) => {
      row.querySelectorAll('[name]').forEach(input => {
        input.name = input.name.replace(/^rows-(?:__prefix__|\d+)-/, 'rows-' + index + '-');
        input.id = 'id_' + input.name;
      });
    });
  }
  function setup(row) {
    const action = field(row, 'action');
    const qty = field(row, 'quantity');
    qty.step = qty.min = row.dataset.fraction === '1' ? '0.001' : '1';
    qty.required = field(row, 'note').required = true;
    function tracking() {
      const adding = action.value === 'add';
      const batch = field(row, 'batch_number'), expiry = field(row, 'expiry_date');
      batch.closest('label').hidden = batch.disabled = !adding || row.dataset.batch !== '1';
      expiry.closest('label').hidden = expiry.disabled = !adding || row.dataset.expiry !== '1';
      expiry.required = !expiry.disabled;
      row.querySelector('[data-unused]').hidden = !batch.disabled || !expiry.disabled;
    }
    action.onchange = tracking;
    tracking();
    row.querySelector('[data-remove]').onclick = () => { row.remove(); sync(); search.focus(); };
  }
  function add(item) {
    close();
    if (body.rows.length >= 100) {
      message.textContent = 'Save this group of 100 items before adding more.';
      return;
    }
    const row = byId('adjust-template').content.firstElementChild.cloneNode(true);
    row.dataset.batch = Number(item.batch);
    row.dataset.expiry = Number(item.expiry);
    row.dataset.fraction = Number(item.fractional);
    row.querySelector('[data-name]').textContent = item.name;
    row.querySelector('[data-sku]').textContent = item.sku;
    row.querySelector('[data-stock]').textContent = item.stock + ' ' + item.unit;
    field(row, 'variant').value = item.id;
    body.append(row);
    setup(row);
    sync();
    search.value = '';
    message.textContent = item.sku + ' added.';
    field(row, 'quantity').focus();
  }
  async function lookup(token, selectExact) {
    const q = search.value.trim();
    if (!warehouse.value || !q) return;
    const params = new URLSearchParams({lookup:q, warehouse:warehouse.value});
    try {
      const url = new URL(form.action);
      params.forEach((value, key) => url.searchParams.set(key, value));
      const response = await fetch(url);
      if (!response.ok) throw new Error();
      const {items} = await response.json();
      if (token !== generation) return;
      if (selectExact && items.length === 1) return add(items[0]);
      message.textContent = items.length ? 'Choose a product to add.' : 'No matching products.';
      for (const item of items) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'list-group-item list-group-item-action';
        button.textContent = item.sku + ' · ' + item.name + (item.stock ? ' · On hand ' + item.stock : '') + ' ' + item.unit;
        button.onclick = () => add(item);
        results.append(button);
      }
      results.hidden = !items.length;
    } catch {
      if (token === generation) message.textContent = 'Could not load products. Check your branch and try again.';
    }
  }
  search.oninput = () => {
    close();
    message.textContent = warehouse.value ? '' : 'Select a warehouse first.';
    if (search.value.trim()) timer = setTimeout(() => lookup(generation, false), 180);
  };
  search.onkeydown = event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      close();
      lookup(generation, true);
    }
    if (event.key === 'ArrowDown') { event.preventDefault(); results.firstElementChild?.focus(); }
  };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  document.addEventListener('click', e => { if (e.target !== search && !results.contains(e.target)) close(); });
  warehouse.onchange = async () => {
    close();
    const selected = warehouse.value;
    warehouse.disabled = true;
    const accepted = !body.rows.length || await window.aesConfirm({
      title: 'Change warehouse', message: 'Clear all rows and change warehouse?', label: 'Clear rows', danger: true
    });
    warehouse.disabled = false;
    if (!accepted) {
      warehouse.value = location;
      return;
    }
    warehouse.value = selected;
    location = selected;
    body.replaceChildren();
    search.value = message.textContent = '';
    sync();
  };
  Array.from(body.rows).forEach(setup);
  sync();
  const initial = JSON.parse(byId('adjust-initial').textContent);
  if (initial) add(initial);
})();
