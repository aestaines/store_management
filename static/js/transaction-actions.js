(() => {
  const panel = document.getElementById('branchActions');
  const bell = document.getElementById('notificationBell');
  const badge = document.getElementById('notificationCount');
  const unread = Number(badge.textContent);
  let busy = false, previous = '';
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
      if (previous === signature) return;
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
      previous = signature;
      count(unread + data.count);
    } catch {
      document.getElementById('inboxActions')?.replaceChildren();
      previous = '';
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
