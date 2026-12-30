(() => {
  const $ = id => document.getElementById(id);
  const menu = JSON.parse($('menu-data').textContent);
  const money = cents => $('shop').dataset.currency + (cents / 100).toFixed(2);
  const cents = price => Math.round(Number(price) * 100);
  const cart = [];
  let dining = '', busy = false, timer;
  $("cartJump").onclick = () => document.querySelector("aside").scrollIntoView();
  function startOver() { if (!busy) location.reload(); }
  function idle() {
    clearTimeout(timer);
    timer = setTimeout(startOver, 180000);
  }
  document.addEventListener('pointerdown', idle);
  document.addEventListener('keydown', idle);
  idle();
  $('next').onclick = startOver;
  $('reset').onclick = startOver;
  function node(parent, tag, text, action) {
    const el = document.createElement(tag);
    el.textContent = text;
    if (action) el.onclick = action;
    parent.append(el);
    return el;
  }
  function draw() {
    $("cartJump").textContent = "Review order · " + cart.reduce((n,l) => n+l.quantity,0);
    $('lines').replaceChildren();
    let total = 0;
    for (const line of cart) {
      const row = node($('lines'), 'article', '');
      node(row, 'strong', line.name);
      node(row, 'p', line.details);
      const controls = node(row, 'footer', '');
      const minus = node(controls, 'button', '−', () => {
        if (!--line.quantity) cart.splice(cart.indexOf(line), 1);
        draw();
      });
      minus.setAttribute('aria-label', 'Remove one ' + line.name);
      node(controls, 'b', line.quantity);
      const plus = node(controls, 'button', '+', () => { line.quantity++; draw(); });
      plus.disabled = line.quantity >= 99;
      plus.setAttribute('aria-label', 'Add one ' + line.name);
      node(controls, 'strong', money(line.price * line.quantity));
      total += line.price * line.quantity;
    }
    $('total').textContent = cart.length ? 'Estimated total  ' + money(total) : 'Tap an item to add it.';
    $('send').disabled = !cart.length || !dining;
    $('error').textContent = cart.length && !dining ? 'Choose dine-in or takeout.' : '';
  }
  for (const button of $('modes').children) button.onclick = () => {
    dining = button.dataset.mode;
    for (const b of $('modes').children) b.setAttribute('aria-pressed', b === button);
    draw();
  };
  function add(item, selection, price, details) {
    const match = cart.find(l => l.variant_id === item.id && JSON.stringify(l.selection) === JSON.stringify(selection));
    if (match && match.quantity < 99) match.quantity++;
    else if (!match && cart.length < 40)
      cart.push({variant_id:item.id, name:item.name, selection, price, details, quantity:1});
    else { $('error').textContent = 'Order limit reached. Please ask the cashier.'; return; }
    draw();
  }
  $('cancel').onclick = () => $('options').close();
  function choose(item) {
    if (!item.groups.length) return add(item, undefined, cents(item.price), '');
    const form = $('choices'), body = form.querySelector('div');
    form.querySelector('h2').textContent = item.name;
    body.replaceChildren();
    item.groups.forEach((group, i) => {
      const field = node(body, 'fieldset', '');
      node(field, 'legend', group.name + (group.mode === 'one' ? ' · Choose one' : ' · Optional'));
      group.choices.forEach((choice, j) => {
        const label = node(field, 'label', '');
        const input = node(label, 'input', '');
        input.type = group.mode === 'one' ? 'radio' : 'checkbox';
        input.required = group.mode === 'one';
        input.name = 'group' + i;
        input.value = j;
        label.append(choice.name + (Number(choice.price) ? ' +' + money(cents(choice.price)) : ''));
      });
    });
    const note = node(body, 'input', '');
    note.placeholder = 'Instructions (optional)';
    note.maxLength = 120;
    form.onsubmit = event => {
      event.preventDefault();
      const data = new FormData(form), details = [];
      let price = cents(item.price);
      const picks = item.groups.map((group, i) => {
        const indexes = data.getAll('group' + i).map(Number);
        for (const j of indexes) {
          price += cents(group.choices[j].price);
          details.push(group.choices[j].name);
        }
        return indexes;
      });
      if (note.value.trim()) details.push(note.value.trim());
      add(item, {revision:item.revision, picks, note:note.value.trim()}, price, details.join(' · '));
      $('options').close();
    };
    $('options').showModal();
  }
  function show(category) {
    $('tiles').replaceChildren();
    for (const b of $('categories').children) b.setAttribute('aria-pressed', b.dataset.category === category);
    for (const item of menu) {
      if (category && item.category !== category) continue;
      const tile = node($('tiles'), 'button', '', () => choose(item));
      if (item.image) {
        const image = node(tile, 'img', '');
        image.alt = '';
        image.loading = 'lazy';
        image.src = item.image;
      } else node(tile, 'span', item.name[0]);
      node(tile, 'strong', item.name);
      node(tile, 'b', money(cents(item.price)));
    }
    if (!menu.length) $('tiles').textContent = 'No featured items yet. Please order at the counter.';
  }
  for (const category of ['', ...new Set(menu.map(item => item.category))])
    node($('categories'), 'button', category || 'All items', () => show(category)).dataset.category = category;
  show('');
  draw();
  $('send').onclick = async () => {
    if (busy || !cart.length || !dining) return;
    busy = true;
    $('shop').inert = true;
    $('send').textContent = 'Sending…';
    try {
      const response = await fetch(location.pathname, {method:'POST',
        headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]').value},
        body:JSON.stringify({key:$('shop').dataset.key, dining,
          items:cart.map(({variant_id, quantity, selection}) => ({variant_id, quantity, selection}))})});
      const result = await response.json();
      if (!response.ok || !result.reference) {
        $('error').textContent = result.error || 'Please ask the cashier for help.';
        return;
      }
      $('reference').textContent = result.reference;
      $('shop').hidden = true;
      document.querySelector('header').hidden = true;
      $('success').hidden = false;
      window.scrollTo(0, 0);
      clearTimeout(timer);
      setTimeout(startOver, 60000);
    } catch {
      $('error').textContent = 'Order not confirmed. Retry or ask the cashier.';
    } finally {
      busy = false;
      $('shop').inert = false;
      $('send').textContent = 'Get order number';
    }
  };
})();
