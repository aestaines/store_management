(() => {
  const panel = document.getElementById('branchActions');
  const bell = document.getElementById('notificationBell');
  const badge = document.getElementById('notificationCount');
  const unread = Number(badge.textContent);
  let busy = false, previous = '';
  const dashboard = document.getElementById('dashboard-actions');
  let showTasks;
  if (dashboard) {
    const list = dashboard.querySelector('[data-list]');
    const status = dashboard.querySelector('[data-status]');
    const search = dashboard.querySelector('input');
    const back = dashboard.querySelector('[data-prev]');
    const next = dashboard.querySelector('[data-next]');
    const reload = dashboard.querySelector('[data-refresh]');
    let rows = [], page = 0;
    const size = 5;
    function draw() {
      const term = search.value.trim().toLocaleLowerCase();
      const matches = rows.filter(el => el.textContent.toLocaleLowerCase().includes(term));
      page = Math.max(0, Math.min(page, Math.ceil(matches.length / size) - 1));
      const first = page * size;
      list.replaceChildren(...matches.slice(first, first + size).map(el => el.cloneNode(true)));
      back.hidden = next.hidden = matches.length <= size;
      back.disabled = page === 0;
      next.disabled = first + size >= matches.length;
      status.textContent = matches.length
        ? (first + 1) + '–' + Math.min(first + size, matches.length) + ' of ' + matches.length + ' links'
        : rows.length ? 'No matching actions.' : 'No pending actions for this branch.';
      status.textContent += ' · Checked ' + checked;
    }
    let checked = '';
    showTasks = data => {
      rows = data ? Array.from(panel.querySelectorAll('a')) : [];
      dashboard.querySelector('[data-total]').textContent = data ? data.count : '';
      search.hidden = rows.length === 0;
      checked = new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
      draw();
      if (!data) status.textContent = 'Actions unavailable. Check your connection or reload the page.';
    };
    search.addEventListener('input', () => { page = 0; draw(); });
    back.addEventListener('click', () => { page--; draw(); });
    next.addEventListener('click', () => { page++; draw(); });
    reload.addEventListener('click', refresh);
  }
  function count(n) {
    badge.hidden = !n;
    badge.textContent = n;
    bell.querySelector('summary').setAttribute('aria-label', 'Notifications · ' + n);
  }
  async function refresh() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const response = await fetch(panel.dataset.url, {cache:'no-store', signal:AbortSignal.timeout(20000)});
      if (!response.ok) throw Error();
      const data = await response.json();
      const signature = JSON.stringify(data);
      if (previous === signature) { showTasks?.(data); return; }
      const heading = document.createElement('strong');
      heading.className = 'd-block px-3 py-2 small text-body-secondary';
      heading.textContent = data.branch + (data.count ? ' · Action required (' + data.count + ')' : ' · No pending actions');
      panel.className = "border-bottom";
      panel.replaceChildren(heading);
      for (const task of data.tasks) {
        const link = document.createElement('a');
        link.className = 'd-flex gap-2 align-items-center justify-content-between border-top p-3 text-body';
        link.href = task.url;
        const label = document.createElement('span');
        label.className = 'badge text-bg-warning';
        label.textContent = task.label || task.count;
        link.append(task.title, label);
        panel.append(link);
      }
      const inbox = document.getElementById('inboxActions');
      if (inbox) inbox.replaceChildren(...Array.from(panel.children, el => el.cloneNode(true)));
      showTasks?.(data);
      previous = signature;
      count(unread + data.count);
    } catch {
      document.getElementById('inboxActions')?.replaceChildren();
      previous = '';
      showTasks?.(null);
      count(unread);
      panel.className = 'p-3 small text-body-secondary';
      panel.textContent = 'Cannot refresh branch actions. Check your connection or reload this page.';
    } finally { busy = false; }
  }
  bell.addEventListener('toggle', () => { if (bell.open) refresh(); });
  document.addEventListener('visibilitychange', refresh);
  setInterval(refresh, 60000);
  refresh();
})();
