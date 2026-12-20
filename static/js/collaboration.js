(() => {
  for (const button of document.querySelectorAll('[data-wrap]')) {
    button.addEventListener('click', () => {
      const editor = document.getElementById('id_body');
      const {selectionStart: start, selectionEnd: end} = editor;
      const selected = editor.value.slice(start, end) || 'text';
      const wrap = button.dataset.wrap;
      editor.setRangeText(wrap + selected + wrap, start, end);
      editor.focus();
      editor.setSelectionRange(start + wrap.length, start + wrap.length + selected.length);
    });
  }
  const search = document.querySelector('#find-people');
  search?.addEventListener('input', () => {
    for (const label of document.querySelectorAll('#people label')) {
      label.classList.toggle('d-none', !label.textContent.toLowerCase().includes(search.value.toLowerCase()));
    }
  });
  search?.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
  const stream = document.querySelector('#chat-stream');
  if (!stream) return;
  const form = document.querySelector('#chat-form');
  const status = document.querySelector('#chat-status');
  const editor = form.elements.body;
  const picker = document.querySelector('#emoji-grid');
  const toggle = form.querySelector('[aria-controls="emoji-grid"]');
  function showEmoji(open) {
    picker.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
  }
  toggle.addEventListener('click', () => showEmoji(picker.hidden));
  picker.addEventListener('click', event => {
    const emoji = event.target.dataset.emoji;
    if (!emoji) return;
    if (editor.value.length - (editor.selectionEnd - editor.selectionStart) + emoji.length <= 4000) {
      editor.setRangeText(emoji, editor.selectionStart, editor.selectionEnd, 'end');
    }
    showEmoji(false);
    editor.focus();
    resize();
  });
  document.addEventListener('click', event => {
    if (!toggle.contains(event.target) && !picker.contains(event.target)) showEmoji(false);
    for (const menu of stream.querySelectorAll('details[open]')) {
      if (!menu.contains(event.target)) menu.open = false;
    }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      showEmoji(false);
      stream.querySelectorAll('details').forEach(menu => { menu.open = false; });
    }
  });
  function resize() {
    editor.style.height = 'auto';
    editor.style.height = editor.scrollHeight + 'px';
  }
  editor.addEventListener('input', resize);
  editor.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(pointer:fine)').matches) {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  const files = form.elements.attachments;
  const previews = document.querySelector('#chat-preview');
  let selected = [], urls = [];
  function updateFiles(next) {
    const transfer = new DataTransfer();
    next.forEach(file => transfer.items.add(file));
    files.files = transfer.files;
    selected = next;
    urls.forEach(url => URL.revokeObjectURL(url));
    urls = [];
    previews.replaceChildren();
    selected.forEach((file, index) => {
      const chip = document.createElement('div');
      if (/^image\/(jpeg|png|gif|webp)$|^video\/(mp4|quicktime)$/.test(file.type)) {
        const media = document.createElement(file.type.startsWith('image/') ? 'img' : 'video');
        media.src = URL.createObjectURL(file);
        media.muted = true;
        urls.push(media.src);
        chip.append(media);
      }
      const label = document.createElement('span');
      label.textContent = file.name;
      label.className = 'small text-truncate';
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn-close flex-shrink-0';
      remove.setAttribute('aria-label', 'Remove ' + file.name);
      remove.onclick = () => updateFiles(selected.filter((_, i) => i !== index));
      chip.append(label, remove);
      previews.append(chip);
    });
  }
  function addFiles(list) {
    const next = selected.concat(Array.from(list));
    const invalid = next.length > 5 || next.reduce((size, f) => size + f.size, 0) > 25 * 1048576 ||
      next.some(f => !f.size || (f.size > 10 * 1048576 && !/\.(mp4|mov)$/i.test(f.name)));
    status.textContent = invalid ? 'Choose up to five nonempty files within the size limits.' : '';
    updateFiles(invalid ? selected : next);
  }
  const photos = document.querySelector('#chat-photos');
  if (typeof DataTransfer === 'function') document.querySelector('#photo-tool').hidden = false;
  photos.addEventListener('change', () => {
    addFiles(photos.files);
    photos.value = '';
  });
  files.addEventListener('change', () => addFiles(files.files));
  editor.addEventListener('paste', e => {
    if (e.clipboardData.files.length) {
      e.preventDefault();
      addFiles(e.clipboardData.files);
    }
  });
  form.addEventListener('dragover', e => e.preventDefault());
  form.addEventListener('drop', e => {
    e.preventDefault();
    addFiles(e.dataTransfer.files);
  });
  form.addEventListener('submit', e => {
    if (!editor.value.trim() && !files.files.length) {
      e.preventDefault();
      e.stopImmediatePropagation();
      status.textContent = 'Write a message or attach a file.';
      editor.focus();
    }
  });
  // Keep existing media elements mounted across polls and reactions.
  let pinned = true, stopped = false, timer, revision = 0;
  const pin = () => { if (pinned) stream.scrollTop = stream.scrollHeight; };
  pin();
  stream.addEventListener('scroll', () => {
    pinned = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 50;
  });
  stream.addEventListener('load', pin, true);
  stream.addEventListener('loadedmetadata', pin, true);
  stream.addEventListener('toggle', e => {
    if (e.target.open) e.target.scrollIntoView({block:'nearest'});
  }, true);

  function reconcile(html) {
    const fragment = document.createElement('template');
    fragment.innerHTML = html;
    const old = new Map([...stream.querySelectorAll('[data-post]')].map(el => [el.dataset.post, el]));
    const posts = fragment.content.querySelectorAll('[data-post]');
    if (posts.length && !old.size) stream.replaceChildren();
    for (const row of posts) {
      const existing = old.get(row.dataset.post);
      if (!existing) stream.append(row);
      else {
        const counts = existing.querySelector('.chat-counts');
        const next = row.querySelector('.chat-counts');
        if (!counts.isEqualNode(next)) counts.replaceWith(next);
        old.delete(row.dataset.post);
      }
    }
    old.forEach(row => row.remove());
    pin();
  }
  function expired(response) {
    if (![401,403,404].includes(response.status) && !response.redirected) return false;
    stopped = true;
    clearTimeout(timer);
    stream.replaceChildren();
    updateFiles([]);
    form.remove();
    status.textContent = 'Conversation unavailable. Check your membership or sign in again.';
    return true;
  }
  async function refresh() {
    clearTimeout(timer);
    const current = ++revision;
    if (stopped) return;
    if (!document.hidden) {
      try {
        const body = new FormData();
        body.set('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
        body.set('action', 'seen');
        const response = await fetch(location.href, {method:'POST', body});
        if (expired(response)) return;
        if (!response.ok) throw new Error();
        const html = await response.text();
        if (current !== revision || stopped) return;
        reconcile(html);
        if (status.dataset.retry) {
          status.textContent = '';
          delete status.dataset.retry;
        }
      } catch {
        status.textContent = 'Connection interrupted. Retrying…';
        status.dataset.retry = 'yes';
      }
    }
    if (!stopped && current === revision) timer = setTimeout(refresh, 5000);
  }
  stream.addEventListener('submit', async event => {
    if (!event.target.matches('.chat-reactions')) return;
    event.preventDefault();
    const body = new FormData(event.target);
    body.set('emoji', event.submitter.value);
    event.target.querySelector('details').open = false;
    try {
      const response = await fetch(location.href, {method:'POST', body, headers:{'X-Chat':'react'}});
      if (expired(response)) return;
      if (!response.ok) throw new Error();
      refresh();
    } catch {
      status.textContent = 'Reaction could not be confirmed. Check the message and try again.';
    }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  refresh();
})();
