// Quantity inputs deliberately have no name, so native submission cannot send
// thousands of fields, even if filtering or scanner initialization fails.
(() => {
  const form = document.querySelector('form[data-count-entries]');
  if (!form) return;
  const inputs = form.querySelectorAll('input[data-count-key]');
  if (!inputs.length) return;
  const payload = form.querySelector('input[name="entries"]');
  function serialize() {
    const values = {};
    for (const input of inputs) values[input.dataset.countKey] = input.value;
    return JSON.stringify(values);
  }
  form.addEventListener('submit', () => { payload.value = serialize(); });
  form.addEventListener('formdata', event => event.formData.set('entries', serialize()));
})();
