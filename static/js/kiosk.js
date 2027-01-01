(() => {
  const $ = id => document.getElementById(id);
  function orderQr(result, size) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '-4 -4 29 29');
    svg.setAttribute('aria-hidden', 'true');
    svg.style.cssText = 'display:block;margin:0 auto;width:' + size + ';height:' + size;
    const background = document.createElementNS(ns, 'rect');
    for (const [key, value] of Object.entries({x:-4, y:-4, width:29, height:29, fill:'white'})) {
      background.setAttribute(key, value);
    }
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', result.qr);
    path.setAttribute('fill', 'black');
    svg.append(background, path);
    return svg;
  }
  const menu = JSON.parse($('menu-data').textContent);
  const money = cents => $('shop').dataset.currency + (cents / 100).toFixed(2);
  const cents = price => Math.round(Number(price) * 100);
  const cart = [];
  let dining = '', busy = false, timer;
  const csrf = document.querySelector('[name=csrfmiddlewaretoken]').value;
  const defaults = {printing:'display', paper:80, copies:1, layout:'auto', reset:60, modes:'both'};
  let settings = {...defaults, ...JSON.parse($('device-settings').textContent)};
  let completed = null, printing = false, polling = false;
  const portrait = matchMedia('(orientation: portrait)');
  function arrange() {
    const vertical = settings.layout === 'portrait' || (settings.layout === 'auto' && portrait.matches);
    document.body.classList.toggle('portrait', vertical);
    document.body.classList.toggle('landscape', settings.layout === 'landscape');
  }
  portrait.addEventListener('change', arrange);
  function apply(preferences) {
    settings = {...settings, ...preferences};
    $('deviceName').textContent = settings.name ? '· ' + settings.name : '';
    arrange();
    if (settings.modes !== 'both') dining = settings.modes;
    for (const button of $('modes').children) {
      button.hidden = settings.modes !== 'both' && settings.modes !== button.dataset.mode;
      button.setAttribute('aria-pressed', dining === button.dataset.mode);
    }
    draw();
  }
  let countdown, resetTimeout;
  function stopCountdown() {
    clearInterval(countdown);
    clearTimeout(resetTimeout);
  }
  function resetAfter(seconds) {
    stopCountdown();
    const deadline = Date.now() + seconds * 1000;
    function update() {
      const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      $('resetCountdown').textContent = 'Returning to the menu in ' + left + (left === 1 ? ' second.' : ' seconds.');
    }
    update();
    countdown = setInterval(update, 1000);
    resetTimeout = setTimeout(startOver, seconds * 1000);
  }
  function print(result) {
    if (printing) return;
    const paper = $('paper'), status = result ? $('printStatus') : $('testStatus');
    const currency = value => money(cents(value));
    const button = $('printSlip');
    printing = true;
    button.disabled = true;
    status.hidden = false;
    paper.replaceChildren();
    paper.style.width = settings.paper + 'mm';
    paper.style.fontSize = settings.paper === 58 ? '10px' : '12px';
    try {
      for (let copy = 0; copy < settings.copies; copy++) {
        const slip = node(paper, 'section', '');
        node(slip, 'b', $('branch').textContent);
        node(slip, 'span', settings.name || 'Self order');
        if (result) {
          node(slip, 'b', 'ORDER NUMBER');
          node(slip, 'h2', result.reference);
          if (result.qr) slip.append(orderQr(result, '26mm'));
          node(slip, 'b', result.dining === 'here' ? 'DINE-IN' : 'TAKEOUT');
          node(slip, 'span', result.time);
          for (const item of result.slip.lines) {
            const line = node(slip, 'div', item.qty + ' × ' + item.name);
            if (item.details) node(line, 'div', item.details);
            node(line, 'b', currency(item.total));
          }
          node(slip, 'b', 'Estimated total ' + currency(result.slip.total));
          node(slip, 'b', 'PAYMENT PENDING');
          if (result.reserved_until) node(slip, 'span', 'Ingredients held until ' + result.reserved_until);
          node(slip, 'span', 'Show this number to the cashier. Final total at checkout.');
          node(slip, 'b', 'NOT AN OFFICIAL RECEIPT');
        } else {
          node(slip, 'h2', 'TEST ONLY');
          node(slip, 'b', settings.paper + ' mm · ' + currency('123.45'));
          node(slip, 'div', '|----- Check both edges -----|');
          node(slip, 'b', 'NO ORDER CREATED');
        }
        if (settings.copies > 1) node(slip, 'span', 'Copy ' + (copy + 1) + ' of ' + settings.copies);
      }
      if (result) stopCountdown();
      window.print();
      // A browser cannot distinguish cancellation from a successful print.
      if (result) resetAfter(10);
      status.textContent = result ? 'No slip? Show the number above.' : 'Test requested. Check the printer.';
      if (result) {
        button.hidden = !settings.reprint;
        button.textContent = 'Reprint slip';
      }
    } catch {
      status.textContent = result ? 'Printer unavailable. Show your number to the cashier.' : 'Could not open printing.';
      if (result) {
        button.hidden = false;
        button.textContent = 'Retry printing';
        resetAfter(settings.reset);
      }
    } finally {
      button.disabled = false;
      printing = false;
      if (!result) setTimeout(() => { status.hidden = true; }, 6000);
    }
  }
  $('printSlip').onclick = () => { if (completed) print(completed); };
  async function heartbeat() {
    if (polling || busy || completed || printing || document.hidden || $('options').open) return;
    polling = true;
    try {
      const response = await fetch(location.pathname + '?heartbeat=1', {
        method:'POST', headers:{'X-CSRFToken':csrf}
      });
      if (completed) return;
      if (response.status === 403) return location.reload();
      if (!response.ok) return;
      const result = await response.json();
      if (result.preferences?.active === false) return location.reload();
      if (result.preferences && result.preferences.version !== settings.version) apply(result.preferences);
      if (result.test && !busy && !completed) print(null);
    } catch { /* Retry on the next heartbeat. */ }
    finally { polling = false; }
  }
  setInterval(heartbeat, 15000);
  let reviewing = false, menuScroll = 0;
  function page(review) {
    if (busy || (review && !cart.length)) return;
    if (review) menuScroll = window.scrollY;
    reviewing = review;
    $('shop').classList.toggle('reviewing', review);
    $('cartTitle').textContent = review ? 'Review your order' : 'Your order';
    $('edit').hidden = $('send').hidden = !review;
    $('review').hidden = review;
    draw();
    window.scrollTo(0, review ? 0 : menuScroll);
    if (review) $('cartTitle').focus({preventScroll:true});
  }
  $('edit').onclick = () => page(false);
  $('cartJump').onclick = $('review').onclick = () => page(true);
  $('openCategories').onclick = () => {
    $('categoryDialog').append($('picker'));
    $('categoryDialog').showModal();
    $('categorySearch').focus();
  };
  $('closeCategories').onclick = () => $('categoryDialog').close();
  $('categoryDialog').onclose = () => $('rail').append($('picker'));
  function startOver() {
    if (busy) return;
    stopCountdown();
    if (completed) {
      // Clear sensitive content even if the menu reload is slow or offline.
      $('success').hidden = true;
      for (const id of ['reference', 'orderQr', 'paper', 'reservation', 'lines']) $(id).replaceChildren();
      completed = null;
    }
    location.reload();
  }
  function idle() {
    if (completed) return;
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
  const madeToOrder = new Set(menu.filter(item => item.made_to_order).map(item => item.id));
  const orderItems = () => cart.map(({variant_id, quantity, selection}) => ({variant_id, quantity, selection}));
  let refreshTimer, version = 0;
  function watch(parent, control, target, limit = false) {
    const label = node(parent, 'small', 'Checking…');
    label.className = 'availability';
    control.disabled = true;
    return Object.assign(label, {control, target, limit});
  }
  function refresh(background = false) {
    if (completed || busy) return;
    clearTimeout(refreshTimer);
    const current = ++version;
    // Keep all cart rows (maximum 40) and the active choice in the first request.
    const rows = [...$('lines').querySelectorAll('.availability')];
    const labels = [...rows, ...document.querySelectorAll('dialog[open] .availability'),
                    ...(reviewing ? [] : $('tiles').querySelectorAll('.availability'))];
    if (!background) {
      for (const label of labels) label.control.disabled = true;
      $('stockNotice').textContent = '';
      if (rows.length) $('send').disabled = true;
    }
    if (!labels.length) return;
    const items = orderItems();
    refreshTimer = setTimeout(async () => {
      for (let i = 0; i < labels.length; i += 64) {
        const batch = labels.slice(i, i + 64);
        try {
          const response = await fetch(location.pathname + '?availability=1', {
            method:'POST', headers:{'Content-Type':'application/json','X-CSRFToken':csrf},
            body:JSON.stringify({items, targets:batch.map(label => label.target)}),
            signal:AbortSignal.timeout(10000)
          });
          if (!response.ok) throw Error();
          const {counts} = await response.json();
          if (current !== version || completed) return;
          if (counts.length !== batch.length) throw Error();
          batch.forEach((label, index) => {
            const {left, short, choose} = counts[index];
            if (!label.isConnected) return;
            const inCart = label.closest('article');
            label.control.disabled = label.limit || left === 0;
            label.classList.toggle('unavailable', short || (!inCart && left === 0));
            if (inCart) label.textContent = short ? 'Reduce quantity' : '';
            else if (left === null) label.textContent = choose ? 'Choose options' : 'Available';
            else if (!left) label.textContent = label.closest('dialog') ? 'Unavailable · change options' : 'Sold out';
            else label.textContent = (label.configurable ? 'Up to ' : '') + left + ' left';
          });
          if (!i && rows.length) {
            const short = counts.slice(0, rows.length).some(row => row.short);
            $('send').disabled = !dining || short;
            $('stockNotice').textContent = short ? 'Availability changed. Reduce or remove a marked item.' : '';
          }
        } catch {
          if (current !== version || completed) return;
          for (const label of batch) {
            if (!label.isConnected) continue;
            label.control.disabled = true;
            label.classList.add('unavailable');
            label.textContent = 'Availability unknown';
          }
          if (!i && rows.length) {
            $('send').disabled = true;
            $('stockNotice').textContent = 'Checking availability again shortly. Please ask the cashier if this continues.';
          }
        }
      }
    }, 75);
  }
  setInterval(() => { if (!document.hidden) refresh(true); }, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

  function draw() {
    if (!cart.length && reviewing) return page(false);
    const count = cart.reduce((n,l) => n+l.quantity,0);
    $('review').disabled = $('cartJump').disabled = !count;
    const groups = new Map();
    $('lines').replaceChildren();
    let total = 0;
    for (const line of cart) {
      let parent = $('lines');
      if (reviewing) {
        if (!groups.has(line.category)) {
          const group = node(parent, 'section', '');
          node(group, 'h3', line.category);
          groups.set(line.category, {group, subtotal:0});
        }
        const bucket = groups.get(line.category);
        bucket.subtotal += line.price * line.quantity;
        parent = bucket.group;
      }
      const row = node(parent, 'article', '');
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
      if (madeToOrder.has(line.variant_id))
        watch(row, plus, {id:line.variant_id, selection:line.selection}, plus.disabled);
      plus.setAttribute('aria-label', 'Add one ' + line.name);
      node(controls, 'strong', money(line.price * line.quantity));
      total += line.price * line.quantity;
    }
    for (const {group, subtotal} of groups.values()) {
      const sum = node(group, 'div', 'Subtotal');
      sum.className = 'pair subtotal';
      node(sum, 'strong', money(subtotal));
    }
    $('cartJump').textContent = count ? 'Review order (' + count + ') · ' + money(total) : 'Your order is empty';
    $('total').textContent = count ? (reviewing ? 'Grand total' : 'Estimated total') : 'Tap an item to add it.';
    if (count) node($('total'), 'strong', money(total));
    $('paymentNote').textContent = reviewing
      ? 'Get your order number and pay at the counter. The cashier confirms the final price and availability.'
      : 'Final prices and availability are confirmed at the counter.';
    $('send').disabled = !cart.length || !dining;
    refresh();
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
      cart.push({variant_id:item.id, name:item.name, category:item.category, selection, price, details, quantity:1});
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
    const slot = node(body, 'div', '');
    slot.setAttribute('role', 'status');
    const submit = form.querySelector('.primary');
    function checkChoice() {
      slot.replaceChildren();
      submit.disabled = false;
      if (!item.made_to_order) return;
      if (form.querySelector('input:invalid')) {
        submit.disabled = true;
        slot.textContent = 'Choose required options to check availability.';
        return;
      }
      const data = new FormData(form);
      const picks = item.groups.map((_, i) => data.getAll('group' + i).map(Number));
      watch(slot, submit, {id:item.id, selection:{revision:item.revision, picks, note:''}});
      refresh();
    }
    form.onchange = event => { if (event.target !== note) checkChoice(); };
    form.onsubmit = event => {
      event.preventDefault();
      if (submit.disabled) return;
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
    checkChoice();
  }
  let selected = '';
  function show(category) {
    selected = category;
    const search = $('itemSearch').value.trim().toLowerCase();
    $('categoryName').textContent = category || 'All items';
    $('tiles').replaceChildren();
    for (const b of $('categories').children) b.setAttribute('aria-pressed', b.dataset.category === category);
    for (const item of menu) {
      if (category && item.category !== category) continue;
      if (!item.name.toLowerCase().includes(search)) continue;
      const tile = node($('tiles'), 'button', '', () => choose(item));
      if (item.image) {
        const image = node(tile, 'img', '');
        image.alt = '';
        image.loading = 'lazy';
        image.src = item.image;
      } else node(tile, 'span', item.name[0]);
      node(tile, 'strong', item.name);
      node(tile, 'b', money(cents(item.price)));
      if (item.made_to_order) {
        watch(tile, tile, {id:item.id}).configurable = !!item.groups.length;
      }
    }
    refresh();
    const size = $('tiles').childElementCount;
    $('itemCount').textContent = size + (size === 1 ? ' item' : ' items');
    if (!size) $('tiles').textContent = menu.length ? 'No matches. Try another name or category.' :
      'No featured items yet. Please order at the counter.';
  }
  const categories = new Map([['',menu.length]]);
  for (const item of menu) categories.set(item.category, (categories.get(item.category) || 0) + 1);
  for (const category of [...categories.keys()].sort((a,b) => a.localeCompare(b))) {
    const button = node($('categories'), 'button', category || 'All items', () => {
      if ($('categoryDialog').open) $('categoryDialog').close();
      $('itemSearch').value = '';
      show(category);
      window.scrollTo(0, 0);
    });
    button.dataset.category = category;
    node(button, 'span', categories.get(category));
  }
  $('categorySearch').oninput = () => {
    const query = $('categorySearch').value.trim().toLowerCase();
    let matches = 0;
    for (const button of $('categories').children) {
      button.hidden = !!button.dataset.category && !button.dataset.category.toLowerCase().includes(query);
      if (!button.hidden && button.dataset.category) matches++;
    }
    $('noCategories').hidden = !query || matches > 0;
    $('categories').scrollTop = 0;
  };
  $('itemSearch').oninput = () => {
    show(selected);
    if ($('filters').getBoundingClientRect().top <= 0) $('filters').scrollIntoView();
  };
  show('');
  apply(settings);
  $('send').onclick = async () => {
    if (busy || !reviewing || !cart.length || !dining || $('send').disabled) return;
    busy = true;
    $('shop').inert = true;
    $('send').textContent = 'Sending…';
    try {
      const response = await fetch(location.pathname, {method:'POST',
        headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]').value},
        body:JSON.stringify({key:$('shop').dataset.key, dining,
          items:orderItems()})});
      const result = await response.json();
      if (!response.ok || !result.reference) {
        $('error').textContent = result.error || 'Please ask the cashier for help.';
        return;
      }
      $('reference').textContent = result.reference;
      $('orderQr').replaceChildren(...(result.qr ? [orderQr(result, '174px')] : []));
      $('reservation').textContent = result.reserved_until
        ? 'Ingredients held until ' + result.reserved_until + '. After that, availability may change.' : '';
      $('shop').hidden = true;
      document.querySelector('header').hidden = true;
      $('success').hidden = false;
      window.scrollTo(0, 0);
      clearTimeout(timer);
      completed = result;
      settings = {...settings, ...result.preferences};
      $('printSlip').hidden = settings.printing !== 'manual';
      if (['auto','silent'].includes(settings.printing)) print(result);
      else resetAfter(settings.reset);
    } catch {
      $('error').textContent = 'Order not confirmed. Retry or ask the cashier.';
    } finally {
      busy = false;
      $('shop').inert = false;
      $('send').textContent = 'Proceed to payment';
    }
  };
})();
