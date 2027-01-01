(() => {
  const panels = document.querySelectorAll('.workspace-pop');
  document.addEventListener('click', e => {
    for (const panel of panels) if (!panel.contains(e.target)) panel.open = false;
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') for (const panel of panels) if (panel.open) {
      panel.open = false;
      panel.querySelector('summary').focus();
    }
  });
  const search = document.querySelector('.workspace-switch input[type=search]');
  if (!search) return;
  const root = search.closest('details');
  document.querySelector('[data-choose-branch]')?.addEventListener('click', event => {
    event.stopPropagation();
    root.open = true;
    search.focus();
  });
  const list = root.querySelector('#branch-results');
  const status = root.querySelector('[role=status]');
  let revision = 0, timer;
  function refresh() {
    const request = ++revision;
    clearTimeout(timer);
    list.replaceChildren();
    status.textContent = 'Loading branches…';
    timer = setTimeout(async () => {
      try {
        const response = await fetch(list.dataset.url + '?' + new URLSearchParams({q: search.value}));
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (request !== revision) return;
        const pinned = root.querySelector('.branch-current');
        const options = data.results.filter(row => !pinned || String(row.id) !== list.dataset.current);
        for (const row of options) {
          const button = document.createElement('button');
          button.name = 'branch';
          button.value = row.id;
          button.dataset.confirmLabel = 'Switch branch';
          button.className = 'btn text-start d-block w-100 text-wrap text-break mb-1 ' +
            (button.value === list.dataset.current ? 'btn-primary' : 'btn-light');
          const business = document.createElement('small');
          business.className = 'd-block';
          business.textContent = row.business;
          const label = document.createElement('span');
          label.className = 'fw-semibold';
          label.textContent = row.branch;
          button.append(business, label);
          if (row.preferred) {
            const badge = document.createElement('span');
            badge.className = 'badge text-bg-secondary ms-2';
            badge.textContent = 'Default';
            button.append(badge);
          }
          list.append(button);
        }
        status.textContent = data.more ? 'First 25 matches. Refine your search.' :
          options.length ? '' : data.results.length ? 'Already operating here.' : 'No matching branches.';
      } catch {
        if (request === revision) status.textContent = 'Unable to load branches. Try searching again.';
      }
    }, 180);
  }
  root.addEventListener('toggle', () => { if (root.open) { search.value = ""; search.focus(); refresh(); } });
  search.addEventListener('input', refresh);
})();
