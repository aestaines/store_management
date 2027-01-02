(() => {
  'use strict';
  const groups = document.getElementById('catalog-groups');
  const more = document.getElementById('catalog-load-more');
  const status = document.getElementById('catalog-load-status');
  const count = document.getElementById('catalog-count');
  if (!groups) return;
  // Catch failed/missing images (including errors before this deferred script).
  const showPlaceholder = img => {
    img.hidden = true;
    img.parentElement.classList.remove('has-photo');
  };
  groups.addEventListener('error', event => {
    if (event.target.tagName === 'IMG') showPlaceholder(event.target);
  }, true);
  groups.querySelectorAll('img').forEach(img => {
    if (img.complete && !img.naturalWidth) showPlaceholder(img);
  });
  const dialog = document.getElementById('product-dialog');
  const detail = document.getElementById('product-dialog-content');
  let opener, productRequest;
  if (dialog && detail && typeof dialog.showModal === 'function' && window.fetch && window.initializeCustomerProduct) {
    const closeButton = dialog.querySelector('.product-dialog-close');
    const isPending = () => !!detail.querySelector('[data-product-picker][data-pending]');
    const close = () => { if (!isPending() && dialog.open) dialog.close(); };
    closeButton.addEventListener('click', close);
    dialog.addEventListener('cancel', event => { if (isPending()) event.preventDefault(); });
    dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
    dialog.addEventListener('close', () => {
      productRequest?.abort();
      detail.querySelectorAll('video').forEach(video => video.pause());
      detail.replaceChildren();
      opener?.focus({preventScroll:true});
    });
    groups.addEventListener('click', async event => {
      const link = event.target.closest('[data-product-open]');
      if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      if (dialog.open) return;
      event.preventDefault();
      opener = link;
      const target = new URL(link.href, location.href);
      if (target.origin !== location.origin) { location.href = link.href; return; }
      const message = document.createElement('div');
      message.className = 'product-dialog-message';
      message.setAttribute('role', 'status');
      message.textContent = 'Loading product…';
      detail.replaceChildren(message);
      dialog.showModal();
      closeButton.focus();
      const request = new AbortController();
      productRequest = request;
      target.searchParams.set('fragment', '1');
      try {
        const response = await fetch(target, {credentials:'same-origin', headers:{Accept:'application/json'}, cache:'no-store', signal:request.signal});
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Product unavailable');
        const data = await response.json();
        if (typeof data.html !== 'string') throw new Error('Invalid response');
        if (!dialog.open || productRequest !== request) return;
        detail.innerHTML = data.html; // Server-rendered and escaped published buyer projection.
        window.initializeCustomerProduct(detail.querySelector('[data-product-picker]'));
      } catch (error) {
        if (!dialog.open || productRequest !== request || error.name === 'AbortError') return;
        message.textContent = 'Could not load this product.';
        const fallback = document.createElement('a');
        fallback.href = link.href;
        fallback.textContent = 'Open product page';
        message.append(fallback);
        detail.replaceChildren(message);
      }
    });
  }
  if (!more || !status || !window.fetch) return;

  const known = new Set(Array.from(groups.querySelectorAll('[data-product]'), card => card.dataset.product));
  const sections = new Map(Array.from(groups.querySelectorAll('[data-category]'),
    section => [section.dataset.category, section.querySelector('.catalog-grid')]));
  let loading = false;
  let observer;
  let next = more.href;

  const append = html => {
    const template = document.createElement('template');
    template.innerHTML = html; // Escaped server-rendered buyer projection, not user-supplied markup.
    template.content.querySelectorAll('[data-category]').forEach(section => {
      const grid = section.querySelector('.catalog-grid');
      if (!grid) return;
      Array.from(grid.children).forEach(card => {
        if (!card.dataset.product || known.has(card.dataset.product)) card.remove();
        else known.add(card.dataset.product);
      });
      if (!grid.children.length) return;
      const existing = sections.get(section.dataset.category);
      if (existing) existing.append(...Array.from(grid.children));
      else {
        sections.set(section.dataset.category, grid);
        groups.append(section);
      }
    });
  };
  const updateCount = total => {
    const value = Number(total);
    const totalLabel = value.toLocaleString();
    if (count) count.textContent = totalLabel + (value === 1 ? ' item' : ' items');
    status.textContent = 'Showing ' + known.size.toLocaleString() + ' of ' + totalLabel + ' products';
  };
  async function load() {
    if (loading || !next) return;
    loading = true;
    if (observer) observer.unobserve(more);
    more.setAttribute('aria-disabled', 'true');
    more.textContent = 'Loading products…';
    status.textContent = 'Loading more products…';
    try {
      const url = new URL(next, location.href);
      if (url.origin !== location.origin || url.pathname !== location.pathname) throw new Error('Invalid catalog URL');
      url.searchParams.set('fragment', '1');
      const response = await fetch(url, {credentials:'same-origin', headers:{Accept:'application/json'}, cache:'no-store'});
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Catalog unavailable');
      const result = await response.json();
      if (typeof result.html !== 'string' || !Number.isInteger(result.total)) throw new Error('Invalid response');
      append(result.html);
      updateCount(result.total);
      next = result.next_url;
      if (!next) {
        more.hidden = true;
        status.textContent += " · You've reached the end of the catalog.";
      } else {
        more.href = next;
        more.textContent = 'Load more products ↓';
      }
    } catch (error) {
      more.textContent = 'Retry loading products';
      status.textContent = 'Could not load more products. Retry or refresh the catalog.';
      return; // Don't repeatedly retry while visible.
    } finally {
      loading = false;
      more.removeAttribute('aria-disabled');
    }
    if (next && observer) observer.observe(more);
  }
  more.addEventListener('click', event => { event.preventDefault(); load(); });
  if ('IntersectionObserver' in window) {
    observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) load();
    }, {rootMargin:'350px 0px'});
    observer.observe(more);
  }
})();
