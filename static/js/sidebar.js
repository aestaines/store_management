// Filter only the menu links rendered by the server. Native disclosures work without JS.
(() => {
  const sidebar = document.getElementById('sidebar');
  const nav = document.getElementById('sidebarNav');
  const input = document.getElementById('sidebarSearch');
  const toggle = document.getElementById('sidebarToggle');
  const controls = document.getElementById('sidebarSearchControls');
  if (!sidebar || !nav || !input || !controls) return;

  const groups = Array.from(nav.querySelectorAll('[data-sidebar-group]'));
  const links = Array.from(nav.querySelectorAll('[data-sidebar-link]'));
  const clear = controls.querySelector('[data-sidebar-clear]');
  const expand = controls.querySelector('[data-sidebar-search-expand]');
  const empty = document.getElementById('sidebarSearchEmpty');
  const status = document.getElementById('sidebarSearchStatus');
  const desktop = window.matchMedia('(min-width: 992px)');
  const compact = () => desktop.matches && document.body.classList.contains('sidebar-collapsed');
  const key = 'aesbizniz-sidebar-groups-v1:' + sidebar.dataset.sidebarScope;
  let saved = {};
  try {
    const raw = JSON.parse(sessionStorage.getItem(key) || '{}');
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) saved = raw;
  } catch (_) {}
  let searching = false;
  let beforeSearch = new Map();

  function saveGroupStates() {
    for (const group of groups) saved[group.dataset.sidebarGroup] = group.open;
    try { sessionStorage.setItem(key, JSON.stringify(saved)); } catch (_) {}
  }

  groups.forEach(group => {
    // The selected page is always discoverable after navigation, even if the
    // operator previously closed its group.
    if (!group.classList.contains('is-current') && typeof saved[group.dataset.sidebarGroup] === 'boolean') {
      group.open = saved[group.dataset.sidebarGroup];
    }
    group.addEventListener('toggle', () => {
      if (searching) return;
      saveGroupStates();
    });
    group.querySelector('summary').addEventListener('click', event => {
      if (!compact() || !toggle) return;
      event.preventDefault();
      toggle.click();
      group.open = true;
      group.querySelector('summary').focus({preventScroll: true});
    });
  });

  const normalize = value => value.toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  function filter() {
    const terms = normalize(input.value.trim()).split(/\s+/).filter(Boolean);
    const next = terms.length > 0;
    if (next && !searching) {
      beforeSearch = new Map(groups.map(group => [group, group.open]));
      // Native details toggle events are asynchronous; record the exact state
      // before filtering even when typing immediately after a disclosure click.
      saveGroupStates();
    }
    if (!next && searching) {
      for (const group of groups) {
        group.open = beforeSearch.get(group) ?? group.classList.contains('is-current');
      }
      beforeSearch.clear();
      saveGroupStates();
    }
    searching = next;
    let count = 0;
    for (const link of links) {
      const group = link.closest('[data-sidebar-group]');
      const haystack = normalize([link.dataset.menuLabel, group?.dataset.menuLabel || ''].join(' '));
      link.hidden = next && !terms.every(term => haystack.includes(term));
      if (!link.hidden) count++;
    }
    for (const group of groups) {
      const visible = Boolean(group.querySelector('[data-sidebar-link]:not([hidden])'));
      group.hidden = next && !visible;
      if (next && visible) group.open = true;
    }
    clear.hidden = !input.value;
    empty.hidden = !next || count !== 0;
    status.textContent = next ? (count === 1 ? '1 matching menu item' : count + ' matching menu items') : '';
  }
  function reset(focus = false) {
    input.value = '';
    filter();
    if (focus) input.focus();
  }
  input.addEventListener('input', filter);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape' && input.value) {
      event.preventDefault();
      reset(true);
    }
    if (event.key === 'ArrowDown' && searching) {
      const first = links.find(link => !link.hidden && (!link.closest('details') || link.closest('details').open));
      if (first) {
        event.preventDefault();
        first.focus();
      }
    }
  });
  clear.addEventListener('click', () => reset(true));
  expand.addEventListener('click', () => {
    if (compact() && toggle) toggle.click();
    input.focus();
  });
  toggle?.addEventListener('click', () => {
    // Never leave an invisible filter active in desktop icon-only mode.
    if (compact()) reset();
  });
  desktop.addEventListener('change', () => { if (compact()) reset(); });
  controls.hidden = false;
})();
