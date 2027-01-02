(() => {
  const nav = document.getElementById('product-detail-tabs');
  if (!nav) return;
  const tabs = Array.from(nav.querySelectorAll('[role="tab"]'));
  const panes = tabs.map(tab => document.getElementById(tab.getAttribute('aria-controls')));
  // Keep all content visible if the markup is incomplete or scripts are unavailable.
  if (!tabs.length || panes.some(pane => !pane)) return;

  function show(index, updateUrl = false) {
    tabs.forEach((tab, i) => {
      const selected = i === index;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panes[i].hidden = !selected;
      if (!selected) panes[i].querySelectorAll('video').forEach(video => {
        if (!video.paused) video.pause();
      });
    });
    if (updateUrl) {
      // Keep the active section on refresh and when returning to this history entry.
      const fragment = '#' + panes[index].id;
      if (location.hash !== fragment) history.replaceState(history.state, '', fragment);
    }
  }

  function showFromUrl() {
    // Older links target a card inside a tab (recipe, marketing-video, storefront-publication).
    const target = document.getElementById(location.hash.slice(1));
    const pane = target?.closest('[data-product-pane]');
    show(Math.max(0, panes.indexOf(pane)));
  }

  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => show(i, true));
    tab.addEventListener('keydown', event => {
      let next;
      switch (event.key) {
        case 'ArrowRight': next = (i + 1) % tabs.length; break;
        case 'ArrowLeft': next = (i + tabs.length - 1) % tabs.length; break;
        case 'Home': next = 0; break;
        case 'End': next = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      show(next, true);
      tabs[next].focus();
    });
  });
  window.addEventListener('hashchange', showFromUrl);
  showFromUrl();
  nav.hidden = false;
})();
