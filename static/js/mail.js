(() => {
  const form = document.getElementById('mail-composer');
  if (!form) return;
  for (const row of form.querySelectorAll('.mail-address')) {
    const input = row.querySelector('input[type=search]');
    const results = row.querySelector('.mail-results');
    let timer, revision = 0;
    const close = () => {
      revision++;
      clearTimeout(timer);
      results.hidden = true;
      results.replaceChildren();
    };
    const selected = id => [...form.querySelectorAll('.mail-chip input')].some(node => node.value === id);
    function add(person) {
      if (selected(person.id)) return;
      const chip = document.createElement('span');
      chip.className = 'mail-chip';
      const value = document.createElement('input');
      value.type = 'hidden';
      value.name = row.dataset.field;
      value.value = person.id;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '×';
      remove.setAttribute('aria-label', 'Remove ' + person.label);
      chip.append(person.label, value, remove);
      input.before(chip);
      input.value = '';
      close();
      input.focus();
    }
    row.addEventListener('click', event => {
      const button = event.target.closest('.mail-chip button');
      if (button) {
        button.closest('.mail-chip').remove();
        close();
        input.focus();
      }
    });
    row.addEventListener('focusout', event => {
      if (!row.contains(event.relatedTarget)) close();
    });
    row.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        close();
        input.focus();
      }
      if (event.target === input && ['Enter', 'ArrowDown'].includes(event.key)) {
        event.preventDefault();
        const first = results.querySelector('button');
        if (event.key === 'Enter') first?.click();
        else first?.focus();
      }
    });
    input.addEventListener('input', () => {
      close();
      const q = input.value.trim();
      if (q.length < 2) return;
      const current = revision;
      timer = setTimeout(async () => {
        try {
          const response = await fetch(form.dataset.people + '?' + new URLSearchParams({q}));
          if (!response.ok) throw Error();
          const data = await response.json();
          if (current !== revision) return;
          for (const person of data.results) {
            if (selected(person.id)) continue;
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = person.label;
            button.onclick = () => add(person);
            results.append(button);
          }
          if (!results.children.length) results.textContent = 'No matching recipients.';
        } catch {
          if (current !== revision) return;
          results.textContent = 'Search unavailable. Please try again.';
        }
        results.hidden = false;
      }, 220);
    });
  }

  const editor = form.querySelector('#mail-editor');
  const toolbar = form.querySelector('.mail-format');
  const dialog = form.querySelector('dialog');
  const address = dialog.querySelector('input');
  const plain = form.elements.body;
  plain.hidden = true;
  editor.hidden = toolbar.hidden = false;
  function sync() {
    plain.value = editor.innerText;
    form.querySelector('#mail-rich').value = editor.innerHTML;
  }
  editor.addEventListener('input', sync);
  form.addEventListener('submit', sync);
  editor.addEventListener('paste', event => {
    event.preventDefault();
    document.execCommand('insertText', false, event.clipboardData.getData('text/plain'));
  });
  editor.addEventListener('drop', event => event.preventDefault());

  let range;
  function restore() {
    editor.focus();
    if (range && editor.contains(range.commonAncestorContainer)) {
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
  }
  document.addEventListener('selectionchange', () => {
    const selection = window.getSelection();
    if (selection.rangeCount && editor.contains(selection.getRangeAt(0).commonAncestorContainer)) {
      range = selection.getRangeAt(0).cloneRange();
    }
  });
  for (const button of toolbar.querySelectorAll('button')) {
    button.setAttribute('aria-label', button.title);
    button.onmousedown = event => event.preventDefault();
    button.onclick = () => {
      restore();
      const command = button.dataset.command;
      if (command === 'createLink') {
        address.value = '';
        address.setCustomValidity('');
        dialog.showModal();
      } else {
        document.execCommand(command);
        sync();
      }
    };
  }
  dialog.querySelector('[data-cancel]').onclick = () => dialog.close();
  address.onkeydown = event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      dialog.querySelector('[data-link]').click();
    }
  };
  dialog.querySelector('[data-link]').onclick = () => {
    let url;
    try { url = new URL(address.value); } catch { url = null; }
    if (!url || !['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
      address.setCustomValidity('Enter an http or https web address without credentials.');
      address.reportValidity();
      return;
    }
    address.setCustomValidity('');
    dialog.close();
    restore();
    if (window.getSelection().isCollapsed) {
      const link = document.createElement('a');
      link.href = url.href;
      link.textContent = url.href;
      document.execCommand('insertHTML', false, link.outerHTML);
    } else {
      document.execCommand('createLink', false, url.href);
    }
    sync();
  };
})();
