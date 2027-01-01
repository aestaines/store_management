(() => {
  const $ = id => document.getElementById(id);
  const board = $('kitchen'), display = !!$('pickup');
  const {url, revision} = board.dataset;
  const labels = {all:'All', waiting:'Waiting', preparing:'Preparing', ready:'Ready'};
  const time = value => new Date(value).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
  const esc = text => String(text).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  let filter = 'all', data, loading = false, editing = false, generation = 0;

  function draw() {
    if (!data) return;
    if (display) {
      for (const key of ['pending','ready']) {
        const rows = data.orders.filter(o => (o.status === 'ready') === (key === 'ready'));
        $(key).innerHTML = rows.map(o => '<strong>' + esc(o.number) + '</strong>').join('') || '<span>—</span>';
      }
      return;
    }
    const selected = status => data.orders.filter(o => status === 'all' || o.status === status);
    for (const button of $('filters').children) {
      const status = button.dataset.filter;
      button.textContent = labels[status] + ' · ' + selected(status).length;
      button.setAttribute('aria-pressed', String(filter === status));
    }
    const focus = document.activeElement.id;
    $('tickets').innerHTML = selected(filter).map(order => {
      const ready = order.status === 'ready';
      return `<article class="card ticket ${order.status}" data-id="${order.id}" data-version="${order.version}">
        <header><strong>${esc(order.number)}</strong><span>${labels[order.status]}</span></header>
        <div class="ticket-meta">${order.dining ? esc(order.dining) + " · " : ""}${time(order.created)} · ${order.done} of ${order.lines.length} lines prepared</div>
        ${order.lines.map(line => `<button class="dish" id="dish${line.id}" data-line="${line.id}"
            aria-pressed="${line.prepared}" ${data.prepare ? '' : 'disabled'}>
            <span class="check" aria-hidden="true">${line.prepared ? '✓' : ''}</span>
            <span><b>${esc(line.quantity)} ${esc(line.unit)} · ${esc(line.name)}</b>
            ${line.options ? '<small>' + esc(line.options) + '</small>' : ''}</span>
          </button>`).join('')}
        ${ready && data.claim ? `<button class="release" id="claim${order.id}">Mark claimed</button>` : ''}
      </article>`;
    }).join('') || '<p>No ' + (filter === 'all' ? 'active' : labels[filter].toLowerCase()) + ' orders.</p>';
    if (focus) $(focus)?.focus({preventScroll:true});
  }

  async function refresh() {
    if (loading || editing) return;
    const token = generation;
    loading = true;
    try {
      const query = new URLSearchParams({feed:1, display:display ? 1 : 0, revision});
      const res = await fetch(url + '?' + query, {cache:'no-store', redirect:'error', signal:AbortSignal.timeout(12000)});
      if (!res.ok) throw Error();
      const next = await res.json();
      if (token !== generation) return;
      if (JSON.stringify(next) !== JSON.stringify(data)) {
        data = next;
        draw();
      }
      $('sync').textContent = 'Updated ' + time(Date.now());
    } catch {
      if (token !== generation) return;
      data = null;
      (display ? ['pending','ready'] : ['tickets']).forEach(id => $(id).replaceChildren());
      $('sync').textContent = 'Queue unavailable · Retrying. Check connection or reload to sign in.';
    } finally {
      loading = false;
    }
  }

  if (!display) {
    $('filters').onclick = e => {
      if (!e.target.dataset.filter || editing) return;
      filter = e.target.dataset.filter;
      draw();
    };
    $('tickets').onclick = async e => {
      const button = e.target.closest('button');
      if (!button || editing || !data) return;
      const ticket = button.closest('article');
      const {id, version} = ticket.dataset;
      const line = button.dataset.line;
      editing = true;
      generation++;
      $('notice').textContent = '';
      try {
        if (!line && !await window.aesConfirm({
          title:'Confirm pickup ' + ticket.querySelector('strong').textContent,
          message:'Match the pickup number and hand over the entire order before confirming.',
          label:'Confirm handoff', trigger:button
        })) return;
        const body = new URLSearchParams({revision, version});
        if (line) {
          body.set('line', line);
          body.set('done', button.getAttribute('aria-pressed') === 'true' ? '0' : '1');
        }
        const res = await fetch(url + id + (line ? '/prepare/' : '/claim/'), {
          method:'POST', body, redirect:'error', signal:AbortSignal.timeout(12000),
          headers:{'X-CSRFToken':board.querySelector('[name=csrfmiddlewaretoken]').value}
        });
        const result = await res.json();
        if (!result.ok) $('notice').textContent = result.error || 'Review the order and try again.';
      } catch {
        $('notice').textContent = 'Could not confirm the change. Check the refreshed queue.';
      } finally {
        editing = false;
        if (loading) setTimeout(refresh, 250);
        else refresh();
      }
    };
  }
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
