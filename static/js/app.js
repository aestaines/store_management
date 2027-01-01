
(function () {
  const body = document.body;

  // ---- sidebar: collapse on desktop, slide-in on mobile
  const toggle = document.getElementById('sidebarToggle');
  const overlay = document.getElementById('sidebarOverlay');
  const desktop = window.matchMedia('(min-width: 992px)');

  function syncSidebarToggle() {
    if (!toggle) return;
    toggle.setAttribute('aria-expanded', String(desktop.matches
      ? !body.classList.contains('sidebar-collapsed')
      : body.classList.contains('sidebar-open')));
  }
  if (toggle) {
    try {
      if (localStorage.getItem('sidebarCollapsed') === '1' && desktop.matches) {
        body.classList.add('sidebar-collapsed');
      }
    } catch (e) {}

    syncSidebarToggle();
    desktop.addEventListener('change', syncSidebarToggle);
    toggle.addEventListener('click', function () {
      if (desktop.matches) {
        body.classList.toggle('sidebar-collapsed');
        try {
          localStorage.setItem(
            'sidebarCollapsed',
            body.classList.contains('sidebar-collapsed') ? '1' : '0'
          );
        } catch (e) {}
      } else {
        body.classList.toggle('sidebar-open');
      }
      syncSidebarToggle();
    });

    if (overlay) {
      overlay.addEventListener('click', function () {
        body.classList.remove('sidebar-open');
        syncSidebarToggle();
      });
    }
  }

  // ---- preserve sidebar scroll position during navigation
  const sidebar = document.getElementById('sidebar');
  const sidebarScrollKey = 'sidebarScrollTop';
  const navigationKey = 'sidebarNavigation';

  if (sidebar) {
    try {
      const savedPosition = sessionStorage.getItem(sidebarScrollKey);
      const navigatedFromSidebar = sessionStorage.getItem(navigationKey);

      if (savedPosition !== null && navigatedFromSidebar === '1') {
        requestAnimationFrame(function () {
          sidebar.scrollTop = parseInt(savedPosition, 10) || 0;
          window.scrollTo(0, 0);
        });
      }

      sessionStorage.removeItem(sidebarScrollKey);
      sessionStorage.removeItem(navigationKey);
    } catch (e) {}

    // Save sidebar position before navigating to any internal page
    document.addEventListener('click', function (e) {
      const link = e.target.closest('a[href]');

      if (!link) return;
      if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      if (link.target === '_blank' || link.hasAttribute('download')) return;

      try {
        const target = new URL(link.href, window.location.href);

        if (target.origin !== window.location.origin) return;

        // Ignore links that only navigate to an anchor on the same page
        if (
          target.pathname === window.location.pathname &&
          target.search === window.location.search &&
          target.hash
        ) return;

        sessionStorage.setItem(sidebarScrollKey, sidebar.scrollTop);
        sessionStorage.setItem(navigationKey, '1');
      } catch (e) {}
    });
  }

  // ---- toast notifications (Django messages)
  document.querySelectorAll('.js-toast').forEach(function (el) {
    if (window.bootstrap) new bootstrap.Toast(el).show();
  });

  // Replay exactly one accepted submission, including its named submit button.
  const approved = new WeakSet();
  document.addEventListener('submit', function (e) {
    const form = e.target;
    const submitter = e.submitter;
    const message = submitter?.dataset.confirm || form.dataset.confirm;
    if (message && !approved.has(form)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      const danger = submitter?.matches('.btn-danger,.btn-outline-danger,.text-danger') ||
        /^(delete|remove|archive|disable|deactivate|cancel|revoke|sign out|reject)\b/i.test(message);
      const label = submitter?.dataset.confirmLabel || submitter?.textContent.trim() ||
        submitter?.title || submitter?.getAttribute('aria-label') || 'Continue';
      window.aesConfirm?.({
        title: submitter?.dataset.confirmTitle || form.dataset.confirmTitle || 'Confirm action',
        message, label, danger: Boolean(danger), trigger: submitter
      }).then(accepted => {
        if (!accepted || !form.isConnected ||
            (submitter && (submitter.form !== form || submitter.disabled)) ||
            message !== (submitter?.dataset.confirm || form.dataset.confirm)) return;
        approved.add(form);
        try {
          if (submitter) form.requestSubmit(submitter);
          else form.requestSubmit();
        } finally {
          approved.delete(form);
        }
      });
      return;
    }

    // ---- loading indicator on the submit button
    const btn = (e.submitter && e.submitter.tagName === 'BUTTON')
      ? e.submitter
      : form.querySelector('button[type=submit], button:not([type])');

    if (btn && !form.hasAttribute('data-no-loading')) {
      setTimeout(function () {
        if (e.defaultPrevented) return;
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
