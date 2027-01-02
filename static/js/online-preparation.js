// Refresh only the read-only preparation queue, avoiding interruption of focused controls.
window.setInterval(() => {
  if (!document.hidden && !document.activeElement?.matches('button, input, select, textarea, a, summary') && !document.querySelector('details[open]')) {
    window.location.reload();
  }
}, 30000);
