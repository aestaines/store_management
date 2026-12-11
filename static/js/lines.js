// Product picker (single product) and line editor (many products with quantities/costs).
(function () {
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const debounce = (fn, ms) => { let t; return function () { const a = arguments, c = this; clearTimeout(t); t = setTimeout(() => fn.apply(c, a), ms); }; };

  // ------------------------------------------------------------ single product picker
  document.querySelectorAll('.js-variant-picker').forEach(function (box) {
    const idInput = box.querySelector('.vp-id'), text = box.querySelector('.vp-text'), results = box.querySelector('.vp-results');
    const url = box.dataset.url, unit = box.dataset.unit || 'base';
    async function search(autoPick) {
      const q = text.value.trim();
      results.innerHTML = '';
      if (q.length < 2) return;
      const data = await (await fetch(url + '?q=' + encodeURIComponent(q) + '&unit=' + unit)).json();
      if (autoPick && data.results.length === 1) return pick(data.results[0]);
      data.results.forEach(function (r) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'list-group-item list-group-item-action';
        b.innerHTML = esc(r.name) + ' <small class="text-muted">' + esc(r.sku) + (r.barcode ? ' &middot; ' + esc(r.barcode) : '') + '</small>';
        b.onclick = function () { pick(r); };
        results.appendChild(b);
      });
    }
    function pick(r) { idInput.value = r.id; text.value = r.name + ' (' + r.sku + ')'; results.innerHTML = ''; }
    text.addEventListener('input', function () { idInput.value = ''; debounce(search, 250)(); });
    text.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); search(true); } });
  });

  // ------------------------------------------------------------ line editor
  document.querySelectorAll('.line-editor').forEach(function (root) {
    const url = root.dataset.searchUrl, unitKind = root.dataset.unit || 'base';
    const fields = (root.dataset.fields || '').split(',').filter(Boolean).map(function (s) {
      const p = s.split('|'); return { name: p[0], label: p[1], step: p[2] || 'any', def: p[3] || '' };
    });
    const totalFields = (root.dataset.total || '').split('*').filter(Boolean);
    const search = root.querySelector('.le-search'), results = root.querySelector('.le-results');
    const body = root.querySelector('.le-rows'), head = root.querySelector('.le-head'), foot = root.querySelector('.le-foot');
    head.innerHTML = '<tr><th>Product</th>' + fields.map(f => '<th style="width:170px">' + esc(f.label) + '</th>').join('') +
      (totalFields.length ? '<th class="text-end" style="width:130px">Line total</th>' : '') + '<th style="width:50px"></th></tr>';

    function recalc() {
      let sum = 0;
      body.querySelectorAll('tr').forEach(function (tr) {
        if (!totalFields.length) return;
        let v = 1;
        totalFields.forEach(function (n) { const el = tr.querySelector('[name="' + n + '"]'); v *= parseFloat(el && el.value) || 0; });
        tr.querySelector('.le-total').textContent = v.toFixed(2);
        sum += v;
      });
      if (totalFields.length) foot.innerHTML = '<tr><th colspan="' + (fields.length + 1) + '" class="text-end">Subtotal (before discount and tax)</th><th class="text-end">' + sum.toFixed(2) + '</th><th></th></tr>';
      const empty = root.querySelector('.le-empty');
      if (empty) empty.style.display = body.children.length ? 'none' : '';
    }

    function addRow(item) {
      const existing = body.querySelector('input[name="variant"][value="' + item.id + '"]');
      if (existing) {
        const q = existing.closest('tr').querySelector('[name="quantity"]');
        if (q) { q.value = (parseFloat(q.value) || 0) + 1; recalc(); }
        return;
      }
      const tr = document.createElement('tr');
      let html = '<td><input type="hidden" name="variant" value="' + item.id + '">' + esc(item.name) +
        '<div class="small text-muted">' + esc(item.sku || '') + '</div></td>';
      fields.forEach(function (f) {
        let val = item.values && item.values[f.name] !== undefined ? item.values[f.name] : f.def;
        if (String(val).charAt(0) === '@') val = item[String(val).slice(1)] || '';
        const suffix = f.name === 'quantity' && item.unit ? '<span class="input-group-text">' + esc(item.unit) + '</span>' : '';
        html += '<td><div class="input-group input-group-sm"><input type="number" class="form-control" name="' + f.name +
          '" step="' + f.step + '" min="0" value="' + esc(val) + '" required>' + suffix + '</div></td>';
      });
      if (totalFields.length) html += '<td class="text-end le-total">0.00</td>';
      html += '<td><button type="button" class="btn btn-sm btn-outline-danger" title="Remove"><i class="fa-solid fa-xmark"></i></button></td>';
      tr.innerHTML = html;
      tr.querySelector('button').onclick = function () { tr.remove(); recalc(); };
      tr.querySelectorAll('input[type=number]').forEach(i => i.addEventListener('input', recalc));
      body.appendChild(tr);
      recalc();
    }

    async function find(autoAdd) {
      const q = search.value.trim();
      results.innerHTML = '';
      if (q.length < 2) return;
      const data = await (await fetch(url + '?q=' + encodeURIComponent(q) + '&unit=' + unitKind)).json();
      if (autoAdd && data.results.length === 1) { addRow(data.results[0]); search.value = ''; return; }
      data.results.forEach(function (r) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'list-group-item list-group-item-action';
        b.innerHTML = esc(r.name) + ' <small class="text-muted">' + esc(r.sku) + '</small>';
        b.onclick = function () { addRow(r); results.innerHTML = ''; search.value = ''; search.focus(); };
        results.appendChild(b);
      });
    }
    search.addEventListener('input', debounce(function () { find(false); }, 250));
    search.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); find(true); } });

    const initial = document.getElementById(root.dataset.initial || 'initial-lines');
    if (initial) JSON.parse(initial.textContent).forEach(addRow);
    recalc();
  });
})();
