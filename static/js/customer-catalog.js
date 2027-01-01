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
  let adding = false;
  if (window.fetch) groups.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.matches('[data-cart-add]')) return;
    event.preventDefault();
    const feedback = form.querySelector('[data-cart-status]');
    if (adding) { feedback.textContent = 'Please wait for the previous item.'; return; }
    const button = form.querySelector('button');
    adding = true;
    button.disabled = true;
    feedback.textContent = 'Adding…';
    try {
      const response = await fetch(form.action, {
        method: 'POST', body: new FormData(form), credentials: 'same-origin',
        headers: {Accept: 'application/json'}
      });
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Cart unavailable. Check your cart or refresh the catalog.');
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Item unavailable. Refresh the catalog.');
      const cartCount = document.getElementById('catalog-cart-count');
      if (cartCount) cartCount.textContent = result.count;
      feedback.textContent = result.message;
    } catch (error) {
      feedback.textContent = error.message || 'Could not update cart. Check your cart before retrying.';
    } finally {
      adding = false;
      button.disabled = false;
    }
  });
  if (!more || !status || !window.fetch) return;

  const known = new Set(Array.from(groups.querySelectorAll('[data-listing]'), card => card.dataset.listing));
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
        if (!card.dataset.listing || known.has(card.dataset.listing)) card.remove();
        else known.add(card.dataset.listing);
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
