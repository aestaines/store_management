// Delegate to dynamically added rows. Native selects retain values, validation and change handlers.
(() => {
  if (!window.HTMLDialogElement) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'choice-search card-body';
  dialog.setAttribute('aria-labelledby', 'choice-heading');
  dialog.innerHTML = `
    <div class="d-flex align-items-center justify-content-between mb-3">
      <h2 class="h5 mb-0" id="choice-heading"></h2>
      <button type="button" class="btn-close" aria-label="Close"></button>
    </div>
    <input type="search" class="form-control" autocomplete="off" aria-label="Search choices" autofocus>
    <p class="small text-body-secondary my-2" role="status"></p>
    <div class="list-group overflow-auto"></div>
    <button type="button" class="btn btn-primary mt-3" hidden>Apply selection</button>`;
  document.body.append(dialog);
  const input = dialog.querySelector('input');
  const list = dialog.querySelector('.list-group');
  const status = dialog.querySelector('[role=status]');
  const apply = dialog.lastElementChild;
  const triggers = new Map();
  const clear = document.createElement('button');
  clear.type = 'button';
  clear.className = 'btn btn-outline-secondary mt-3 me-2';
  clear.textContent = 'Clear selection';
  clear.hidden = true;
  clear.onclick = () => {
    values.clear();
    input.value = '';
    search();
    input.focus();
  };
  apply.before(clear);
  let select, timer, controller, values;
  function updateCount() {
    if (select.multiple) apply.textContent = values.size ? 'Apply selection (' + values.size + ')' : 'Apply selection';
  }
  function stop() {
    clearTimeout(timer);
    controller?.abort();
  }
  dialog.querySelector('.btn-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    stop();
    list.replaceChildren();
    values = null;
    if (select?.isConnected) (triggers.get(select) || select).focus({preventScroll:true});
    select = null;
  });
  function commit() {
    if (!select?.isConnected || select.disabled) return dialog.close();
    const target = select;
    dialog.close();
    target.dispatchEvent(new Event('input', {bubbles:true}));
    target.dispatchEvent(new Event('change', {bubbles:true}));
  }
  apply.onclick = () => {
    for (const option of select.options) option.selected = values.has(option);
    commit();
  };
  function render(options, remote, offset = 0) {
    const fragment = document.createDocumentFragment();
    const end = offset + 50;
    for (const option of options.slice(offset, end)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'list-group-item list-group-item-action text-break';
      button.textContent = option.text || 'Clear selection';
      function mark() {
        const active = remote ? select.value === option.value : values.has(option);
        button.classList.toggle('active', active);
        button.setAttribute('aria-pressed', String(active));
      }
      mark();
      button.onclick = () => {
        if (select.multiple) {
          if (values.has(option)) values.delete(option);
          else values.add(option);
          mark();
          updateCount();
          return;
        }
        if (remote) select.replaceChildren(select.options[0], option);
        option.selected = true;
        commit();
      };
      fragment.append(button);
    }
    if (end < options.length) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'list-group-item list-group-item-action fw-bold';
      more.textContent = 'Show more results';
      more.onclick = () => render(options, remote, end);
      fragment.append(more);
    }
    if (offset) {
      list.lastElementChild.replaceWith(fragment);
      list.children[offset].focus();
    } else {
      list.replaceChildren(fragment);
      list.scrollTop = 0;
    }
    status.textContent = !options.length ? 'No matches found.' :
      remote && options.length === 20 ? 'First 20 matches. Type more to narrow the list.' :
      options.length + (options.length === 1 ? ' match' : ' matches');
  }
  function search() {
    stop();
    const q = input.value.trim();
    if (select.hasAttribute('data-product-search')) {
      list.replaceChildren();
      status.textContent = q ? 'Searching…' : 'Type a product name, SKU or barcode.';
      if (!q) return;
      controller = new AbortController();
      const {signal} = controller;
      timer = setTimeout(async () => {
        try {
          const url = new URL(location.href);
          url.searchParams.set('lookup', q);
          const response = await fetch(url, {signal});
          if (!response.ok) throw new Error();
          const {items} = await response.json();
          if (!signal.aborted) render(items.map(item =>
            new Option(item.sku + ' · ' + item.name + ' (' + item.unit + ')', item.id)), true);
        } catch {
          if (!signal.aborted) status.textContent = 'Search unavailable. Check your connection and branch access.';
        }
      }, 180);
      return;
    }
    const term = q.toLowerCase();
    const matches = [];
    for (const option of select.options) {
      if (option.disabled || option.hidden || option.closest('optgroup:disabled, optgroup[hidden]')) continue;
      if (option.value === '' && select.required) continue;
      if (q && !option.text.toLowerCase().includes(term)) continue;
      matches.push(option);
    }
    if (triggers.has(select)) matches.sort((a,b) => Number(values.has(b)) - Number(values.has(a)));
    render(matches, false);
  }
  function open(event) {
    const target = event.target.closest('select');
    if (!target || target.matches(':disabled') || target.hidden || target.closest('[data-searchable-select],[data-native-select]')) return;
    const remote = target.hasAttribute('data-product-search');
    if (!remote && target.options.length < 20) return;
    const key = event.key;
    if (key && !['Enter',' ','ArrowDown','ArrowUp'].includes(key) && (key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey)) return;
    event.preventDefault();
    show(target, key);
  }
  function show(target, key = '') {
    if (dialog.open || target.disabled) return;
    const remote = target.hasAttribute('data-product-search');
    const parent = target.closest('.modal.show,dialog[open]') || document.body;
    if (dialog.parentNode !== parent) parent.append(dialog);
    select = target;
    values = new Set(select.selectedOptions);
    dialog.querySelector('h2').textContent = select.getAttribute('aria-label') ||
      select.labels?.[0]?.firstChild?.textContent.trim() || select.options[0]?.text || 'Choose an option';
    input.placeholder = remote ? 'Search name, SKU or barcode' : 'Search choices';
    input.value = key?.length === 1 ? key.trim() : '';
    apply.hidden = !select.multiple;
    clear.hidden = !triggers.has(target);
    updateCount();
    search();
    dialog.showModal();
    input.focus();
  }
  // Keep native values for Django validation, pagination, exports and dependent choices.
  document.querySelectorAll('select[multiple][data-filter-picker]').forEach(target => {
    const toggle = document.createElement('button');
    const label = target.labels[0];
    const name = target.dataset.filterPicker;
    toggle.type = 'button';
    toggle.id = target.id + '_picker';
    toggle.className = 'form-select w-100 mw-100 text-start text-truncate';
    toggle.setAttribute('aria-haspopup', 'dialog');
    if (label) label.htmlFor = toggle.id;
    target.setAttribute('aria-label', label?.textContent.trim() || name);
    triggers.set(target, toggle);
    function refresh() {
      const names = Array.from(target.selectedOptions, option => option.text);
      toggle.disabled = target.disabled || !target.options.length;
      toggle.textContent = !target.options.length ? 'No ' + name + ' available' :
        !names.length ? 'All ' + name : names.length === 1 ? names[0] : names.length + ' selected · ' + names.join(', ');
      toggle.title = names.join(', ') || toggle.textContent;
      toggle.setAttribute('aria-label', name + ' – ' + toggle.textContent);
    }
    toggle.onclick = () => show(target);
    target.hidden = true;
    target.after(toggle);
    target.addEventListener('change', refresh);
    new MutationObserver(refresh).observe(target, {childList:true, attributes:true, attributeFilter:['disabled']});
    window.addEventListener('pageshow', refresh);
    refresh();
  });
  input.oninput = search;
  dialog.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'Enter' && event.target === input) {
      event.preventDefault();
      list.firstElementChild?.click();
    } else if (['ArrowDown','ArrowUp'].includes(event.key)) {
      event.preventDefault();
      const next = event.key === 'ArrowDown';
      const focused = list.contains(event.target) ? event.target : null;
      (next ? (focused ? focused.nextElementSibling : list.firstElementChild)
        : (focused?.previousElementSibling || input))?.focus();
    }
  });
  document.addEventListener('mousedown', event => { if (event.button === 0) open(event); }, true);
  document.addEventListener('click', open, true);
  document.addEventListener('keydown', open, true);
})();
