// Enhance named actions only. Keep navigation, choices, totals and live indicators readable.
(() => {
  const icons = {
    adjust: 'sliders', report: 'triangle-exclamation', revise: 'file-pen', plan: 'clipboard-list',
    renew: 'arrows-rotate', synchronize: 'arrows-rotate', choose: 'folder-open', done: 'check',
    terminate: 'ban', schedule: 'calendar-days', undo: 'rotate-left', withdraw: 'rotate-left',
    add: 'plus', new: 'plus', create: 'circle-plus', edit: 'pen-to-square', update: 'pen-to-square',
    delete: 'trash-can', remove: 'trash-can', deactivate: 'toggle-off', activate: 'toggle-on',
    disable: 'toggle-off', enable: 'toggle-on', suspend: 'pause', resume: 'play', reopen: 'lock-open',
    save: 'floppy-disk', submit: 'paper-plane', send: 'paper-plane', resend: 'repeat', invite: 'user-plus',
    approve: 'circle-check', accept: 'check', apply: 'check', confirm: 'circle-check', reject: 'circle-xmark',
    decline: 'circle-xmark', cancel: 'xmark', close: 'xmark', discard: 'trash-can', revoke: 'ban', void: 'ban',
    search: 'magnifying-glass', find: 'magnifying-glass', filter: 'filter', reset: 'rotate-left',
    clear: 'eraser', refresh: 'rotate', reload: 'rotate', retry: 'rotate-right', back: 'arrow-left',
    view: 'eye', show: 'eye', hide: 'eye-slash', details: 'circle-info', preview: 'eye', review: 'clipboard-check',
    copy: 'copy', duplicate: 'clone', upload: 'upload', import: 'file-import', export: 'file-export',
    download: 'download', print: 'print', reprint: 'print', csv: 'file-csv', excel: 'file-excel', pdf: 'file-pdf',
    archive: 'box-archive', restore: 'rotate-left', manage: 'sliders', settings: 'gear', configure: 'gear',
    assign: 'user-plus', unassign: 'user-minus', change: 'pen', select: 'list-check', verify: 'shield-halved',
    lock: 'lock', unlock: 'lock-open', capture: 'camera', scan: 'barcode', link: 'link', unlink: 'link-slash',
    request: 'hand', receive: 'box-open', dispatch: 'truck', transfer: 'right-left', return: 'reply',
    pay: 'money-bill-wave', record: 'file-pen', collect: 'sack-dollar', refund: 'rotate-left',
    start: 'play', finish: 'flag-checkered', finalize: 'flag-checkered', post: 'file-circle-check',
    issue: 'file-invoice', reconcile: 'scale-balanced', acknowledge: 'check-double', release: 'unlock',
    reply: 'reply', forward: 'share', compose: 'pen', mark: 'envelope-open', attach: 'paperclip',
    expand: 'expand', collapse: 'compress', generate: 'gears', run: 'play',
    populate: 'list-check', load: 'arrows-rotate', continue: 'arrow-right', next: 'arrow-right',
    previous: 'arrow-left', login: 'right-to-bracket', logout: 'right-from-bracket'
  };
  const specific = {
    'cash drawers': 'cash-register', 'cash collections': 'sack-dollar', 'cash deposits': 'building-columns',
    'cash limits': 'sliders', 'outstanding cash': 'wallet', 'shift & drawer history': 'clock-rotate-left',
    'my cash collections': 'sack-dollar', 'my investigations': 'magnifying-glass', 'my access': 'user-shield',
    'invoice series': 'file-invoice', 'draft invoice series': 'file-pen', 'regulatory approvals': 'stamp',
    'reconciliation history': 'clock-rotate-left', 'location history': 'clock-rotate-left', 'live pos': 'cash-register',
    'stock transfers': 'right-left', 'stock overview': 'boxes-stacked', 'supplier products': 'boxes-stacked',
    'balance and payments': 'wallet', 'reorder list': 'list-check', 'outstanding deliveries': 'truck',
    'add low stock': 'triangle-exclamation', 'add out of stock': 'box-open', '+ add item': 'plus',
    'record receipt': 'box-open', 'posted returns': 'reply', 'insert link': 'link', 'go back': 'arrow-left',
    'apply filters': 'filter', 'clear filters': 'rotate-left', 'clear cart': 'trash-can',
    'change password': 'key', 'make primary': 'star', 'save draft': 'file-pen',
    'submit for approval': 'paper-plane', 'confirm rejection': 'circle-xmark',
    'request stock': 'boxes-stacked', 'new order': 'cart-plus', 'record payment': 'money-bill-wave',
    'receive goods': 'box-open', 'view receipt': 'receipt', 'view history': 'clock-rotate-left',
    'add item': 'plus', 'close shift': 'cash-register', 'open pos': 'cash-register',
    'low stock': 'triangle-exclamation', 'out of stock': 'box-open', 'sign out': 'right-from-bracket'
  };
  const selector = 'button.btn,a.btn,summary.btn';
  const labelOf = el => el.textContent.trim().replace(/\s+/g, ' ');
  const tip = document.createElement('div');
  tip.className = 'erp-tip';
  tip.hidden = true;
  tip.setAttribute('aria-hidden', 'true');
  document.body.append(tip);
  let current;
  function hide() {
    tip.hidden = true;
    current = null;
  }
  function show(event) {
    const el = event.target.closest('.erp-disabled,.erp-action,.org-icon');
    if (!el || current === el) return;
    const label = el.getAttribute('aria-label') || labelOf(el) || el.title;
    if (!label) return;
    current = el;
    tip.textContent = label;
    tip.hidden = false;
    const box = el.getBoundingClientRect();
    const x = box.left + (box.width - tip.offsetWidth) / 2;
    tip.style.left = Math.max(4, Math.min(x, innerWidth - tip.offsetWidth - 4)) + 'px';
    const y = box.top - tip.offsetHeight - 7;
    tip.style.top = (y >= 4 ? y : box.bottom + 7) + 'px';
  }
  for (const event of ['pointerover', 'focusin']) document.addEventListener(event, show);
  for (const event of ['pointerout', 'focusout']) document.addEventListener(event, e => {
    if (current?.contains(e.target) && !current.contains(e.relatedTarget)) hide();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
  document.addEventListener('click', hide);
  window.addEventListener('scroll', hide, true);
  window.addEventListener('resize', hide);

  let iconsReady = false;
  function enhance(el) {
    // Only compact row actions. A form submit, toolbar or card must explain itself on touch.
    if (!el.closest('td')) {
      el.classList.remove('erp-action');
      const label = el.dataset.caption || el.getAttribute('aria-label') || el.title;
      if ((el.dataset.caption || !labelOf(el)) && label && el.querySelector(':scope > i') &&
          !el.closest('.pagination, [role="tablist"]') && !el.matches('.dropdown-toggle')) {
        el.dataset.actionLabel = label;
      } else {
        delete el.dataset.actionLabel;
      }
      return;
    }
    delete el.dataset.actionLabel;
    if (!iconsReady) return;
    if (el.closest('dialog,.dropdown-menu,.pagination,[role="tablist"],[data-keep-label]') ||
        el.matches('.dropdown-toggle,.nav-link,[data-bs-toggle="tab"],[aria-pressed]')) return;
    const wrapper = el.parentElement;
    if (wrapper?.classList.contains('erp-disabled') && (!el.disabled || el.hidden)) {
      wrapper.replaceWith(el);
    }
    const label = labelOf(el);
    if (!label || /[₱$#]|\d+[.,]\d+/.test(label) || el.querySelector(':scope > :not(i)')) {
      el.classList.remove('erp-action');
      return;
    }
    const key = label.toLowerCase();
    const verb = key.split(' ')[0];
    const name = Object.hasOwn(specific, key) ? specific[key] : Object.hasOwn(icons, verb) && icons[verb];
    let icon = el.querySelector(':scope > i.fa-solid, :scope > i.fa-regular');
    if (!name && !icon) {
      el.classList.remove('erp-action');
      return;
    }
    if (!icon) {
      icon = document.createElement('i');
      icon.className = 'fa-solid fa-' + name;
      icon.dataset.actionIcon = '';
      el.prepend(icon);
    } else if (icon.hasAttribute('data-action-icon') && name) {
      icon.className = 'fa-solid fa-' + name;
    }
    if (['none', 'normal', '""'].includes(getComputedStyle(icon, '::before').content)) {
      el.classList.remove('erp-action');
      return;
    }
    icon.setAttribute('aria-hidden', 'true');
    el.classList.add('erp-action');
    // Keep original text nodes for accessible names, confirmations and loading-state restoration.
    if (el.disabled && !el.hidden && el.isConnected && !el.closest('.erp-disabled')) {
      const wrapper = document.createElement('span');
      wrapper.className = 'erp-disabled';
      wrapper.tabIndex = 0;
      wrapper.setAttribute('role', 'group');
      wrapper.setAttribute('aria-disabled', 'true');
      wrapper.setAttribute('aria-label', label + ' — ' + (el.title || 'Unavailable'));
      el.before(wrapper);
      wrapper.append(el);
    }
  }
  function scan(root) {
    if (root.matches(selector)) enhance(root);
    root.querySelectorAll(selector).forEach(enhance);
  }
  // Without the webfont, text is a safer fallback than empty buttons.
  document.fonts.load('900 16px "Font Awesome 6 Free"', '\uf304').then(faces => {
    if (!faces.length) return;
    iconsReady = true;
    scan(document.body);
  }).catch(() => {});
  scan(document.body);
  new MutationObserver(changes => {
    for (const change of changes) {
      if (change.type === 'attributes' && !change.target.matches(selector)) continue;
      if (change.target.matches(selector)) {
        if (!change.target.querySelector('i')) change.target.classList.remove('erp-action');
        enhance(change.target);
      }
      for (const node of change.addedNodes) if (node.nodeType === 1) scan(node);
    }
    if (current && !current.isConnected) hide();
  }).observe(document.body, {childList: true, subtree: true, attributeFilter: ['disabled', 'hidden', 'title', 'aria-label']});
})();
