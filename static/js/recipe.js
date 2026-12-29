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
    if (!config.canCost) return;
    let base = 0;
    for (const row of rows.children) {
      const item = catalog.get(row.querySelector('[list]').value);
      const value = row.querySelector('[name=amount]').valueAsNumber;
      const cost = item && value > 0 ? value * Number(item.cost) : 0;
      row.querySelector('[data-price]').textContent = item ? cost.toFixed(4) : '';
      if (row.querySelector('select').value === '0') base += cost;
    }
    $('baseCost').textContent = rows.children.length ? 'Base cost before options · ' + base.toFixed(2) : '';
  }
  function add(saved) {
    const row = $('ingredientTemplate').content.firstElementChild.cloneNode(true);
    const input = row.querySelector('[list]');
    const amount = row.querySelector('[name=amount]');
    const select = row.querySelector('select');
    config.options.forEach(([group, choice], index) => select.add(new Option(group + ' · ' + choice, index + 1)));
    if (saved) {
      input.value = config.ingredients.find(item => item.id === saved.id)?.label || '';
      amount.value = saved.quantity;
      select.value = saved.condition;
    }
    function selectItem() {
      const item = catalog.get(input.value);
      input.setCustomValidity(item ? '' : 'Select an ingredient from the list.');
      row.querySelector('[name=ingredient]').value = item?.id || '';
      row.querySelector('[data-unit]').textContent = item?.unit || 'base unit';
      amount.min = amount.step = item?.decimal ? '0.001' : '1';
    }
    input.oninput = selectItem;
    row.querySelector('button').onclick = () => { row.remove(); update(); };
    rows.append(row);
    selectItem();
    if (!saved) { input.focus(); update(); }
  }
  rows.oninput = update;
  $('addIngredient').onclick = () => add();
  config.rows.forEach(add);
  update();
})();
