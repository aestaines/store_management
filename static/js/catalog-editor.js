(() => {
  'use strict';

  function initialize(editor) {
    if (editor.dataset.initialized) return;
    editor.dataset.initialized = '1';
    const tabs = Array.from(editor.querySelectorAll('[data-catalog-tab]'));
    const panels = Array.from(editor.querySelectorAll('[data-catalog-panel]'));
    const list = editor.querySelector('[data-catalog-tabs]');
    const byKey = new Map(tabs.map(tab => [tab.dataset.catalogTab, tab]));
    function activate(key, focus = false) {
      if (!byKey.has(key)) return;
      for (const tab of tabs) {
        const active = tab.dataset.catalogTab === key;
        tab.setAttribute('aria-selected', String(active));
        tab.tabIndex = active ? 0 : -1;
      }
      for (const panel of panels) panel.hidden = panel.dataset.catalogPanel !== key;
      const selected = byKey.get(key);
      if (focus) selected.focus();
      if (list && list.scrollWidth > list.clientWidth) {
        const left = selected.offsetLeft - list.offsetLeft;
        if (left < list.scrollLeft || left + selected.offsetWidth > list.scrollLeft + list.clientWidth) {
          list.scrollLeft = left;
        }
      }
    }
    function targetFor(hash) {
      if (!hash || hash === '#') return null;
      try { return document.getElementById(decodeURIComponent(hash.slice(1))); }
      catch (_) { return null; }
    }
    function reveal(target, focus = false) {
      if (!target || !editor.contains(target)) return false;
      const panel = target.closest('[data-catalog-panel]');
      if (panel) activate(panel.dataset.catalogPanel);
      if (focus) {
        target.focus({preventScroll:true});
        target.scrollIntoView({block:'nearest'});
      }
      return true;
    }
    if (tabs.length && list) {
      editor.classList.add('catalog-editor-ready');
      list.hidden = false;
      for (const panel of panels) panel.setAttribute('role', 'tabpanel');
      activate(editor.dataset.activeTab || tabs[0].dataset.catalogTab);
      for (const tab of tabs) {
        tab.addEventListener('click', () => activate(tab.dataset.catalogTab));
        tab.addEventListener('keydown', event => {
          const index = tabs.indexOf(tab);
          const next = ({ArrowLeft:(index+tabs.length-1)%tabs.length,
            ArrowRight:(index+1)%tabs.length, Home:0, End:tabs.length-1})[event.key];
          if (next === undefined) return;
          event.preventDefault();
          activate(tabs[next].dataset.catalogTab, true);
        });
      }
      editor.addEventListener('click', event => {
        const link = event.target.closest('.catalog-editor-errors a[href^="#"]');
        if (link && reveal(targetFor(link.hash), true)) event.preventDefault();
      });
      window.addEventListener('hashchange', () => reveal(targetFor(location.hash), true));
      // Links from product details (such as Upload image) must open their tab.
      reveal(targetFor(location.hash), !!location.hash);
    }

    const input = editor.querySelector('input[type=file][name=image]');
    const preview = editor.querySelector('[data-catalog-image-preview]');
    const placeholder = editor.querySelector('[data-catalog-image-placeholder]');
    if (!input || !preview || !placeholder) return;
    const clear = editor.querySelector('input[name=image-clear]');
    const existing = preview.getAttribute('src') || '';
    let temporary;
    function update() {
      if (temporary) URL.revokeObjectURL(temporary);
      temporary = null;
      const file = input.files && input.files[0];
      const source = file ? (temporary = URL.createObjectURL(file)) : (clear?.checked ? '' : existing);
      if (source) preview.src = source;
      else preview.removeAttribute('src');
      preview.hidden = !source;
      placeholder.hidden = !!source;
    }
    input.addEventListener('change', () => { if (clear && input.files.length) clear.checked = false; update(); });
    clear?.addEventListener('change', () => { if (clear.checked) input.value = ''; update(); });
    update();
  }

  function boot() { document.querySelectorAll('[data-catalog-editor]').forEach(initialize); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
