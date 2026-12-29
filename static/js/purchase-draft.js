(() => {
  const form = document.getElementById('draft');
  const rows = form.querySelector('#rows');
  const choices = form.querySelector('#choices');
  const location = form.elements.warehouse;
  const supplier = form.elements.supplier;
  const count = form.elements['lines-TOTAL_FORMS'];
  const note = form.querySelector('#draft-note');
  const add = form.querySelector('#add');
  const bulk = [...form.querySelectorAll('[data-populate]')];
  const field = (row, key) => row.querySelector('[name$="-' + key + '"]');
  const key = value => value.trim().toUpperCase();
  const sku = row => key(field(row, 'sku').value);
  const all = () => [...rows.children];
  const limit = Number(form.elements['lines-MAX_NUM_FORMS'].value);
  let generation = 0, search = 0, timer, options = [], busy = false;

  function controls() {
    count.value = rows.children.length;
    add.disabled = Number(count.value) >= limit;
    bulk.forEach(button => button.disabled = busy || !location.value);
  }

  function append() {
    const row = document.getElementById('blank').content.querySelector('tr').cloneNode(true);
    rows.append(row);
    index(row, rows.children.length - 1);
    controls();
    return row;
  }

  function index(row, i) {
    for (const input of row.querySelectorAll('input')) {
      input.name = input.name.replace(/lines-(?:\d+|__prefix__)-/, 'lines-' + i + '-');
      input.id = 'id_' + input.name;
    }
  }

  rows.addEventListener('click', event => {
    const button = event.target.closest('[data-remove]');
    if (!button) return;
    button.closest('tr').remove();
    all().forEach(index);
    // The server replaces draft lines as a set, without persistent formset row IDs.
    form.elements['lines-INITIAL_FORMS'].value = Math.min(
      Number(form.elements['lines-INITIAL_FORMS'].value), rows.children.length);
    controls();
    note.textContent = rows.children.length ? 'Item removed.' : 'Add an item before saving.';
  });
  add.onclick = () => field(append(), 'sku').focus();

  async function load(params) {
    const url = new URL(window.location.href);
    url.search = new URLSearchParams({...params, location: location.value, supplier: supplier.value});
    const response = await fetch(url, {headers: {'X-Workspace-Revision': form.elements.workspace_revision.value}});
    if (!response.ok || response.redirected) throw Error();
    return response.json();
  }

  function describe(row, item) {
    if (!row.isConnected || sku(row) !== key(item.sku)) return;
    row.dataset.resolved = sku(row);
    row.querySelector('[data-info]').textContent = item.label;
    row.querySelector('[data-unit]').textContent = item.unit;
    const cost = field(row, 'unit_cost');
    if (cost.value && !cost.dataset.auto) return;
    cost.value = item.cost;
    cost.dataset.auto = '1';
    row.querySelector('[data-source]').textContent = item.source || 'Enter cost';
  }

  function clear(row) {
    delete row.dataset.resolved;
    row.querySelector('[data-info]').textContent = '';
    row.querySelector('[data-unit]').textContent = '';
    const cost = field(row, 'unit_cost');
    if (cost.dataset.auto) cost.value = '';
    row.querySelector('[data-source]').textContent = cost.value ? 'Check entered cost' : '';
  }

  function find(event) {
    const input = event.target;
    if (input.matches('[name$="-unit_cost"]') && event.type === 'input') {
      delete input.dataset.auto;
      input.closest('tr').querySelector('[data-source]').textContent = '';
      return;
    }
    if (!input.matches('[list="choices"]')) return;
    const row = input.closest('tr');
    const seq = ++search;
    clearTimeout(timer);
    const exact = options.find(item => key(item.sku) === sku(row));
    if (event.type === 'input') clear(row);
    if (exact) describe(row, exact);
    choices.replaceChildren();
    const value = input.value.trim();
    timer = setTimeout(async () => {
      try {
        const data = await load({lookup: value});
        if (seq !== search || !input.isConnected || value !== input.value.trim()) return;
        options = data.results;
        for (const item of options) {
          choices.append(new Option(item.label, item.sku));
          if (key(item.sku) === sku(row)) describe(row, item);
        }
      } catch {
        if (seq === search) note.textContent = 'Product lookup failed. Check your location and refresh.';
      }
    }, 180);
  }
  rows.addEventListener('focusin', find);
  rows.addEventListener('input', find);
  // A fast Tab to the next SKU can cancel the debounced dropdown search.
  rows.addEventListener('change', async event => {
    if (!event.target.matches('[list="choices"]')) return;
    const row = event.target.closest('tr');
    const current = generation;
    if (!sku(row) || row.dataset.resolved === sku(row)) return;
    try {
      const data = await load({lookup: event.target.value.trim()});
      const item = data.results.find(entry => key(entry.sku) === sku(row));
      if (item && current === generation) describe(row, item);
    } catch {
      note.textContent = 'Could not check the SKU. Review the unit cost before saving.';
    }
  });

  async function refresh() {
    const current = ++generation;
    ++search;
    clearTimeout(timer);
    options = [];
    choices.replaceChildren();
    controls();
    note.textContent = '';
    const existing = all().filter(row => sku(row));
    existing.forEach(clear);
    if (!existing.length) return;
    try {
      const data = await load({skus: JSON.stringify(existing.map(row => field(row, 'sku').value.trim()))});
      if (current !== generation) return;
      for (const row of existing) {
        const item = data.results.find(item => key(item.sku) === sku(row));
        if (item) describe(row, item);
      }
    } catch {
      note.textContent = 'Could not refresh stock and prices. Review the order before saving.';
    }
  }
  supplier.addEventListener('change', refresh);
  location.addEventListener('change', refresh);

  for (const button of bulk) button.onclick = async () => {
    if (busy || !location.value) return;
    const current = generation;
    busy = true;
    controls();
    note.textContent = 'Checking available stock and open orders…';
    try {
      const data = await load({populate: button.dataset.populate});
      if (current !== generation) return;
      const used = new Set(all().map(sku));
      const empty = all().filter(row => ![...row.querySelectorAll('input')].some(input => input.value));
      let added = 0, duplicates = 0, full = false;
      for (const item of data.results) {
        if (used.has(key(item.sku))) { duplicates++; continue; }
        if (!empty.length && rows.children.length >= limit) { full = true; break; }
        const row = empty.shift() || append();
        field(row, 'sku').value = item.sku;
        field(row, 'quantity').value = item.quantity;
        describe(row, item);
        used.add(key(item.sku));
        added++;
      }
      note.textContent = [
        added ? 'Added ' + added + ' item(s).' : 'No new items added.',
        duplicates ? duplicates + ' already listed.' : '',
        data.skipped ? data.skipped + ' skipped due to open orders or unit limits.' : '',
        full ? '100-line limit reached. Additional items were left out.' : '',
      ].join(' ');
    } catch {
      note.textContent = 'Could not load stock. Check your access and try again.';
    } finally {
      busy = false;
      controls();
    }
  };
  refresh();
})();
