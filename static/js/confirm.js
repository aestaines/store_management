(() => {
  const dialog = document.getElementById('confirmModal');
  const ok = document.getElementById('confirmOk');
  let pending = null;

  function finish(accepted) {
    if (!pending) return;
    const {resolve, trigger} = pending;
    pending = null;
    if (dialog.open) dialog.close();
    if (trigger?.isConnected) trigger.focus({preventScroll: true});
    resolve(accepted);
  }

  ok.addEventListener('click', () => finish(true));
  dialog.querySelectorAll('[data-dismiss-confirm]').forEach(button => {
    button.addEventListener('click', () => finish(false));
  });
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    finish(false);
  });
  dialog.addEventListener('close', () => { if (!dialog.open) finish(false); });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const box = dialog.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right ||
        event.clientY < box.top || event.clientY > box.bottom) finish(false);
  });
  window.addEventListener('pagehide', () => finish(false));

  window.aesConfirm = ({title, message, label = 'Continue', danger = false, icon, trigger}) => {
    if (pending || !dialog.showModal) return Promise.resolve(false);
    document.getElementById('confirmModalTitle').textContent = title || 'Confirm action';
    document.getElementById('confirmMessage').textContent = message;
    document.getElementById('confirmIcon').className = 'fa-solid ' +
      (icon || (danger ? 'fa-triangle-exclamation' : 'fa-circle-question'));
    dialog.dataset.danger = String(danger);
    ok.className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
    ok.textContent = label;
    return new Promise(resolve => {
      pending = {resolve, trigger: trigger || document.activeElement};
      dialog.showModal();
    });
  };
})();
