// The original select owns the submitted ID and remains usable without Bootstrap.
(() => {
  const parents = document.getElementById('branch-parents');
  if (parents) {
    const map = JSON.parse(parents.textContent);
    const business = document.getElementById('id_business_entity');
    const branch = document.getElementById('id_store');
    const choices = Array.from(branch.options);
    function filterBranches() {
      const previous = branch.value;
      const matches = choices.filter(o => map[o.value] === business.value);
      const message = !business.value ? 'Choose a business first' :
        matches.length ? 'Select a branch' : 'No branches found for this business';
      branch.replaceChildren(new Option(message, ''), ...matches);
      branch.value = matches.some(o => o.value === previous) ? previous : '';
      branch.dispatchEvent(new Event('change', {bubbles:true}));
    }
    business.addEventListener('change', filterBranches);
    window.addEventListener('pageshow', filterBranches);
    filterBranches();
  }
  if (!window.bootstrap?.Dropdown) return;
  document.querySelectorAll('[data-searchable-select]').forEach(root => {
    const select = root.querySelector('select');
    if (!select || select.disabled || select.multiple) return;
    const toggle = root.querySelector('button');
    const search = root.querySelector('input[type=search]');
    const list = root.querySelector('.org-picker-options');
    const empty = root.querySelector('[role=status]');
    const dropdown = bootstrap.Dropdown.getOrCreateInstance(toggle);
    const options = () => Array.from(select.options).filter(o => !o.disabled && (o.value || !select.required));
    const label = select.labels[0];
    toggle.id = select.id + '_toggle';
    if (label) {
      label.id ||= select.id + '_label';
      label.htmlFor = toggle.id;
      toggle.setAttribute('aria-labelledby', label.id + ' ' + toggle.id);
    }
    for (const attr of ['aria-invalid', 'aria-describedby']) {
      if (select.hasAttribute(attr)) toggle.setAttribute(attr, select.getAttribute(attr));
    }

    function render() {
      const query = search.value.trim().toLowerCase();
      const items = document.createDocumentFragment();
      for (const option of options()) {
        if (!option.text.toLowerCase().includes(query)) continue;
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'dropdown-item rounded text-wrap';
        item.textContent = option.text;
        item.dataset.value = option.value;
        if (option.selected) item.setAttribute('aria-current', 'true');
        items.append(item);
      }
      empty.hidden = !!items.childElementCount;
      list.replaceChildren(items);
      list.scrollTop = 0;
      dropdown.update();
    }
    function sync() {
      toggle.textContent = select.selectedOptions[0]?.text || 'Select an option';
    }

    list.addEventListener('click', event => {
      const item = event.target.closest('button');
      if (!item) return;
      select.value = item.dataset.value;
      select.dispatchEvent(new Event('change', {bubbles: true}));
      dropdown.hide();
      toggle.focus();
    });
    toggle.addEventListener('shown.bs.dropdown', () => {
      search.value = '';
      render();
      search.focus();
    });
    search.addEventListener('input', render);
    search.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.isComposing) {
        event.preventDefault();
        if (list.childElementCount === 1) list.firstElementChild.click();
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        event.stopPropagation();
        list.firstElementChild?.focus();
      }
    });
    select.addEventListener('invalid', event => {
      event.preventDefault();
      toggle.classList.add('is-invalid');
      toggle.setAttribute('aria-invalid', 'true');
      toggle.focus();
      dropdown.show();
    });
    select.addEventListener('change', () => {
      sync();
      toggle.classList.remove('is-invalid');
      toggle.removeAttribute('aria-invalid');
    });
    window.addEventListener('pageshow', sync);
    sync();
    select.hidden = true;
    toggle.hidden = false;
  });
})();
