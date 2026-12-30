(() => {
  const form = document.getElementById('serving-plan');
  const options = new Map(JSON.parse(document.getElementById('plan-options').textContent)
    .map(item => [item.id, item]));
  const lines = document.getElementById('plan-lines');
  const add = document.getElementById('plan-add');
  const status = document.getElementById('plan-status');
  const result = document.getElementById('plan-result');
  let sequence = 0;

  function update(changed) {
    if (changed && result) result.hidden = true;
    const count = lines.children.length;
    add.disabled = count >= 30;
    form.querySelector('[type=submit]').disabled = !count;
    status.textContent = !count ? 'Choose a menu item and tap + to add it.' :
      count >= 30 ? '30-line limit reached. Calculate to check stock.' :
      changed ? 'Calculate to check the updated plan.' : '';
  }

  function append({id, qty = 1, selection}) {
    const item = options.get(id);
    const row = document.createElement('section');
    row.className = 'border-top py-3';
    row.dataset.item = id;
    row.innerHTML = `
      <div class="d-flex gap-2 flex-wrap align-items-end">
        <strong class="flex-grow-1 text-break"></strong>
        <label>Servings<input class="form-control" style="width:7rem" type="number" min="1" max="9999" step="1" required></label>
        <button class="btn btn-outline-danger" type="button" title="Remove item" aria-label="Remove item"><i class="fa-solid fa-trash"></i></button>
      </div>`;
    row.querySelector('strong').textContent = item.label;
    row.querySelector('input').value = qty;
    row.querySelector('button').onclick = () => {
      row.remove();
      update(true);
    };
    const key = sequence++;
    item.groups.forEach((group, index) => {
      const field = document.createElement('fieldset');
      field.className = 'd-flex flex-wrap gap-3 mt-2';
      const legend = document.createElement('legend');
      legend.className = 'fs-6 mb-1';
      const required = group.mode === 'one';
      legend.textContent = group.name + (required ? ' · choose one' : ' · optional');
      field.append(legend);
      group.choices.forEach((choice, i) => {
        const label = document.createElement('label');
        const input = document.createElement('input');
        input.className = 'form-check-input me-1';
        input.type = required ? 'radio' : 'checkbox';
        input.name = 'pick-' + key + '-' + index;
        input.required = required;
        input.value = i;
        input.checked = selection?.picks[index].includes(i) ?? false;
        label.append(input, choice);
        field.append(label);
      });
      row.append(field);
    });
    lines.append(row);
    return row;
  }

  JSON.parse(document.getElementById('plan-saved').textContent).forEach(append);
  update(false);
  add.onclick = () => {
    const row = append({id: Number(document.getElementById('plan-item').value)});
    update(true);
    row.querySelector('input').select();
  };
  form.addEventListener('input', () => update(true));
  form.elements.warehouse.addEventListener('change', () => update(true));
  form.addEventListener('submit', event => {
    event.preventDefault();
    const query = new URLSearchParams({menu: 1, plan: 1, warehouse: form.elements.warehouse.value});
    for (const row of lines.children) {
      const id = Number(row.dataset.item);
      const qty = row.querySelector('input').valueAsNumber;
      const picks = Array.from(row.querySelectorAll('fieldset'), field =>
        Array.from(field.querySelectorAll(':checked'), input => Number(input.value)));
      const selection = picks.length ? {revision: options.get(id).revision, picks} : null;
      query.append('line', JSON.stringify({id, qty, selection}));
    }
    window.location.search = query.toString();
  });
})();
