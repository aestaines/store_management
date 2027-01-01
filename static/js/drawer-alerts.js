(() => {
  const panel = document.getElementById('drawerAlerts');
  if (!panel) return;
  let pending = false;
  async function refresh() {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const response = await fetch(panel.dataset.url, {
        headers: {'X-Workspace-Revision': panel.dataset.revision},
        cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15000)
      });
      if (!response.ok) throw new Error();
      const content = await response.text();
      if (!panel.contains(document.activeElement)) panel.innerHTML = content;
    } catch {
      panel.textContent = 'Drawer alerts unavailable. Refresh this page to check your workspace.';
    } finally {
      pending = false;
    }
  }
  document.addEventListener('visibilitychange', refresh);
  window.setInterval(refresh, 30000);
})();
