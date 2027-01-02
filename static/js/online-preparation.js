// Refresh only the read-only preparation queue, avoiding interruption of focused controls.
window.setInterval(() => {
  if (!document.hidden && !document.activeElement?.matches('button, input, select, textarea, a')) {
    window.location.reload();
  }
}, 30000);
