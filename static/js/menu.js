// Enhance the existing server-filtered menu. Keep its anchors and branch URLs intact.
(() => {
  const nav = document.querySelector('#sidebar nav');
  const box = nav?.querySelector('.menu-search');
  if (!box || !nav.querySelector('a.nav-link')) return;
  const input = box.querySelector('input');
  const status = box.querySelector('[role=status]');
  const desktop = matchMedia('(min-width: 992px)');
  const compact = () => desktop.matches && document.body.classList.contains('sidebar-collapsed');
  const groups = [{ links: [], open: true }];
  for (const node of Array.from(nav.children)) {
    if (node.matches('.nav-section')) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'nav-section';
      button.textContent = node.textContent;
      node.replaceWith(button);
      const group = { button, links: [], open: false };
      groups.push(group);
      button.addEventListener('click', () => {
        group.open = !group.open;
        render();
      });
    } else if (node.matches('a.nav-link')) {
      const group = groups[groups.length - 1];
      group.links.push(node);
      if (node.classList.contains('active')) group.open = true;
    }
  }

  function render() {
    const query = compact() ? '' : input.value.trim().toLowerCase();
    let count = 0;
    for (const { button, links, open } of groups) {
      const title = button?.textContent || '';
      const expanded = open || Boolean(query) || compact();
      let matches = 0;
      for (const link of links) {
        const label = title + ' ' + link.textContent;
        const match = label.toLowerCase().includes(query);
        link.hidden = !match || !expanded;
        if (match) matches++;
      }
      count += matches;
      if (button) {
        button.hidden = !matches;
        button.disabled = Boolean(query);
        button.setAttribute('aria-expanded', String(expanded));
      }
    }
    status.textContent = query && !count ? 'No matching menus' : '';
  }
  input.addEventListener('input', render);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      input.value = '';
      render();
    } else if (event.key === 'Enter' && input.value.trim()) {
      event.preventDefault();
      nav.querySelector('a.nav-link:not([hidden])')?.click();
    }
  });
  document.addEventListener('keydown', event => {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k' ||
        event.altKey || event.shiftKey || event.defaultPrevented ||
        document.querySelector('.modal.show, dialog[open]')) return;
    event.preventDefault();
    if (compact() || (!desktop.matches && !document.body.classList.contains('sidebar-open'))) {
      document.getElementById('sidebarToggle')?.click();
    }
    input.focus();
    input.select();
  });
  desktop.addEventListener('change', render);
  new MutationObserver(render).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  box.hidden = false;
  render();
})();
