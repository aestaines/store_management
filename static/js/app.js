(function () {
  const body = document.body;
  const sidebar = document.getElementById('sidebar');
  const toggle = document.getElementById('sidebarToggle');
  const desktop = window.matchMedia('(min-width: 992px)');

  if (sidebar && toggle) {
    const search = sidebar.querySelector('#menuSearch');
    const groups = Array.from(sidebar.querySelectorAll('details'));
    const key = 'menuGroups:' + sidebar.querySelector('nav').dataset.user;
    const expanded = new Set();
    try {
      if (localStorage.getItem('sidebarCollapsed') === '1') body.classList.add('sidebar-collapsed');
      const saved = JSON.parse(localStorage.getItem(key) || '[]');
      if (Array.isArray(saved)) saved.forEach(id => expanded.add(id));
    } catch {}
    for (const group of groups) {
      if (group.open) expanded.add(group.dataset.group);
      group.open = expanded.has(group.dataset.group);
      group.querySelector('summary').addEventListener('click', event => {
        if (desktop.matches && body.classList.contains('sidebar-collapsed')) {
          event.preventDefault();
          setCompact(false);
          group.open = true;
        }
      });
      group.addEventListener('toggle', () => {
        if (search.value.trim()) return;
        if (group.open) expanded.add(group.dataset.group);
        else expanded.delete(group.dataset.group);
        try { localStorage.setItem(key, JSON.stringify([...expanded])); } catch {}
      });
    }

    function syncMenu() {
      const mobileOpen = body.classList.contains('sidebar-open');
      sidebar.inert = !desktop.matches && !mobileOpen;
      document.getElementById('main').inert = !desktop.matches && mobileOpen;
      toggle.setAttribute('aria-expanded', desktop.matches ? !body.classList.contains('sidebar-collapsed') : mobileOpen);
    }
    function setCompact(compact) {
      if (compact && search.value) {
        search.value = '';
        filterMenu();
      }
      body.classList.toggle('sidebar-collapsed', compact);
      try { localStorage.setItem('sidebarCollapsed', compact ? '1' : '0'); } catch {}
      syncMenu();
    }
    function closeMenu() {
      body.classList.remove('sidebar-open');
      syncMenu();
      toggle.focus();
    }
    function filterMenu() {
      const term = search.value.trim().toLowerCase();
      let count = 0;
      for (const link of sidebar.querySelectorAll('.nav-link')) {
        const label = link.closest('details')?.querySelector('summary').textContent || '';
        link.hidden = !(label + ' ' + link.textContent).toLowerCase().includes(term);
        if (!link.hidden) count++;
      }
      for (const group of groups) {
        group.hidden = !group.querySelector('.nav-link:not([hidden])');
        group.open = term ? !group.hidden : expanded.has(group.dataset.group);
      }
      document.getElementById('menuEmpty').hidden = count !== 0;
      sidebar.scrollTop = 0;
    }
    search.addEventListener('input', filterMenu);
    toggle.addEventListener('click', () => {
      if (desktop.matches) return setCompact(!body.classList.contains('sidebar-collapsed'));
      body.classList.add('sidebar-open');
      syncMenu();
      document.getElementById('sidebarClose').focus();
    });
    document.getElementById('sidebarOverlay').addEventListener('click', closeMenu);
    document.getElementById('sidebarClose').addEventListener('click', closeMenu);
    sidebar.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      if (search.value) {
        event.preventDefault();
        search.value = '';
        filterMenu();
        search.focus();
      } else if (!desktop.matches) closeMenu();
    });
    desktop.addEventListener('change', () => {
      body.classList.remove('sidebar-open');
      syncMenu();
    });
    syncMenu();
    const current = sidebar.querySelector('[aria-current="page"]');
    if (current) requestAnimationFrame(() => {
      const target = current.offsetHeight ? current : current.closest('details')?.querySelector('summary');
      target?.scrollIntoView({block: 'nearest'});
    });
  }

  // ---- toast notifications (Django messages)
  document.querySelectorAll('.js-toast').forEach(function (el) {
    new bootstrap.Toast(el).show();
  });

  // ---- confirmation dialog for forms with data-confirm
  const modalEl = document.getElementById('confirmModal');
  const modal = modalEl ? new bootstrap.Modal(modalEl) : null;
  let pendingForm = null;

  if (modal) {
    document.getElementById('confirmOk').addEventListener('click', function () {
      if (pendingForm) {
        const f = pendingForm;
        pendingForm = null;
        modal.hide();
        f.submit();
      }
    });
  }

  document.addEventListener('submit', function (e) {
    const form = e.target;

    if (form.dataset.confirm && modal) {
      e.preventDefault();
      pendingForm = form;
      document.getElementById('confirmMessage').textContent = form.dataset.confirm;
      modal.show();
      return;
    }

    // ---- loading indicator on the submit button
    const btn = (e.submitter && e.submitter.tagName === 'BUTTON')
      ? e.submitter
      : form.querySelector('button[type=submit], button:not([type])');

    if (btn && !form.hasAttribute('data-no-loading')) {
      setTimeout(function () {
        btn.dataset.html = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Please wait...';
      }, 0);
    }
  }, true);

  // restore buttons when the page is shown again from the back/forward cache
  window.addEventListener('pageshow', function (e) {
    if (e.persisted) {
      document.querySelectorAll('button[data-html]').forEach(function (b) {
        b.disabled = false;
        b.innerHTML = b.dataset.html;
      });
    }
  });
})();
