(() => {
  const $ = id => document.getElementById(id);
  const config = JSON.parse($('recipeData').textContent);
  const rows = $('ingredientRows');
  const catalog = new Map();
  for (const item of config.ingredients) {
    catalog.set(item.label, item);
    $('ingredientOptions').append(new Option(item.label, item.label));
  }
  function update() {
    $('noIngredients').hidden = !!rows.children.length || !!config.rows.length;
    $('clearRecipe').hidden = !!rows.children.length || !config.rows.length;
    $('clearRecipe').querySelector('input').required = !$('clearRecipe').hidden;

    let base = 0;
    for (const row of rows.children) {
      const item = catalog.get(row.querySelector('[list]').value);
      const amount = row.querySelector('[name=amount]');
      const measure = row.querySelector('[name=measure]');
      const option = item?.units?.find(u => u.key === measure.value);
      const value = amount.valueAsNumber / (option?.ratio || 1);
      const hint = row.querySelector('[data-equivalent]');
      const precise = Math.abs(value * 1000 - Math.round(value * 1000)) < 1e-7;
      const error = !item ? '' : !measure.value ? 'Conversion changed. Choose a unit and verify the quantity.'
        : !amount.value ? '' : amount.validity.stepMismatch || amount.validity.rangeUnderflow ?
          (amount.step === '1' ? 'Enter whole units or choose a smaller unit.' : 'Enter at least 0.001 with up to three decimals.')
        : (!precise || value < 0.001 || value > 99999999999.999) ?
          'Use a quantity that converts exactly to stock in steps of 0.001 ' + item.unit + '.' : '';
      amount.setCustomValidity(error);
      hint.textContent = error || (option ? 'Stock deduction · ' + Number(value.toFixed(3)) + ' ' + item.unit :
        item && !item.decimal && !item.units?.length ? 'Whole units only. Add a conversion on the ingredient product to use portions.' : '');
      hint.classList.toggle('text-danger', !!error);
      hint.classList.toggle('text-body-secondary', !error);
      if (!config.canCost) continue;
      const cost = item && !error && value > 0 ? value * Number(item.cost) : 0;
      row.querySelector('[data-price]').textContent = item && !error ? cost.toFixed(4) : '';
      if (row.querySelector('[name=condition]').value === '0') base += cost;
    }
    if (config.canCost) $('baseCost').textContent = rows.children.length ? 'Base cost before options · ' + base.toFixed(2) : '';
  }
  function add(saved) {
    const row = $('ingredientTemplate').content.firstElementChild.cloneNode(true);
    const input = row.querySelector('[list]');
    const amount = row.querySelector('[name=amount]');
    const select = row.querySelector('[name=condition]');
    config.options.forEach(([group, choice], index) => select.add(new Option(group + ' · ' + choice, index + 1)));
    if (saved) {
      input.value = config.ingredients.find(item => item.id === saved.id)?.label || '';
      amount.value = saved.quantity;
      select.value = saved.condition;
    }
    const measure = row.querySelector('[name=measure]');
    function precision() {
      const item = catalog.get(input.value);
      const unit = item?.units?.find(u => u.key === measure.value) || item;
      amount.min = amount.step = unit?.decimal ? '0.001' : '1';
    }
    function selectItem() {
      const item = catalog.get(input.value);
      input.setCustomValidity(item ? '' : 'Select an ingredient from the list.');
      row.querySelector('[name=ingredient]').value = item?.id || '';
      measure.replaceChildren(new Option(item?.unit || 'Base unit', item?.base || ''));
      for (const unit of item?.units || []) measure.add(new Option(unit.label, unit.key));
      precision();
    }
    measure.onchange = () => { precision(); update(); };
    input.oninput = selectItem;
    row.querySelector('button').onclick = () => { row.remove(); update(); };
    rows.append(row);
    selectItem();
    if (saved?.measure) {
      if (saved.measure === 'changed') measure.add(new Option('Review · ' + saved.stock + ' base', ''));
      measure.value = saved.measure === 'changed' ? '' : saved.measure;
      precision();
    }
    if (!saved) { input.focus(); update(); }
  }
  rows.oninput = update;
  $('addIngredient').onclick = () => add();
  config.rows.forEach(add);
  update();
})();
