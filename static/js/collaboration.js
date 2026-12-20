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
  stream.scrollTop = stream.scrollHeight;
  let previous;
  async function refresh() {
    if (!document.hidden) {
      try {
        const body = new FormData();
        body.set('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
        body.set('action', 'seen');
        const response = await fetch(location.href, {method:'POST', body});
        if ([401,403,404].includes(response.status) || response.redirected) {
          stream.replaceChildren();
          form.remove();
          status.textContent = 'Conversation unavailable. Check your membership or sign in again.';
          return;
        }
        if (!response.ok) throw new Error();
        const html = await response.text();
        if (html !== previous) {
          const bottom = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 50;
          stream.innerHTML = html;
          previous = html;
          if (bottom) stream.scrollTop = stream.scrollHeight;
        }
        status.textContent = 'Latest 100 messages · Refreshes every five seconds';
      } catch {
        status.textContent = 'Connection interrupted. Retrying…';
      }
    }
    setTimeout(refresh, 5000);
  }
  refresh();
})();
