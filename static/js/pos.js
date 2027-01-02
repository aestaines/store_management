// POS terminal. Totals shown here are only a preview; the server recalculates everything at checkout.
(function () {
  const cfg = JSON.parse(document.getElementById('pos-config').textContent);
  document.body.classList.add('pos-page');
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const r2 = n => Math.round((n + Number.EPSILON) * 100) / 100;
  const money = n => cfg.currency + r2(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const uuid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID() :
    'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => { const r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3 | 8)).toString(16); });

  const expand = $('posExpand');
  const heading = document.querySelector('.pos-page-heading');
  const desktop = window.matchMedia('(min-width: 900px)');
  function arrangeHeader() {
    const compact = desktop.matches && !$('posWorkspace').classList.contains('d-none');
    if ($('posHeld')) (compact ? $('posSaleTools') : heading).append($('posHeld'));
    heading.classList.toggle('d-none', compact);
  }
  desktop.addEventListener('change', arrangeHeader);
  function setFocusMode(active) {
    document.body.classList.toggle('pos-expanded', active);
    expand.setAttribute('aria-pressed', String(active));
    expand.title = active ? 'Exit full screen' : 'Full screen';
    expand.setAttribute('aria-label', expand.title);
    expand.querySelector('i').className = 'fa-solid ' + (active ? 'fa-compress' : 'fa-expand');
  }
  document.addEventListener('fullscreenchange', () => setFocusMode(!!document.fullscreenElement));
  expand.addEventListener('click', async () => {
    if (document.fullscreenElement) {
      await document.exitFullscreen();
    } else if (document.body.classList.contains('pos-expanded')) {
      setFocusMode(false);
    } else {
      try { await document.documentElement.requestFullscreen(); }
      catch { setFocusMode(true); }
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !document.fullscreenElement && !document.querySelector('dialog[open]')) setFocusMode(false);
  });

  let activeTerminal = null;
  const drawer = $('shiftPanel');
  let shift = null;
  let shiftPending = false;
  let toastTimer;
  $('dismissShiftToast').onclick = () => $('shiftToast').hidden = true;
  function shiftSuccess(message) {
    drawer.close();
    $('shiftToastText').textContent = message;
    $('shiftToast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $('shiftToast').hidden = true, 5500);
    if (!shiftBlocked() && window.matchMedia('(pointer: fine)').matches) $('scan').focus();
  }
  const shiftBlocked = () => cfg.urls.shift && (!shift || (shift.enabled && (!shift.mine || shift.closing || shift.pickup?.paused)));
  const shiftActions = {
    shift_open: 'Open shift', cash_in: 'Cash in', cash_out: 'Cash out',
    cash_refund: 'Cash refunds', shift_read: 'X-reading', shift_close: 'Close shift', enable: 'Enable shifts', disable: 'Disable shifts'
  };
  // Shift summaries contain exact decimal strings, including archived readings.
  const shiftFormat = new Intl.NumberFormat('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  function shiftMoney(value) {
    if (typeof value !== 'number' && !(typeof value === 'string' && /^-?\d+(?:\.\d+)?$/.test(value))) return 'Unavailable';
    return Number.isFinite(Number(value)) ? cfg.currency + shiftFormat.format(value) : 'Unavailable';
  }
  const statement = summary => Object.entries(summary).map(([label, value]) =>
    '<div class="d-flex justify-content-between py-1 border-bottom"><span>' + esc(label) +
    '</span><strong>' + esc(shiftMoney(value)) + '</strong></div>').join('');

  function custodyFields(s, action) {
    const open = action === 'shift_open';
    const transfer = s.handover;
    const known = open && transfer?.balance != null;
    const input = (id, label, required) =>
      '<label class="d-block mb-2">' + label + '<input id="' + id +
      '" type="number" min="0" step="0.01" inputmode="decimal" class="form-control mt-1" ' +
      (required ? 'required' : '') + '></label>';
    let html = '';
    if (open) {
      html += '<p class="mb-2">' + (known ? 'Cash left in drawer · <strong>' + esc(shiftMoney(transfer.balance)) +
        '</strong>' : 'Previous collection unknown. Count the cash already in the drawer.') + '</p>';
      if (transfer?.reference !== 'first') {
        html += input('drawerReceived', known ? 'Count before adding cash (optional)' : 'Cash already in drawer', !known);
      }
      html += input('shiftAmount', 'Additional opening cash (optional)', false);
    } else {
      html += input('shiftAmount', 'Actual cash counted', true) +
        '<label class="d-block mb-2">After closing<select id="drawerMode" class="form-select mt-1">' +
        '<option value="leave">Leave all cash for handover</option>' +
        (s.owner || s.rights.includes('cash_out') ?
          '<option value="retain">Retain a float</option><option value="collect">Collect a specific amount</option><option value="all">Collect everything</option>' : '') +
        '</select></label><div id="drawerPortionWrap" hidden>' + input('drawerPortion', 'Amount', false) +
        '</div><label id="drawerRecipientWrap" class="mb-2 w-100" hidden>Cash recipient' +
        '<select id="drawerRecipient" class="form-select mt-1"><option value="">' +
        (s.recipients?.length ? 'Choose a recipient' : 'No other authorized recipient available') + '</option>' +
        (s.recipients || []).map(user => '<option value="' + esc(user.id) + '">' + esc(user.name) + (user.personal ? ' (myself · owner)' : '') + '</option>').join('') +
        '</select><small>Choosing yourself confirms personal custody at close. Other recipients must confirm receipt separately.</small></label>';
    }
    return html + '<div class="bg-body-tertiary rounded p-3 mb-2 fw-semibold" id="drawerTotals" aria-live="polite"></div>' +
      '<label class="d-flex gap-2 mb-3"><input type="checkbox" id="drawerAck" class="form-check-input flex-shrink-0" required>' +
      (open ? 'I accept responsibility for the confirmed opening cash.' : 'I confirm the count and the cash left for handover.') + '</label>';
  }

  function previewCustody(s, action) {
    const amount = Math.round(Number($('shiftAmount').value) * 100);
    const total = $('drawerTotals');
    const submit = $('shiftForm').querySelector('[type=submit]');
    if (action === 'shift_open') {
      const previous = s.handover?.balance;
      const received = Math.round(Number($('drawerReceived')?.value || previous || 0) * 100);
      const mismatch = previous != null && received !== Math.round(Number(previous) * 100);
      total.textContent = mismatch ? 'Count differs. Enter a reason below for owner review. No shift will open.' :
        'Opening balance · ' + money((amount + received) / 100);
      $('drawerAck').parentElement.hidden = mismatch;
      $('drawerAck').parentElement.classList.toggle('d-flex', !mismatch);
      $('drawerAck').required = !mismatch;
      $('shiftNote').required = mismatch;
      submit.textContent = mismatch ? 'Report discrepancy' : 'Accept & start shift';
    } else {
      const mode = $('drawerMode').value;
      const partial = ['retain','collect'].includes(mode);
      $('drawerPortionWrap').hidden = !partial;
      $('drawerPortion').disabled = !partial;
      $('drawerPortion').required = partial;
      $('drawerPortion').parentElement.firstChild.textContent = mode === 'retain' ? 'Float to leave' : 'Cash to collect';
      const part = Math.round(Number($('drawerPortion').value) * 100);
      const left = {leave: amount, retain: part, collect: amount - part, all: 0}[mode];
      $('drawerRecipientWrap').hidden = left >= amount;
      $('drawerRecipient').required = left < amount;
      total.textContent = left < 0 || left > amount ? 'Check the collection amount.' :
        'Collect ' + money((amount - left) / 100) + ' · Leave ' + money(left / 100);
    }
  }

  const stage = $('shiftStage');
  const shiftBody = $('shiftContent').parentElement;
  let finalRequest = null;

  function openShiftDialog() {
    // Recovery and reconciliation use the same form inline on the stage.
    if (stage.hidden && drawer.contains(shiftBody) && !drawer.open) drawer.showModal();
  }

  function showStage(title, subtitle) {
    $('shiftToast').hidden = true;
    if (drawer.open) drawer.close();
    $('pickupNotice').hidden = true;
    $('stageExit').hidden = !!shift?.pickup?.paused;
    $('shiftError').textContent = '';
    setWorkspaceEnabled(false);
    $('terminalGate').classList.add('d-none');
    $('activeTerminalNav').classList.remove('d-flex');
    $('activeTerminalNav').classList.add('d-none');
    $('stageTitle').textContent = title;
    $('stageSubtitle').textContent = subtitle;
    $('stageSlot').append(shiftBody);
    stage.hidden = false;
    stage.scrollTop = 0;
    $('stageTools').hidden = !activeTerminal;
    $('stageExit').textContent = shift?.closing ? 'Cancel reconciliation' :
      shift?.shift && !shift.mine ? 'Release terminal to cashier' : 'Back to terminals';
  }

  function hideStage() {
    stage.hidden = true;
    drawer.append(shiftBody);
    finalRequest = null;
  }

  function sell() {
    if (shiftBlocked() || !activeTerminal) return;
    hideStage();
    $('activeTerminalNav').classList.remove('d-none');
    $('activeTerminalNav').classList.add('d-flex');
    $('pickupNotice').hidden = !shift?.pickup;
    if (shift?.pickup) $('pickupNotice').textContent = (shift.pickup.waiting ? 'Waiting for ' : 'Review collection · ') + shift.pickup.collector + ' · ' + shiftMoney(shift.pickup.amount);
    $('terminalRelease').hidden = !!shift?.mine;
    $('closeShift').hidden = !(shift?.mine && shift.rights.includes('shift_close'));
    if ($('posWorkspace').classList.contains('d-none')) {
      setWorkspaceEnabled(true);
      render();
      if (window.matchMedia('(pointer: fine)').matches) $('scan').focus();
    }
  }

  function shiftSnapshot() {
    return {shift: shift.shift, version: shift.version};
  }

  function confirmClose() {
    if (busy || shiftPending || !shift?.shift) return;
    if (shift.pending_holds && shift.mine && cfg.canViewHolds && !cart.length && !holdId) {
      return openHolds('Complete or discard all held sales before closing this shift.');
    }
    if (shift.pending_holds && !shift.mine) {
      openShiftDialog();
      $('shiftError').textContent = 'The cashier must clear their held sales before this shift can close.';
      return;
    }
    if (cart.length || holdId) {
      if (!drawer.open) drawShift();
      $('shiftError').textContent = 'Complete or clear this cart, then resolve any held sales before closing.';
      return;
    }
    openShiftDialog();
    $('shiftError').textContent = '';
    $('shiftContent').innerHTML = '<h4>Close shift #' + shift.shift + '?</h4>' +
      '<p>' + esc(activeTerminal.name) + ' · ' + esc(shift.cashier) + '</p>' +
      '<p>Completed sales · ' + esc(shift.sales_count || 0) + '</p>' +
      '<p>Sales and cash movements will pause while you count the drawer. You can cancel before finalizing.</p>' +
      '<div class="erp-actions justify-content-end gap-2"><button class="btn btn-primary" data-op="begin_close"><i class="fa-solid fa-calculator"></i> Proceed to reconciliation</button>' +
      '<button class="btn btn-outline-secondary" data-op="continue">Cancel</button></div>';
  }

  function countTools() {
    if (!$('shiftAmount')) return;
    const denominations = [1000,500,200,100,50,20,10,5,1,0.25,0.10,0.05,0.01];
    const tools = document.createElement('details');
    tools.className = 'mb-3 small';
    tools.innerHTML = '<summary>Count by denomination</summary><div class="row g-2 mt-1">' +
      denominations.map(n => '<label class="col-4">' + esc(money(n)) +
        '<input class="form-control form-control-sm" type="number" min="0" step="1" inputmode="numeric" placeholder="0" data-cents="' +
        Math.round(n * 100) + '"></label>').join('') + '</div>';
    tools.oninput = () => {
      const cents = [...tools.querySelectorAll('input')].reduce((sum, el) => sum + Number(el.value) * Number(el.dataset.cents), 0);
      $('shiftAmount').value = (cents / 100).toFixed(2);
    };
    $('shiftAmount').parentElement.after(tools);
  }

  function reviewClose(report, fields, recipient, personal) {
    finalRequest = fields;
    showStage('Review closing count', 'Step 2 of 2 · Shift #' + shift.shift);
    $('shiftError').textContent = '';
    $('shiftContent').innerHTML = statement(report) +
      (personal ? '<p class="alert alert-info mt-2">By finalizing, I confirm I am taking personal custody of the collected cash.</p>' :
        recipient ? '<p class="mt-2">Assign to ' + esc(recipient) + '</p>' : '') +
      '<p class="small mt-3">Finalizing closes this shift and releases the terminal immediately.</p>' +
      '<div class="erp-actions justify-content-end gap-2"><button class="btn btn-primary" data-op="finalize">Finalize & release terminal</button>' +
      '<button class="btn btn-outline-secondary" data-op="edit_count">Edit count</button></div>';
  }

  function countScreen(previous) {
    showStage('Cash reconciliation', 'Step 1 of 2 · Sales paused');
    drawShift('shift_close');
    countTools();
    if (previous) {
      $('shiftAmount').value = previous.amount;
      $('drawerMode').value = previous.mode;
      $('drawerPortion').value = previous.portion;
      $('drawerRecipient').value = previous.recipient;
      $('shiftNote').value = previous.note;
      previewCustody(shift, 'shift_close');
    }
    $('shiftForm').querySelector('[type=submit]').textContent = 'Review closing count';
  }

  function closedScreen(result) {
    stopTerminalHeartbeat();
    activeTerminal = null;
    shift = null;
    const info = result.closed;
    showStage('Shift closed', 'Terminal released · Shift #' + info.id);
    $('shiftError').textContent = '';
    $('shiftContent').innerHTML = '<div id="closingSummary"><h5>Shift #' + info.id + ' · ' + esc(info.terminal) +
      '</h5><p>' + esc(info.branch) + ' · ' + esc(info.cashier) + ' · ' + esc(info.time) + '</p>' +
      statement(result.report) + (info.personal ? '<p>Personal custody confirmed at close.</p>' : info.recipient ? '<p>Awaiting receipt by ' + esc(info.recipient) + '</p>' : '') +
      '</div><div class="erp-actions justify-content-end gap-2 mt-3"><button class="btn btn-primary" data-op="return">Return to terminal selection</button>' +
      '<button class="btn btn-outline-secondary" data-op="print">Print closing report</button></div>';
    $('shiftContent').querySelector('button').focus();
  }

  $('closeShift').onclick = () => sendShift('status', 'confirm');
  $('stageRefresh').onclick = () => sendShift('status', false);
  $('stageExit').onclick = async () => {
    if (!activeTerminal || shiftPending) return;
    if (shift?.closing) return sendShift('cancel_close', false, shiftSnapshot());
    const terminal = activeTerminal;
    try {
      const r = await post(cfg.urls.terminalRelease, {terminal_id: terminal.id, token: terminal.token});
      if (!r.ok || !r.data.ok) throw Error(r.data.error || 'Refresh terminal status.');
      loseTerminal('');
    } catch (e) { $('shiftError').textContent = e.message; }
  };
  window.addEventListener('pageshow', event => {
    if (event.persisted) window.location.reload();
  });
  function chooseRefund(id) {
    const panel = $('shiftContent');
    $('shiftError').textContent = '';
    const rows = shift.refunds || [];
    const row = rows.find(item => item.id === id);
    const back = '<button class="btn btn-outline-secondary" type="button" data-op="back">Cancel</button>';
    if (!row) {
      panel.innerHTML = '<h5>Approved cash refunds</h5><p class="small">Match the return and receipt numbers before paying.</p>' +
        '<div class="d-grid gap-2 mb-3">' + (rows.map(item =>
          '<button class="btn btn-outline-primary text-start" data-refund="' + item.id + '">' +
          '<strong>' + esc(item.number) + '</strong><span class="float-end">' + esc(shiftMoney(item.amount)) +
          '</span><br><small>Receipt ' + esc(item.sale) + '</small></button>').join('') ||
          '<p>No pending cash refunds at this branch.</p>') + '</div>' + back;
      return;
    }
    panel.innerHTML = '<h5>Confirm cash refund</h5><p>' + esc(row.number) + ' · Receipt ' + esc(row.sale) +
      '</p><div class="rounded bg-body-tertiary p-3 mb-3"><strong class="fs-3">' + esc(shiftMoney(row.amount)) +
      '</strong><br>' + esc(activeTerminal.name) + ' · Shift #' + shift.shift +
      '</div><p>Confirm first. Hand over cash only after the payment is recorded. Do not enter a separate cash out.</p>' +
      '<div class="d-grid gap-2"><button class="btn btn-primary" id="payRefund">Record payout of ' +
      esc(shiftMoney(row.amount)) + '</button>' + back + '</div>';
    const key = uuid();
    $('payRefund').onclick = () => sendShift('cash_refund', true, {
      ...shiftSnapshot(), key, refund: row.id, amount: row.amount, ack: true
    });
  }

  function chooseExpense(id) {
    const panel = $('shiftContent');
    const rows = shift.expenses || [];
    const row = rows.find(item => item.id === id);
    const back = '<button class="btn btn-outline-secondary" type="button" data-op="back">Cancel</button>';
    if (!row) {
      panel.innerHTML = '<h5>Approved drawer expenses</h5><div class="d-grid gap-2 mb-3">' +
        (rows.map(item => '<button class="btn btn-outline-primary text-start" data-expense="' + item.id +
          '"><strong>#' + item.id + ' · ' + esc(item.payee) + '</strong><span class="float-end">' +
          esc(shiftMoney(item.amount)) + '</span><br><small>' + esc(item.description) + '</small></button>').join('') ||
          '<p>No approved drawer expense requests at this branch.</p>') + '</div>' + back;
      return;
    }
    panel.innerHTML = '<h5>Confirm expense payment</h5><p>' + esc(row.payee) + ' · ' + esc(row.description) +
      '</p><div class="rounded bg-body-tertiary p-3 mb-3"><strong class="fs-3">' + esc(shiftMoney(row.amount)) +
      '</strong></div><p>Hand over cash only after the expense and cash out are recorded. Do not enter another cash out.</p>' +
      '<div class="d-grid gap-2"><button class="btn btn-primary" id="payExpense">Record expense payment</button>' + back + '</div>';
    const key = uuid();
    $('payExpense').onclick = () => sendShift('cash_out', true, {
      ...shiftSnapshot(), key, expense_request: row.id, amount: row.amount, ack: true
    });
  }

  function drawShift(action, notice) {
    const panel = $('shiftContent');
    const s = shift;
    const button = (op, style = 'outline-secondary') =>
      '<button type="button" class="btn btn-' + style + '" data-op="' + op + '">' + shiftActions[op] + '</button>';
    let html = '';
    if (s) {
      html += '<div class="rounded bg-body-tertiary p-3 mb-3"><strong>' + esc(activeTerminal.name) +
        '</strong><div class="small text-body-secondary">' + (s.shift ? 'Shift #' + s.shift +
        ' · ' + esc(s.cashier || 'Another cashier') : s.enabled ? 'No open shift' : 'Shift tracking is off') + '</div></div>';
      if (notice) html += '<p class="text-success fw-semibold" role="status">' + esc(notice) + '</p>';
      if (action) {
        const custody = ['shift_open', 'shift_close'].includes(action);
        const policy = ['enable', 'disable'].includes(action);
        const label = action === 'shift_open' ? 'Opening cash' : action === 'shift_close' ? 'Actual cash counted' : 'Amount';
        html += '<form id="shiftForm" data-no-loading><h5>' + shiftActions[action] + '</h5>' +
          (action === 'cash_out' ? '<p class="small text-body-secondary">Use Cash refunds for pending payouts. Do not record them as Cash out.</p>' : '') +
          (policy ? '<p>This changes checkout requirements for every branch of this business. Assign shift permissions before enabling.</p>' :
            (custody ? custodyFields(s, action) : '<label class="form-label" for="shiftAmount">' + label + ' (' + esc(cfg.currency) + ')</label>' +
            '<input class="form-control form-control-lg mb-3" id="shiftAmount" type="number" min="0" step="0.01" required inputmode="decimal">') +
            '<label class="form-label" for="shiftNote">Reason or remarks</label><input class="form-control mb-3" id="shiftNote" maxlength="240" ' +
            (action.startsWith('cash_') || (action === 'shift_close' && !s.mine) ? 'required' : '') + '>') +
          '<div class="d-flex gap-2"><button type="button" class="btn btn-outline-secondary" data-op="back">Back</button>' +
          '<button class="btn btn-primary flex-fill" type="submit">' + shiftActions[action] + '</button></div></form>';
      } else {
        if (s.report) html += '<div class="mb-3"><div id="shiftReading"><h5>Shift X-reading #' + s.shift +
          '</h5><p>' + esc(s.branch || '') + ' · ' + esc(activeTerminal.code) + ' · ' + esc(s.cashier) +
          '<br>' + esc(s.read_at || '') + '</p>' + statement(s.report) +
          '</div><button class="btn btn-outline-primary w-100 mt-2" data-op="print_x">Print X-reading</button></div>';
        if (s.enabled) {
          if (s.handover?.pending) html += '<p class="alert alert-warning">Count sent to the owner. Refresh after review to accept the drawer.</p>';
          else if (s.handover?.balance != null) html += '<p>Ready for handover · <strong>' + esc(shiftMoney(s.handover.balance)) + '</strong></p>';
          if (!s.shift && !s.rights.includes('shift_open')) html += '<p>Ask your administrator for permission to open a shift.</p>';
          if (s.shift && !s.mine) html += '<p>The cashier cannot resume while you hold this terminal. Release it to leave their shift open, or close the shift after counting the drawer.</p>';
          // The selling toolbar is hidden during shift opening and owner recovery.
          if (!s.mine && !s.handover?.pending) {
            const actions = s.shift ? ['shift_read', 'shift_close'] : ['shift_open'];
            const controls = actions.filter(op => s.rights.includes(op)).map(op =>
              button(op, op === 'shift_open' ? 'primary' : op === 'shift_close' ? 'outline-danger' : 'outline-primary'));
            if (controls.length) html += '<div class="d-grid gap-2 mb-3">' + controls.join('') + '</div>';
          }
          if (!s.report && s.mine) html += '<p>Completed sales · ' + esc(s.sales_count || 0) + '</p>';
          if (!s.report && s.history_url) html += '<a class="btn btn-outline-primary w-100 mb-3" target="_blank" rel="noopener" id="fullShiftHistory" href="' +
            esc(s.history_url) + '?terminal=' + encodeURIComponent(activeTerminal.id) + '">View shift &amp; drawer history ↗</a>';
          if (!s.report && s.history.length) html += '<h6>Recent shifts at this terminal</h6>' + s.history.map(row =>
            '<details class="mb-2 small"><summary>#' + row.id + ' · ' + esc(row.cashier) + ' · ' + esc(row.closed) +
            '</summary>' + statement(row.summary) + '</details>').join('');
        }
        if (s.owner && !s.shift) html += '<hr><div class="small mb-2">Business settings · All branches</div>' + button(s.enabled ? 'disable' : 'enable');
      }
    }
    panel.innerHTML = html;
    $('shiftError').textContent = '';
    openShiftDialog();
    if (action === 'shift_close') panel.querySelector('[data-op=back]').remove();
    if ($('shiftForm')) {
      const key = uuid();
      if ($('drawerAck')) {
        $('shiftForm').oninput = () => previewCustody(s, action);
        previewCustody(s, action);
      }
      $('shiftForm').onsubmit = event => {
        event.preventDefault();
        sendShift(action === 'shift_close' ? 'review_close' : action, true, {key, shift: s.shift, version: s.version,
          ack: $('drawerAck')?.checked, received: $('drawerReceived')?.value, reference: s.handover?.reference,
          mode: $('drawerMode')?.value, portion: $('drawerPortion')?.value, recipient: $('drawerRecipient')?.value,
          amount: $('shiftAmount')?.value, note: $('shiftNote')?.value});
      };
      $('shiftAmount')?.focus();
    }
  }

  async function sendShift(action, display, fields = {}) {
    if (!cfg.urls.shift || !activeTerminal || shiftPending || busy) return;
    const terminal = activeTerminal;
    shiftPending = true;
    $('shiftContent').inert = true;
    try {
      const result = await post(cfg.urls.shift, {action, ...fields});
      if (terminal !== activeTerminal) return;
      if (!result.ok) throw Error(result.data.error === 'Unexpected response from the server.' ?
        'This action is unavailable. Check your shift and permissions, then refresh.' :
        result.data.error || 'Check your permissions and refresh the shift.');
      if (action === 'pickup_options') return requestPickup(result.data.collectors);
      if (result.data.preview) return reviewClose(result.data.preview, fields, result.data.recipient, result.data.personal);
      if (result.data.closed) return closedScreen(result.data);
      if (result.data.review) {
        shift.handover.pending = true;
        drawShift();
        return;
      }
      const paid = action === 'cash_refund' && shift.refunds.find(item => item.id === fields.refund);
      const previousPickup = shift?.pickup;
      shift = result.data;
      $('shiftButton').hidden = !shift.owner && !shift.enabled;
      $('shiftButton').textContent = (shift.mine ? 'Shift #' + shift.shift : 'Shift') + ' ▾';
      $('shiftButton').classList.toggle('btn-warning', Boolean(shiftBlocked()));
      if (shift.pickup?.paused) {
        showStage('Collection in progress', activeTerminal.code + ' · Selling paused');
        pickupPanel();
      } else if (shift.closing) {
        countScreen();
      } else if (shiftBlocked()) {
        showStage(shift.shift ? 'Shift recovery' : 'Start your shift', activeTerminal.code + ' · ' + activeTerminal.name);
        const open = !shift.shift && shift.rights.includes('shift_open') && !shift.handover?.pending;
        drawShift(open ? 'shift_open' : null);
      } else {
        sell();
        if (action === 'pickup_request') {
          shiftSuccess(shift.pickup.waiting ? 'Pickup requested · ' + shift.pickup.collector + ' · ' + shiftMoney(shift.pickup.amount) :
            'Collection ready. Review the handover when you finish the current sale.');
        } else if (action === 'pickup_cancel') shiftSuccess('Collection cancelled. Cash remains in the drawer.');
        else if (action === 'pickup_release') shiftSuccess('Cash handover recorded. Selling resumed.');
        else if (action === 'cash_out' && fields.expense_request) shiftSuccess('Expense payment recorded · ' + shiftMoney(fields.amount));
        else if (action === 'cash_in' || action === 'cash_out') shiftSuccess(shiftActions[action] + ' recorded · ' + shiftMoney(fields.amount));
        else if (action === 'shift_open' || action === 'cancel_close') drawer.close();
        else if (action === 'status' && !display && $('pickupReview') && drawer.open) {
          if (shift.pickup) pickupPanel();
          else shiftSuccess('Collection request closed.');
        } else if (action === 'status' && !display && previousPickup?.waiting && !shift.pickup?.waiting && !drawer.open) {
          shiftSuccess(shift.pickup ? shift.pickup.collector + ' is ready to collect.' : 'Collection request closed.');
        } else if (display === 'confirm') {
          shiftPending = false;
          confirmClose();
        } else if (paid) shiftSuccess('Payout recorded for ' + paid.number + '. Give ' + shiftMoney(paid.amount) + ' to the customer.');
        else if (action === 'shift_read') drawShift(null, 'X-reading · Shift remains open');
        else if (display) drawShift();
      }
    } catch (error) {
      if (terminal !== activeTerminal) return;
      if (!shift) showStage('Check shift status', activeTerminal.name);
      if (!drawer.open && stage.hidden) drawShift();
      $('shiftButton').hidden = false;
      $('shiftError').textContent = error.message;
    } finally {
      shiftPending = false;
      $('shiftContent').inert = false;
      update();
    }
  }
  function requestPickup(collectors) {
    $('shiftError').textContent = '';
    const panel = $('shiftContent');
    panel.innerHTML = '<h5>Request collection</h5><p class="small text-body-secondary">Keep selling until the collector arrives. Pause sales only when you are ready to hand over cash.</p>' +
      '<form id="pickupRequest" data-no-loading><label for="pickupRecipient" class="form-label">Collector</label>' +
      '<select id="pickupRecipient" class="form-select mb-3" required></select>' +
      '<label for="pickupAmount" class="form-label">Amount (' + esc(cfg.currency) + ')</label>' +
      '<input id="pickupAmount" type="number" min="0.01" step="0.01" inputmode="decimal" class="form-control form-control-lg mb-3" required>' +
      '<button type="submit" class="btn btn-primary w-100">Send request</button></form>';
    if (!collectors.length) {
      $('pickupRequest').hidden = true;
      $('shiftError').textContent = 'No collector is available. Ask the owner to check branch permissions.';
    }
    for (const person of collectors) {
      $('pickupRecipient').add(new Option(person.name + (person.owner ? ' · Owner' : ''), person.id));
    }
    const key = uuid();
    $('pickupRequest').onsubmit = event => {
      event.preventDefault();
      sendShift('pickup_request', false, {...shiftSnapshot(), key, recipient:$('pickupRecipient').value,
        amount:$('pickupAmount').value});
    };
    openShiftDialog();
    $('pickupAmount').focus();
  }
  function pickupPanel() {
    const job = shift?.pickup;
    if (!job) return;
    $('shiftError').textContent = '';
    const allowed = shift.rights.includes('handover_cash');
    const prompt = job.paused ? (job.personal ? 'Confirm personal custody' : 'Confirm cash handover') : 'Accept and pause sales';
    $('shiftContent').innerHTML = '<h5 id="pickupReview">Collection #' + job.id + '</h5><p>' + esc(job.collector) +
      ' · <strong>' + esc(shiftMoney(job.amount)) + '</strong></p><p>' +
      (job.waiting ? 'Waiting for the collector to confirm. You can keep selling.' : job.paused ? 'Verify the amount before confirming. Cancel only if the cash remains in the drawer.' :
       'Finish the current sale first. Accepting pauses this terminal until you release the cash or cancel.') +
      '</p><div class="d-grid gap-2">' +
      (job.waiting ? '' : allowed ? '<button class="btn btn-primary" data-op="' + (job.paused ? 'pickup_release' : 'pickup_accept') +
        '">' + prompt + '</button>' : '<p>Cash handover permission is required.</p>') +
      '<button class="btn btn-outline-danger" data-op="pickup_cancel">' + (job.paused ? 'Cash still in drawer · Cancel' : 'Cancel request') + '</button></div>';
    if (!job.paused) openShiftDialog();
  }
  $('pickupNotice').onclick = pickupPanel;
  const menu = $('shiftMenu');
  menu.addEventListener('toggle', () => $('shiftButton').setAttribute('aria-expanded', String(menu.matches(':popover-open'))));
  $('shiftButton').onclick = () => {
    if (!shift?.mine) return sendShift('status', true);
    if (menu.matches(':popover-open')) return menu.hidePopover();
    const rect = $('shiftButton').getBoundingClientRect();
    menu.style.top = (rect.bottom + 5) + 'px';
    menu.style.left = Math.max(6, Math.min(rect.left, innerWidth - 244)) + 'px';
    const actions = ['cash_in', 'cash_out', 'cash_refund', 'shift_read'].filter(op => shift.rights.includes(op));
    if (shift.expenses?.length) actions.push("cash_expense");
    const labels = {...shiftActions, cash_expense:"Pay approved expense", history:'Shift details', pickup:'Review collection'};
    if (shift.pickup) actions.unshift('pickup');
    else if (shift.rights.includes('handover_cash')) {
      actions.push('pickup_options');
      labels.pickup_options = 'Request collection';
    }
    actions.push('history');
    const icons = {cash_expense:'file-invoice-dollar', cash_in:'arrow-down', cash_out:'arrow-up', cash_refund:'rotate-left', shift_read:'receipt',
                   history:'clock-rotate-left', pickup:'cash-register', pickup_options:'hand-holding-dollar'};
    menu.innerHTML = actions.map(op => '<button type="button" class="dropdown-item rounded-2 py-2 px-3" data-action="' +
      op + '"><i class="fa-solid fa-' + icons[op] + ' me-2"></i>' + labels[op] + '</button>').join('');
    menu.showPopover();
    menu.querySelector('button')?.focus();
  };
  menu.onclick = async event => {
    const op = event.target.closest('button')?.dataset.action;
    menu.hidePopover();
    if (!op || shiftPending || busy || !shift?.mine) return;
    if (op === 'pickup_options') return sendShift(op, false, shiftSnapshot());
    if (op === 'pickup') return pickupPanel();
    if (op === 'history') return sendShift('status', true);
    if (op === 'shift_read') return sendShift(op, true, shiftSnapshot());
    if (op === 'cash_expense') {
      await sendShift('status', true);
      if (drawer.open && shift?.mine && !$('shiftError').textContent) chooseExpense();
    } else if (op === 'cash_refund') {
      await sendShift('status', true);
      if (drawer.open && shift?.mine && !$('shiftError').textContent) chooseRefund();
    } else drawShift(op);
  };
  $('shiftRefresh').onclick = () => {
    if ($('pickupReview')) return sendShift('status', false);
    if ($('pickupRequest')) return sendShift('pickup_options', false, shiftSnapshot());
    if ($('shiftReading')) return sendShift('shift_read', true, shiftSnapshot());
    return sendShift('status', true);
  };
  $('shiftDismiss').onclick = () => drawer.close();
  $('shiftContent').onclick = event => {
    const op = event.target.dataset.op;
    if (op?.startsWith('pickup_') && shift?.pickup) {
      if (op === 'pickup_accept' && (cart.length || holdId || busy)) {
        $('shiftError').textContent = 'Finish, hold or clear the sale before accepting.';
        return;
      }
      return sendShift(op, false, {...shiftSnapshot(), pickup:shift.pickup.id, ack:true});
    }
    if (op === 'back' && stage.hidden && shift?.mine) return drawer.close();
    if (op === 'cash_refund') return chooseRefund();
    if (event.target.closest('[data-expense]')) return chooseExpense(Number(event.target.closest('[data-expense]').dataset.expense));
    if (event.target.closest('[data-refund]')) return chooseRefund(Number(event.target.closest('[data-refund]').dataset.refund));
    if (op === 'shift_close') return confirmClose();
    if (op === 'continue') return stage.hidden ? drawer.close() : drawShift();
    if (op === 'begin_close') {
      if (busy || cart.length || holdId) return confirmClose();
      return sendShift(op, true, shiftSnapshot());
    }
    if (op === 'edit_count') return countScreen(finalRequest);
    if (op === 'finalize') return sendShift('shift_close', true, finalRequest);
    if (op === 'print_x') {
      const frame = document.createElement('iframe');
      frame.title = 'Shift X-reading';
      frame.style.cssText = 'position:fixed;width:1px;height:1px;left:-10000px;border:0';
      document.body.append(frame);
      const doc = frame.contentDocument;
      const style = doc.createElement('style');
      style.textContent = '@page{margin:4mm}body{font:12px monospace;margin:0}h5{font-size:15px}' +
        '.d-flex{display:flex;justify-content:space-between;border-bottom:1px dashed #aaa;padding:4px 0;gap:6px}';
      doc.head.append(style);
      doc.body.append($('shiftReading').cloneNode(true));
      frame.contentWindow.addEventListener('afterprint', () => frame.remove(), {once:true});
      setTimeout(() => frame.remove(), 120000);
      frame.contentWindow.print();
      return;
    }
    if (op === 'print') return window.print();
    if (op === 'return') {
      $('shiftContent').replaceChildren();
      terminalResumeAttempted = true;
      return loseTerminal('');
    }
    if (op === 'shift_read') sendShift(op, true, {shift: shift.shift, version: shift.version});
    else if (op) drawShift(op === 'back' ? null : op);
  };
  let printer = {};
  let printKey = '';
  $('autoPrint').onclick = () => {
    if (!activeTerminal || busy) return;
    const on = printer.auto_print === false;
    try { sessionStorage.setItem(printKey, on ? 'on' : 'off'); } catch {}
    setPrinter({...printer, auto_print:on});
  };
  function setPrinter(settings) {
    printer = {...(settings || {})};
    try {
      if (printKey && sessionStorage.getItem(printKey) !== null) printer.auto_print = sessionStorage.getItem(printKey) === 'on';
    } catch {}
    const on = printer.auto_print !== false;
    const autoPrintButton = $('autoPrint');
    const autoPrintLabel = 'Auto-print ' + (on ? 'on' : 'off');
    autoPrintButton.title = autoPrintLabel;
    autoPrintButton.setAttribute('aria-label', autoPrintLabel);
    autoPrintButton.setAttribute('aria-pressed', String(on));
    autoPrintButton.classList.remove('btn-outline-secondary', 'btn-warning', 'btn-success');
    autoPrintButton.classList.add(on ? 'btn-success' : 'btn-warning');
    $('chargeBtn').textContent = printer.auto_print === false ? 'Charge' : 'Charge & print receipt';
    window.printAgent?.update(printer);
    $('posPrinterTest').title = 'Test print · ' + (printer.printer_label || 'Browser printer');
  }
  $('posPrinterTest').addEventListener('click', () => {
    if (!activeTerminal || busy) return;
    window.receiptPrinter.test(printer, activeTerminal.name, $('scanMsg'));
  });
  function workspaceHeaders() {
    if (!cfg.workspaceRevision) return {};
    return {
      'X-POS-Workspace': cfg.workspaceRevision,
      ...(shift?.mine ? {'X-POS-Shift': String(shift.shift)} : {}),
      ...(activeTerminal ? {'X-POS-Terminal': String(activeTerminal.id), 'X-POS-Lease': activeTerminal.token} : {})
    };
  }
  let terminalHeartbeat = null;
  let terminalResumeAttempted = false;

  function setWorkspaceEnabled(enabled) {
    const workspace = $('posWorkspace');
    if (!workspace) return;
    workspace.querySelectorAll('input, button, select, textarea').forEach(el => {
      if (el.closest("#touchMenu")) return;
      el.disabled = !enabled;
    });
    workspace.classList.toggle('opacity-50', !enabled);
    workspace.setAttribute('aria-disabled', enabled ? 'false' : 'true');
    if (enabled) queueServings();
    workspace.classList.toggle('d-none', !enabled);
    arrangeHeader();
    if (!enabled) {
      setCheckoutOpen(false);
      if ($('orderOptions').open) $('orderOptions').close();
      if ($('posLineInfo').open) $('posLineInfo').close();
      setFocusMode(false);
      if (document.fullscreenElement === document.documentElement) document.exitFullscreen().catch(() => {});
    }
    $('mobileCartToggle').classList.toggle('d-none', !enabled);
    $('terminalGate').classList.toggle('d-none', enabled);
  }

  function setCheckoutOpen(showCart) {
    const workspace = $('posWorkspace');
    workspace.classList.toggle('mobile-cart-view', showCart);
    $('mobileCartToggle').setAttribute('aria-expanded', showCart ? 'true' : 'false');
    $('mobileCartToggleLabel').textContent = showCart ? 'Back to products' : 'Checkout';
    $('mobileCartToggle').querySelector('i').className = showCart
      ? 'fa-solid fa-arrow-left me-2'
      : 'fa-solid fa-basket-shopping me-2';
    if (showCart) workspace.scrollTop = 0;
    syncSalePanel();
    queueServings();
  }

  $('mobileCartToggle').addEventListener('click', function () {
    if (busy) return;
    setCheckoutOpen(!$('posWorkspace').classList.contains('mobile-cart-view'));
  });

  document.addEventListener('keydown', event => {
    if (busy || event.key !== 'Escape' || event.defaultPrevented || document.querySelector('dialog[open], :popover-open')) return;
    if ($('posWorkspace').classList.contains('mobile-cart-view')) {
      setCheckoutOpen(false);
      $('mobileCartToggle').focus();
    }
  });

  function showTerminalMessage(message, isError) {
    const el = $('terminalMessage');
    el.textContent = message || '';
    el.className = 'small mt-1 ' + (isError ? 'text-danger' : 'text-muted');
  }

  function stopTerminalHeartbeat() {
    if (terminalHeartbeat) window.clearInterval(terminalHeartbeat);
    terminalHeartbeat = null;
  }

  function loseTerminal(message) {
    hideStage();
    shift = null;
    stopTerminalHeartbeat();
    if (drawer.open) drawer.close();
    activeTerminal = null;
    $('pickupNotice').hidden = $('invoiceAlert').hidden = true;
    setWorkspaceEnabled(false);
    $('terminalRelease').classList.add('d-none');
    $('activeTerminalNav').classList.add('d-none');
    $('activeTerminalNav').classList.remove('d-flex');
    $('terminalConnect').classList.remove('d-none');
    $('terminalSelect').disabled = false;
    $('terminalConnect').disabled = false;
    showTerminalMessage(message, true);
    refreshTerminalOptions();
  }

  async function acquireSelectedTerminal() {
    const terminalId = $('terminalSelect').value;
    if (!terminalId) return;
    $('terminalConnect').disabled = true;
    showTerminalMessage('Acquiring terminal...', false);
    const result = await post(cfg.urls.terminalAcquire, { terminal_id: Number(terminalId) });
    if (!result.ok) {
      showTerminalMessage(result.data.error || 'Could not acquire this terminal.', true);
      $('terminalConnect').disabled = false;
      await refreshTerminalOptions(false);
      return;
    }

    printKey = 'pos-auto-print:' + $('autoPrint').dataset.user + ':' + terminalId;
    setPrinter(result.data.printer);
    $('invoiceAlert').hidden = !result.data.invoice;
    $('invoiceAlert').textContent = result.data.invoice || '';
    activeTerminal = {
      id: result.data.terminal.id,
      collectionUrl: result.data.collection_url,
      code: result.data.terminal.code,
      name: result.data.terminal.name,
      token: result.data.token
    };
    $('terminalSelect').disabled = true;
    $('terminalConnect').classList.add('d-none');
    $('terminalRelease').classList.remove('d-none');
    $('activeTerminalLabel').textContent = activeTerminal.code + ' — ' + activeTerminal.name;
    $('activeTerminalNav').classList.remove('d-none');
    $('activeTerminalNav').classList.add('d-flex');
    showTerminalMessage('', false);
    shift = null;
    $('shiftButton').hidden = true;
    if (cfg.urls.shift) {
      showStage('Checking shift', activeTerminal.name);
      $('shiftContent').replaceChildren();
      $('shiftError').textContent = '';
      await sendShift('status', false);
    } else sell();
    if (!activeTerminal) return;
    stopTerminalHeartbeat();
    terminalHeartbeat = window.setInterval(async function () {
      if (!activeTerminal) return;
      try {
        const current = activeTerminal;
        const heartbeat = await post(cfg.urls.terminalHeartbeat, {
          terminal_id: activeTerminal.id,
          token: activeTerminal.token
        });
        if (current !== activeTerminal) return;
        if (heartbeat.ok && !busy && 'invoice' in heartbeat.data &&
            $('invoiceAlert').textContent !== (heartbeat.data.invoice || '')) {
          $('invoiceAlert').textContent = heartbeat.data.invoice || '';
          $('invoiceAlert').hidden = !heartbeat.data.invoice;
          if (!$('posWorkspace').inert) update();
        }
        if (heartbeat.ok && shift && !shiftPending && !busy && 'closing' in heartbeat.data &&
            (heartbeat.data.closing !== shift.closing || heartbeat.data.shift !== shift.shift ||
             (heartbeat.data.pickup || null) !== (shift.pickup?.id || null) ||
             !!heartbeat.data.waiting !== !!shift.pickup?.waiting ||
             !!heartbeat.data.paused !== !!shift.pickup?.paused)) {
          await sendShift('status', false);
        }
        if (!heartbeat.ok) {
          loseTerminal(heartbeat.data.error || 'Terminal ownership could not be renewed. Sales have been paused.');
        }
      } catch (error) {
        loseTerminal('The server could not confirm terminal ownership. Sales have been paused; please reconnect.');
      }
    }, 8000);
  }

  let optionsPending = false;
  let lastOptions = '';
  async function refreshTerminalOptions(background = false) {
    if (activeTerminal || (background && (optionsPending || $('terminalCards').inert))) return;
    optionsPending = true;
    const select = $('terminalSelect');
    const connect = $('terminalConnect');
    try {
      const response = await fetch(cfg.urls.terminals, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load POS terminals.');

      if (activeTerminal || $('terminalCards').inert && background) return;
      const terminals = data.terminals || [];
      $('terminalSync').textContent = 'Auto-refresh · ' + new Date().toLocaleTimeString();
      const signature = JSON.stringify(terminals);
      if (background && signature === lastOptions) return;
      lastOptions = signature;
      const available = terminals.filter(t => !t.in_use);
      select.innerHTML = '';
      $('terminalCards').replaceChildren();
      if (!terminals.length) {
        select.add(new Option('No active terminals configured', ''));
        select.disabled = true;
        connect.disabled = true;
        showTerminalMessage('Ask a manager to add and activate a POS terminal in Store Settings.', true);
        return;
      }

      terminals.forEach(t => {
        let label = t.label;
        if (t.in_use) label += ' — In Use' + (t.occupied_by ? ' (' + t.occupied_by + ')' : '');
        const option = new Option(label, t.id);
        option.disabled = t.in_use;
        option.dataset.default = t.is_default ? '1' : '0';
        select.add(option);
        const card = document.createElement('button');
        card.type = 'button';
        const color = t.invoice ? 'danger' : t.collecting || t.in_use || t.state === 'Owner recovery' ? 'warning' : 'success';
        card.className = 'btn w-100 btn-outline-' + color;
        card.disabled = t.in_use;
        card.innerHTML = '<i class="fa-solid fa-cash-register"></i><strong>' + esc(t.label || t.name) +
          '</strong><span class="small">' + esc(t.state || (t.in_use ? 'In use' : 'Available')) +
          (t.occupied_by ? ' · ' + esc(t.occupied_by) : '') + '</span>' +
          '<span class="d-block small mt-2"><i class="fa-solid fa-' + (t.invoice ? 'triangle-exclamation' : 'circle-check') +
          ' me-1"></i>' + esc(t.invoice || (t.invoice === '' ? 'Invoice ready' : 'Invoice series not required')) + '</span>';
        card.onclick = async () => {
          select.value = String(t.id);
          $('terminalCards').inert = true;
          try { await acquireSelectedTerminal(); }
          catch { showTerminalMessage('Could not connect. Refresh to retry.', true); }
          finally { $('terminalCards').inert = false; }
        };
        const group = document.createElement('div');
        group.append(card);
        if (t.collection_url) {
          const link = document.createElement('a');
          link.className = 'btn btn-sm btn-outline-secondary mt-2 w-100';
          link.href = t.collection_url;
          link.textContent = t.collecting ? 'View collection' : 'Collect cash';
          group.append(link);
        }
        $('terminalCards').append(group);
      });

      const currentTerminal = available.find(t => t.owned_by_me);
      const defaultTerminal = available.find(t => t.is_default);
      if (currentTerminal) select.value = String(currentTerminal.id);
      else if (defaultTerminal) select.value = String(defaultTerminal.id);
      else if (available.length === 1) select.value = String(available[0].id);
      else select.value = '';

      // A live lease owned by this exact browser session means this is a
      // refresh/re-entry, so renew it and restore the POS without another prompt.
      if (currentTerminal && !terminalResumeAttempted) {
        terminalResumeAttempted = true;
        select.disabled = true;
        connect.disabled = true;
        await acquireSelectedTerminal();
        return;
      }

      select.disabled = available.length === 0;
      connect.disabled = available.length === 0 || !select.value;
      const recovery = terminals.find(t => t.owner_recovery);
      if (recovery) {
        showTerminalMessage('Your shift is still open on ' + recovery.code + '. Ask the owner to release the terminal so you can resume. This list updates automatically.', false);
      } else if (!available.length) {
        showTerminalMessage('No terminals available. Check shift and handover status.', true);
      } else {
        showTerminalMessage('Choose an available terminal to continue.', false);
      }
    } catch (error) {
      select.innerHTML = '';
      lastOptions = '';
      $('terminalCards').replaceChildren();
      $('terminalSync').textContent = 'Connection interrupted · Retrying';
      select.add(new Option('Unable to load terminals', ''));
      select.disabled = true;
      connect.disabled = true;
      showTerminalMessage(error.message || 'Could not load POS terminals.', true);
    } finally { optionsPending = false; }
  }
  function pollTerminals() {
    if (!document.hidden && !activeTerminal && !$('terminalGate').classList.contains('d-none')) refreshTerminalOptions(true);
  }
  window.setInterval(pollTerminals, 5000);
  document.addEventListener('visibilitychange', pollTerminals);

  $('terminalSelect').addEventListener('change', function () {
    $('terminalConnect').disabled = !this.value || this.selectedOptions[0].disabled;
  });
  $('terminalConnect').addEventListener('click', acquireSelectedTerminal);
  $('terminalRelease').addEventListener('click', async function () {
    if (!activeTerminal || busy || this.disabled || shift?.mine) return;
    const terminal = activeTerminal;
    if (!await window.aesConfirm({
      title: 'Switch POS terminal?', label: 'Switch terminal', icon: 'fa-desktop',
      message: 'Your cart will stay in this browser. Checkout will pause until you connect another terminal.',
      trigger: this
    }) || activeTerminal !== terminal || busy) return;
    this.disabled = true;
    try {
      const released = await post(cfg.urls.terminalRelease, {
        terminal_id: terminal.id, token: terminal.token
      });
      if (activeTerminal !== terminal) return;
      if (!released.ok || !released.data.ok) {
        showTerminalMessage(released.data.error || 'The terminal could not be released.', true);
        return;
      }
      stopTerminalHeartbeat();
      activeTerminal = null;
      setWorkspaceEnabled(false);
      $('terminalRelease').classList.add('d-none');
      $('activeTerminalNav').classList.add('d-none');
      $('activeTerminalNav').classList.remove('d-flex');
      $('terminalSelect').disabled = false;
      $('terminalConnect').classList.remove('d-none');
      await refreshTerminalOptions(false);
    } catch {
      showTerminalMessage('Check your connection and terminal status before continuing.', true);
    } finally {
      this.disabled = false;
    }
  });

  let key = uuid();                 // one key per sale: sending it twice can never charge twice
  let cart = [];
  let kioskReference = '';
  const kioskDialog = $('kioskDialog');
  let kioskClaim = null;
  let lastInteraction = 0;
  function dropClaim(reference, token) {
    if (token) post(cfg.urls.preview, {kiosk:'release', code:reference, kiosk_claim:token}).catch(() => {});
  }
  if ($('kioskOpen')) {
    const list = $('kioskQueue'), codeInput = $('kioskCode');
    const video = $('kioskVideo'), camera = $('kioskCamera');
    let refreshing = false, renewing = false, cameraRun = 0;
    function stopCamera() {
      cameraRun++;
      video.srcObject?.getTracks().forEach(track => track.stop());
      video.srcObject = null;
      video.hidden = true;
      camera.textContent = 'Scan with camera';
    }
    function loadCode(code) {
      codeInput.value = code;
      $('kioskForm').requestSubmit($('kioskForm').querySelector('[value=load]'));
    }
    if (window.BarcodeDetector && navigator.mediaDevices?.getUserMedia) {
      BarcodeDetector.getSupportedFormats().then(formats => {
        camera.hidden = !formats.includes('qr_code');
      }).catch(() => {});
      camera.onclick = async () => {
        if (!video.hidden) return stopCamera();
        const run = ++cameraRun;
        try {
          const detector = new BarcodeDetector({formats:['qr_code']});
          const stream = await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});
          if (run !== cameraRun) return stream.getTracks().forEach(t => t.stop());
          video.srcObject = stream;
          video.hidden = false;
          camera.textContent = 'Stop camera';
          await video.play();
          while (run === cameraRun) {
            const codes = await detector.detect(video);
            if (run !== cameraRun) return;
            const found = codes.find(c => /^\d{8}$/.test(c.rawValue));
            if (found) {
              stopCamera();
              loadCode(found.rawValue);
              return;
            }
            await new Promise(resolve => setTimeout(resolve, 220));
          }
        } catch {
          if (run !== cameraRun) return;
          stopCamera();
          $('kioskMessage').textContent = 'Camera unavailable. Enter the eight-digit order number.';
        }
      };
    }
    kioskDialog.addEventListener('close', stopCamera);
    function drawQueue(orders) {
      const rows = orders.map(order => {
        const row = document.createElement('div');
        row.className = 'border rounded p-2 d-flex align-items-center flex-wrap gap-2';
        const text = document.createElement('div');
        text.className = 'flex-grow-1';
        const title = document.createElement('strong');
        title.textContent = '#' + order.reference + ' · ' + order.device;
        const details = document.createElement('div');
        details.className = 'small text-body-secondary';
        details.textContent = [order.dining === 'here' ? 'Dine-in' : 'Takeout',
          'Est. ' + money(Number(order.total)), order.minutes + ' min'].join(' · ');
        text.append(title, details);
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.keepLabel = 'true';
        button.disabled = !!order.terminal && order.terminal !== activeTerminal.code;
        button.className = button.disabled ? 'btn btn-outline-secondary' : 'btn btn-primary';
        button.textContent = button.disabled ? 'At POS ' + order.terminal : order.terminal ? 'Resume' : 'Load';
        button.setAttribute('aria-label', button.textContent + ' order ' + order.reference);
        button.onclick = () => loadCode(order.reference);
        row.append(text, button);
        return row;
      });
      list.replaceChildren(...(rows.length ? rows : ['No unpaid kiosk orders.']));
    }
    async function refreshQueue() {
      if (refreshing || document.hidden || !activeTerminal || shiftBlocked()) return;
      const terminal = activeTerminal;
      refreshing = true;
      try {
        const response = await post(cfg.urls.preview, {kiosk:'queue'});
        if (terminal !== activeTerminal) return;
        const orders = response.data.orders;
        if (!response.ok || !Array.isArray(orders)) throw Error();
        $('kioskCount').textContent = orders.length;
        $('kioskCount').hidden = !orders.length;
        if (kioskDialog.open && !list.contains(document.activeElement)) drawQueue(orders);
      } catch {
        $('kioskCount').hidden = true;
        list.textContent = 'Queue unavailable. Retrying…';
      } finally { refreshing = false; }
    }
    setInterval(refreshQueue, 10000);
    for (const event of ['keydown', 'pointerdown']) {
      document.addEventListener(event, () => { lastInteraction = Date.now(); });
    }
    setInterval(async () => {
      if (!kioskClaim || renewing || !activeTerminal || shiftBlocked() || document.hidden ||
          Date.now() - lastInteraction > 90000) return;
      const token = kioskClaim;
      renewing = true;
      try {
        const result = await post(cfg.urls.preview, {kiosk:'renew', code:kioskReference, kiosk_claim:token});
        if (!result.ok && token === kioskClaim) showError(result.data.error || 'Check kiosk order ownership.');
      } catch {
        if (token === kioskClaim) showError('Could not renew kiosk order. Check your connection.');
      } finally { renewing = false; }
    }, 30000);
    $('kioskOpen').onclick = () => {
      $('kioskCode').value = '';
      $('kioskMessage').textContent = '';
      list.textContent = 'Loading orders…';
      kioskDialog.showModal();
      refreshQueue();
      $('kioskCode').focus();
    };
    $('kioskCancel').onclick = () => kioskDialog.close();
    $('kioskForm').onsubmit = async event => {
      event.preventDefault();
      if (busy || !activeTerminal || shiftBlocked()) return;
      const action = event.submitter?.value || 'load';
      const message = $('kioskMessage');
      if (action === 'load' && (cart.length || holdId)) {
        message.textContent = 'Finish or clear this sale before loading a kiosk order.';
        return;
      }
      const code = $('kioskCode').value.trim().toUpperCase();
      busy = true;
      message.textContent = 'Checking…';
      try {
        const result = await post(cfg.urls.preview, {kiosk:action, code});
        if (!result.ok) {
          message.textContent = result.data.error || 'Unable to verify this code.';
          return;
        }
        if (action === 'pair') {
          message.textContent = 'Device paired for 12 hours. The kiosk will refresh automatically.';
          $('kioskCode').value = '';
          return;
        }
        if (cart.length || !activeTerminal || !kioskDialog.open) {
          dropClaim(result.data.reference, result.data.claim);
          return;
        }
        const items = result.data.items.map(item => normalise(item, item.quantity));
        resetCart();
        cart = items;
        kioskReference = result.data.reference;
        kioskClaim = result.data.claim;
        lastInteraction = Date.now();
        $('dining').value = result.data.dining;
        $('priceType').value = 'retail';
        kioskDialog.close();
        setCheckoutOpen(true);
      } catch {
        message.textContent = 'Could not reach the server. Please retry.';
      } finally {
        busy = false;
        render();
      }
    };
  }

  let customer = cfg.initial.customer;
  let holdId = cfg.initial.hold_id;
  let busy = false;
  // Guard both the original submit and the confirmed replay.
  window.addEventListener('submit', event => {
    if (!event.target.matches('[data-branch-switch]')) return;
    if (busy || pays.some(payment => payment.proof_uploading)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      showError('Wait for the current POS operation to finish before switching branches.');
    }
  }, true);
  let pays = [{
    method: 'cash',
    amount: '',
    reference: '',
    payment_key: uuid(),
    proof_file: null,
    proof_uploaded: false,
    proof_uploading: false
  }];
  
  let serverPreview = null;
  let previewTimer = null;
  let previewRequestId = 0;

  const DIGITAL_PAYMENT_METHODS = ['gcash', 'maya', 'bank_transfer'];

  function isDigitalPayment(method) {
    return DIGITAL_PAYMENT_METHODS.includes(method);
  }

  function setPaymentProofStatus(row, state, message) {
    if (!row) return;
    const status = row.querySelector('.pay-proof-status');
    if (!status) return;
    const classes = {
      idle: 'text-muted',
      selected: 'text-muted',
      uploading: 'text-primary',
      uploaded: 'text-success',
      error: 'text-danger'
    };
    status.className = 'small pay-proof-status ' + (classes[state] || 'text-muted');
    status.replaceChildren();
    if (state === 'uploaded') {
      const icon = document.createElement('i');
      icon.className = 'fa-solid fa-circle-check me-1';
      icon.setAttribute('aria-hidden', 'true');
      status.appendChild(icon);
    }
    status.appendChild(document.createTextNode(message));
    status.title = message;
  }

  function resetPaymentProof(payment) {
    clearTimeout(payment.proof_reference_timer);
    payment.proof_upload_version = (payment.proof_upload_version || 0) + 1;
    payment.proof_file = null;
    payment.proof_uploaded = false;
    payment.proof_uploading = false;
    if (payment.proof_preview_url) URL.revokeObjectURL(payment.proof_preview_url);
    payment.proof_preview_url = null;
    if (payment.proof_row) {
      const preview = payment.proof_row.querySelector('.pay-proof-thumb');
      const fileInput = payment.proof_row.querySelector('.pay-proof');
      if (preview) {
        preview.removeAttribute('src');
        preview.hidden = true;
        preview.classList.add('d-none');
      }
      if (fileInput) fileInput.value = '';
      setPaymentProofStatus(payment.proof_row, 'idle', 'No proof uploaded');
    }
  }

  cfg.initial.items.forEach(i => cart.push(normalise(i, parseFloat(i.quantity))));
  $('priceType').value = cfg.initial.price_type || 'retail';
  $('discType').value = cfg.initial.discount_type || 'percent';
  $('discValue').value = cfg.initial.discount_value || '';
  $('holdLabel').value = cfg.initial.hold_label || '';
  $('discType').disabled = $('discValue').disabled = !cfg.canDiscount;
  $('taxLabel').textContent = cfg.includeTax ? 'VAT included in prices' : 'VAT ' + cfg.vatRate + '%';

  function describeOrder(item) {
    const selection = item.selection;
    if (!selection) return {description:'', extra:0};
    if (selection.revision !== item.menu_revision) return {description:'Options changed. Remove and re-add.', extra:0};
    let extra = 0;
    const labels = [];
    selection.picks.forEach((indexes, g) => {
      if (!indexes.length) return;
      const group = item.menu_groups[g];
      const choices = indexes.map(index => group.choices[index]);
      for (const choice of choices) extra += Number(choice.price);
      labels.push(group.name + ': ' + choices.map(c => c.name).join(', '));
    });
    if (selection.note) labels.push('Note: ' + selection.note);
    return {description:labels.join(' · '), extra:r2(extra)};
  }

  // Only request counts for recipes in view. The server keeps the recipe and costs private.
  let servingTimer, servingVersion = 0;
  function watchServings(container, item, control, context, selection) {
    const label = document.createElement('span');
    label.className = 'serving-count';
    label.textContent = 'Checking stock…';
    label.query = {id:item.id, selection};
    label.context = context;
    label.control = control;
    container.append(label);
    if (control) control.disabled = true;
    queueServings();
  }

  function queueServings() {
    const version = ++servingVersion;
    clearTimeout(servingTimer);
    servingTimer = setTimeout(() => refreshServings(version), 100);
  }

  function paintServing(label, info) {
    const {context, control} = label;
    const dialog = context === 'dialog';
    const cartRow = context === 'cart';
    const count = info?.left;
    const limit = info?.limited_by ? 'Limited by ' + info.limited_by : '';
    const varying = context === 'options';
    let text = 'Stock check failed';
    if (info) {
      if (info.short) text = 'Insufficient stock';
      else if (count === null) text = info.choose ? 'Select options' : 'No stock limit';
      else if (cartRow) text = count + ' more available';
      else if (!count) text = 'Sold out';
      else text = (varying ? 'Up to ' : '') + count + (count === 1 ? ' serving left' : ' servings left');
    }
    label.textContent = text + (dialog && limit ? ' · ' + limit : '');
    label.title = limit;
    label.dataset.level = !info || count === 0 ? 'empty' : count === null ? 'neutral' : count <= 3 ? 'low' : 'ok';
    if (control) control.disabled = !info || count === 0 || (cartRow && !!kioskReference);
  }

  async function refreshServings(version) {
    if (!$('posWorkspace') || !activeTerminal || document.hidden || $('posWorkspace').classList.contains('d-none')) return;
    const bounds = $('menuTiles').getBoundingClientRect();
    const labels = [...document.querySelectorAll('.serving-count')].filter(label => {
      const box = label.getBoundingClientRect();
      return box.width && (!label.closest('#menuTiles') ||
        (box.bottom >= bounds.top - 160 && box.top <= bounds.bottom + 160));
    });
    while (labels.length && version === servingVersion) {
      const group = labels.splice(0, 64);
      let counts;
      try {
        const result = await post(cfg.urls.preview, {
          servings:group.map(label => label.query), items:cart.map(cartLine), hold_id:holdId || null,
          kiosk_reference:kioskReference, dining:$('dining').value
        });
        if (result.ok) counts = result.data.servings;
      } catch { /* Keep the cart editable and retry automatically. */ }
      if (version !== servingVersion) return;
      group.forEach((label, index) => paintServing(label, counts?.[index]));
    }
  }

  $('menuTiles').addEventListener('scroll', queueServings, {passive:true});
  document.addEventListener('visibilitychange', queueServings);
  window.addEventListener('resize', queueServings);
  setInterval(() => {
    if (document.querySelector('.serving-count')) queueServings();
  }, 15000);

  function configureOrder(item) {
    const dialog = $('orderOptions');
    if (dialog.open) return;
    const form = $('orderForm');
    $('orderNote').value = '';
    $('orderTitle').textContent = item.name;
    $('orderGroups').innerHTML = item.menu_groups.map((group, g) => {
      const single = group.mode === 'one';
      return '<fieldset class="mb-3"><legend class="fs-6 fw-semibold">' + esc(group.name) +
        '<small class="ms-2 text-body-secondary">' + (single ? 'Pick one' : 'Optional') + '</small></legend>' +
        group.choices.map((choice, index) =>
          '<label class="d-flex align-items-center gap-2 border rounded p-2 mb-1">' +
          '<input class="form-check-input mt-0" name="group' + g + '" value="' + index +
          '" type="' + (single ? 'radio" required' : 'checkbox"') + '>' +
          esc(choice.name) + '<span class="ms-auto text-nowrap">' +
          (Number(choice.price) ? '+' + esc(money(Number(choice.price))) : 'Included') +
          '</span></label>').join('') + '</fieldset>';
    }).join('');
    function selected() {
      const data = new FormData(form);
      return {revision:item.menu_revision, note:$('orderNote').value.trim(),
        picks:item.menu_groups.map((_, g) => data.getAll('group' + g).map(Number))};
    }
    const submit = form.querySelector('[type=submit]');
    const availability = $('orderAvailability');
    form.onchange = event => {
      if (event?.target === $('orderNote')) return;
      submit.disabled = false;
      availability.replaceChildren();
      if (item.has_recipe) {
        if (form.querySelector('input[type=radio]:invalid')) {
          availability.textContent = 'Select required options to check servings.';
        } else {
          watchServings(availability, item, submit, 'dialog', selected());
        }
      }
      $('orderPrice').textContent = money(unitPrice(normalise({...item, selection:selected()}, 1)));
    };
    form.onchange();
    form.onsubmit = event => {
      event.preventDefault();
      if (submit.disabled || busy || !activeTerminal || shiftBlocked()) return;
      const selection = selected();
      dialog.close();
      addItem({...item, selection});
    };
    $('orderCancel').onclick = () => dialog.close();
    dialog.showModal();
  }

  function cartLine(line) {
    return {variant_id:line.id, quantity:line.quantity, selection:line.selection, package:line.package || undefined};
  }

  function normalise(i, qty) {
    return {
        id: i.id,
        selection:i.selection || undefined,
        ...describeOrder(i),
        name: i.name,
        sku: i.sku,
        price: parseFloat(i.price),
        wholesale: parseFloat(i.wholesale) || 0,
        unit: i.unit,
        allow_decimal: i.allow_decimal,
        package: i.package,
        measure_mode: i.measure_mode,
        tax: i.tax,
        madeToOrder: !!i.made_to_order,
        recipe: !!i.has_recipe,
        featured: !!i.featured,
        available: parseFloat(i.available) || 0,

        // Promotion information from the backend.
        promotion: i.promotion || null,

        quantity: qty
    };
  }

  function flash(text, ok) {
    const el = $('scanMsg'); el.className = 'small mt-1 ' + (ok ? 'text-success' : 'text-danger'); el.textContent = text;
    clearTimeout(flash.t); flash.t = setTimeout(() => { el.textContent = ''; }, 3500);
  }
  function orderKey(selection) {
    return selection ? JSON.stringify([selection.revision, selection.picks, selection.note || ""]) : "";
  }

  const measureDialog = $('measureDialog');
  const amount = $('measureAmount'), measureUnit = $('measureUnit');
  let measurement;
  function openMeasure(item, editing = false) {
    if (busy || kioskReference || measureDialog.open) return;
    const weight = item.measure_mode === 'weight';
    measurement = {item, editing, price: unitPrice(editing ? item : normalise(item, 1))};
    $('measureTitle').textContent = item.name;
    $('measureLabel').textContent = weight ? 'Net weight' : 'Quantity';
    $('measureSave').textContent = editing ? 'Update quantity' : 'Add to sale';
    measureUnit.replaceChildren(new Option(item.unit, '1'));
    if (weight) measureUnit.add(new Option('g', '1000'));
    measureUnit.disabled = !weight;
    amount.value = editing ? String(item.quantity) : '';
    $('measureQuick').replaceChildren();
    for (const q of [0.25, 0.5, 1, 1.5]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-sm btn-outline-primary flex-fill';
      button.textContent = q + ' ' + item.unit;
      button.onclick = () => {
        measureUnit.value = '1';
        amount.value = String(q);
        previewMeasure();
      };
      $('measureQuick').append(button);
    }
    previewMeasure();
    measureDialog.showModal();
    amount.focus();
    amount.select();
  }
  function previewMeasure() {
    const {item, price} = measurement;
    const grams = measureUnit.value === '1000';
    const valid = grams ? /^\d+$/.test(amount.value) : /^\d*\.?\d{1,3}$/.test(amount.value);
    const q = valid ? Number(amount.value) / Number(measureUnit.value) : 0;
    $('measureSave').disabled = !q;
    $('measurePreview').textContent = q ? q.toFixed(3) + ' ' + item.unit + ' × ' + money(price) +
      ' ≈ ' + money(q * price) : grams ? 'Enter whole grams above zero.' : 'Enter a positive quantity, up to 3 decimal places.';
    return q;
  }
  amount.oninput = previewMeasure;
  measureUnit.onchange = () => { amount.value = ''; previewMeasure(); amount.focus(); };
  measureDialog.querySelectorAll('[data-key]').forEach(button => {
    button.onmousedown = event => event.preventDefault();
    button.onclick = () => {
      const back = button.dataset.key === '⌫';
      const start = amount.selectionStart, end = amount.selectionEnd;
      if (!back && amount.value.length >= amount.maxLength && start === end) return;
      amount.setRangeText(back ? '' : button.dataset.key, back && start === end ? Math.max(0,start-1) : start, end, 'end');
      previewMeasure();
    };
  });
  $('measureCancel').onclick = () => measureDialog.close();
  measureDialog.onclose = () => $('scan').focus();
  $('measureForm').onsubmit = event => {
    event.preventDefault();
    const qty = previewMeasure();
    if (!qty || busy || kioskReference) return;
    const {item, editing} = measurement;
    measureDialog.close();
    if (editing) { item.quantity = qty; render(); }
    else addItem(item, qty);
  };

  function addItem(item, measured) {
    if (kioskReference) return flash('Park this kiosk order before adding other products.', false);
    if (item.menu_groups?.length && !item.selection) return configureOrder(item);
    if (item.shelf_only && !item.package) return flash('Scan the shelf package barcode.', false);
    if (item.scale_value === 'price' && $('priceType').value !== 'retail')
      return flash('Use retail pricing or enter the actual weight manually.', false);
    if (item.measure_mode && measured == null && item.scale_quantity == null) return openMeasure(item);
    const qty = Number(measured ?? item.scale_quantity ?? 1);
    if (item.package && cart.some(l => l.package === item.package))
      return flash('Package already scanned.', false);
    const found = cart.find(l => !item.package && !l.package && l.id === item.id && orderKey(l.selection) === orderKey(item.selection));
    if (found) found.quantity = Math.round((found.quantity + qty) * 1000) / 1000; else cart.push(normalise(item, qty));
    flash('Added: ' + item.name, true);
    render();
  }
  const unitPrice = l => r2((($('priceType').value === 'wholesale' && l.wholesale > 0) ? l.wholesale : l.price) + l.extra);

  
  function compute() {
    // Prefer the backend-calculated preview when available.
    if (serverPreview && serverPreview.ok) {
      const rows = cart.map((l, index) => {
        const p = serverPreview.items[index];

        if (!p) return null;

        return {
          l: l,
          gross: parseFloat(p.gross),
          line: parseFloat(p.line_total),
          unitPrice: parseFloat(p.unit_price),
          discount: parseFloat(p.discount),
          discountType: p.discount_type,
          promotionName: p.promotion_name,
          promotionDiscount: parseFloat(p.promotion_discount),
          manualDiscount: parseFloat(p.manual_discount),
          bnpcDiscount: parseFloat(p.bnpc_discount),
          tax: parseFloat(p.tax)
        };
      });

      // If the server response doesn't match the current cart,
      // use the local fallback instead.
      if (rows.every(Boolean)) {
        const t = serverPreview.totals;

        return {
          rows: rows,
          subtotal: parseFloat(t.subtotal),
          disc: parseFloat(t.discount_total),
          tax: parseFloat(t.tax_total),
          total: parseFloat(t.total)
        };
      }
    }

    // Local fallback calculation.
    const rows = cart.map(l => ({ l: l, gross: r2(unitPrice(l) * l.quantity) }));
    const subtotal = r2(rows.reduce((s, r) => s + r.gross, 0));
    let disc = 0;
    const dv = parseFloat($('discValue').value) || 0;

    if (cfg.canDiscount && dv > 0) {
      disc = $('discType').value === 'percent'
        ? r2(subtotal * Math.min(dv, 100) / 100)
        : Math.min(dv, subtotal);
    }

    let left = disc, tax = 0, total = 0;

    rows.forEach((r, i) => {
      const share = i === rows.length - 1
        ? left
        : Math.min(r2(subtotal ? disc * r.gross / subtotal : 0), left);

      left = r2(left - share);
      const after = r2(r.gross - share);
      let t = 0, line = after;

      if (r.l.tax === 'vat' && parseFloat(cfg.vatRate) > 0) {
        const rate = parseFloat(cfg.vatRate) / 100;

        if (cfg.includeTax) {
          t = r2(after - after / (1 + rate));
        } else {
          t = r2(after * rate);
          line = r2(after + t);
        }
      }

      r.line = line;
      tax = r2(tax + t);
      total = r2(total + line);
    });

    return { rows: rows, subtotal: subtotal, disc: disc, tax: tax, total: total };
  }


  async function parkKiosk(trigger) {
    if (busy || !kioskReference) return;
    const code = kioskReference, token = kioskClaim;
    if (!await window.aesConfirm({
      title: 'Park kiosk order #' + code + '?', label: 'Park order', icon: 'fa-pause', trigger,
      message: 'Keep the unpaid items under this number for any cashier to resume. Customer details, manual discounts and payment entries will be cleared.'
    }) || busy || token !== kioskClaim) return;
    busy = true;
    $('chargeBtn').disabled = true;
    let released = false;
    try {
      const result = await post(cfg.urls.preview, {kiosk:'release', code, kiosk_claim:token});
      released = result.ok && result.data.ok;
    } catch { /* The server expires disconnected claims. */ }
    busy = false;
    closeKioskCart();
    flash(released ? 'Order #' + code + ' parked. Load the same number to resume.'
      : 'Cart closed. Release unconfirmed. Check kiosk order #' + code + ' before resuming.', !!released);
  }

  function closeKioskCart() {
    kioskClaim = null;
    clearTimeout(ct);
    $('custSearch').value = '';
    $('custResults').replaceChildren();
    resetCart();
    setCheckoutOpen(false);
    if (!$('touchMenu').hidden) loadMenu(1);
    $('scan').focus();
  }

  const cancelDialog = $('cancelKioskDialog');
  const cancelReason = $('cancelKioskReason');
  function hasKioskPayment() {
    return pays.some(p => Number(p.amount) || p.proof_file || p.proof_uploaded || p.proof_uploading || p.reference);
  }
  $('cancelKiosk').onclick = () => {
    if (busy || !cfg.canCancelKiosk || !kioskClaim) return;
    if (hasKioskPayment()) return showError('Clear payment entries before cancelling the order.');
    $('cancelKioskNumber').textContent = kioskReference;
    cancelReason.value = '';
    cancelDialog.showModal();
    cancelReason.focus();
  };
  $('keepKiosk').onclick = () => cancelDialog.close();
  $('cancelKioskForm').onsubmit = async event => {
    event.preventDefault();
    const reason = cancelReason.value.trim();
    if (!reason) {
      cancelReason.value = '';
      cancelReason.reportValidity();
      return;
    }
    if (busy || !kioskClaim || !cfg.canCancelKiosk || hasKioskPayment()) return;
    const code = kioskReference;
    busy = true;
    $('chargeBtn').disabled = true;
    cancelDialog.close();
    try {
      const result = await post(cfg.urls.preview, {kiosk:'cancel', code, reason, kiosk_claim:kioskClaim});
      if (result.ok && result.data.cancelled === code) {
        closeKioskCart();
        flash('Kiosk order #' + code + ' cancelled.', true);
      } else {
        showError(result.data.error || 'Cancellation refused. Check your permissions and order status.');
      }
    } catch {
      showError('Cancellation unconfirmed. Check the kiosk queue before taking payment.');
    } finally {
      busy = false;
      update();
    }
  };

  async function reduceKiosk(line, quantity, trigger) {
    if (busy || !kioskReference) return;
    if (!quantity && cart.length === 1) return parkKiosk(trigger);
    if (pays.some(p => Number(p.amount) || p.proof_file || p.proof_uploaded || p.proof_uploading)) {
      return showError('Clear payment entries before changing the order.');
    }
    const code = kioskReference, token = kioskClaim, index = cart.indexOf(line);
    if (index < 0 || !await window.aesConfirm({
      title: 'Change kiosk order #' + code + '?', trigger, danger:true,
      label: quantity ? 'Save quantity' : 'Remove item', icon:'fa-minus',
      message: (quantity ? line.name + ': ' + line.quantity + ' → ' + quantity : 'Remove all ' + line.quantity + ' × ' + line.name) +
        '. This updates the unpaid order for every cashier. Confirm with the customer.'
    }) || busy || token !== kioskClaim) return;
    busy = true;
    $('chargeBtn').disabled = true;
    showError('');
    try {
      const result = await post(cfg.urls.preview, {kiosk:'reduce', code, kiosk_claim:token, index, quantity});
      if (!result.ok || !result.data.claim) {
        showError(result.data.error || 'Could not confirm the change. Reload the kiosk order.');
        return;
      }
      kioskClaim = result.data.claim;
      if (quantity) line.quantity = quantity;
      else cart.splice(index, 1);
    } catch {
      showError('Change unconfirmed. Park and reload this number before taking payment.');
    } finally {
      busy = false;
      render();
    }
  }

  const holdGroup = $('holdLabel').parentElement;
  const hideHold = holdGroup.classList.contains('d-none');
  function render(skipPreview = false) {
    $('cancelKiosk').classList.toggle('d-none', !kioskReference || !cfg.canCancelKiosk);
    $('parkKiosk').classList.toggle('d-none', !kioskReference);
    $('clearBtn').classList.toggle('d-none', !!kioskReference);
    holdGroup.classList.toggle('d-none', hideHold || !!kioskReference);
    const featured = cart.some(l => l.featured);
    $('diningBox').hidden = !featured;
    if (!featured) $('dining').value = '';
    $('diningLabel').textContent = kioskReference ? 'Kiosk ' + kioskReference : 'Order type';
    if (!skipPreview) schedulePreview();
    const c = compute();
    const body = $('cartBody'); body.innerHTML = '';
    c.rows.forEach(function (r) {
      const l = r.l, tr = document.createElement('tr');

      const over = !l.madeToOrder && l.quantity > l.available;
      const actualPrice = r.unitPrice !== undefined ? r.unitPrice : unitPrice(l);
      const hasDiscount = r.discount > 0;
      const promoWon = r.discountType === 'promotion';

      const net = (r.gross - r.discount) / l.quantity;
      const discountName = promoWon ? (r.promotionName || 'Promotion') : (r.discountType || 'Discount');
      const stock = l.madeToOrder ? 'Made to order' : l.available + ' ' + l.unit + ' available';
      const priceHtml = (hasDiscount
        ? '<del class="text-body-secondary small me-1">' + money(actualPrice) + '</del>' +
          '<strong class="text-success-emphasis">' + money(net) + '</strong>'
        : money(actualPrice)) + '<small class="pos-unit text-body-secondary">/' + esc(l.unit) + '</small>';
      tr.innerHTML = '<td><button class="pos-line-info" type="button" aria-haspopup="dialog">' +
        '<span class="pos-item-name">' + esc(l.name) + '</span>' +
        (l.description ? '<span class="order-description">' + esc(l.description) + '</span>' : '') +
        (hasDiscount ? '<span class="pos-saving">−' + money(r.discount) + '</span>' : '') +
        '<span class="pos-stock ' + (over ? 'text-danger-emphasis fw-bold' : 'text-body-secondary') + '">' +
        (l.madeToOrder ? 'Made to order' : (over ? 'Low · ' : '') + esc(l.available) + ' ' + esc(l.unit)) + '</span></button></td>' +
        '<td class="pos-price text-end">' + priceHtml + '</td>' +
        '<td><div class="input-group input-group-sm"><button class="btn btn-outline-secondary" type="button" data-d="-1">-</button>' +
        '<input type="number" class="form-control text-center ' + (over ? 'is-invalid' : '') + '" min="' + (l.allow_decimal ? '0.001' : '1') + '" step="' + (l.allow_decimal ? '0.001' : '1') + '" value="' + l.quantity + '">' +
        '<button class="btn btn-outline-secondary" type="button" data-d="1">+</button></div></td>' +
        '<td class="text-end fw-semibold">' + money(r.line) + '</td>' +
        '<td><button class="btn btn-sm btn-link text-danger" type="button" title="Remove"><i class="fa-solid fa-xmark"></i></button></td>';
      const info = tr.querySelector('.pos-line-info');
      info.title = [l.name, l.sku, stock, hasDiscount ? discountName + ' · Save ' + money(r.discount) : ''].filter(Boolean).join(' · ');
      info.setAttribute('aria-label', 'Item details · ' + info.title);
      info.addEventListener('click', () => {
        $('posLineTitle').textContent = l.name;
        const facts = [['SKU', l.sku], ['Available', stock], ['Unit price', money(actualPrice) + ' / ' + l.unit]];
        if (hasDiscount) facts.push(['Discount', discountName], ['Savings per unit', money(r.discount / l.quantity)],
                                    ['Line savings', money(r.discount)]);
        facts.push(['Quantity', l.quantity], ['Line total', money(r.line)]);
        $('posLineFacts').replaceChildren();
        for (const [label, value] of facts) {
          const dt = document.createElement('dt'), dd = document.createElement('dd');
          dt.textContent = label; dd.textContent = value;
          $('posLineFacts').append(dt, dd);
        }
        $('posLineInfo').showModal();
      });
      const input = tr.querySelector('input');
      input.setAttribute('aria-label', 'Quantity for ' + l.name);
      input.addEventListener('change', function () {
        let q = parseFloat(input.value) || 0;
        if (!l.allow_decimal) q = Math.round(q);
        if (q <= 0) cart = cart.filter(x => x !== l); else l.quantity = q;
        render();
      });
      tr.querySelectorAll('[data-d]').forEach(b => b.addEventListener('click', function () {
        const q = Math.round((l.quantity + Number(b.dataset.d)) * 1000) / 1000;
        if (kioskReference) {
          if (q < l.quantity) reduceKiosk(l, q, b);
          return;
        }
        if (q <= 0) cart = cart.filter(x => x !== l); else l.quantity = q;
        render();
      }));
      const remove = tr.querySelector('.text-danger');
      remove.addEventListener('click', function () {
        if (kioskReference) return reduceKiosk(l, 0, remove);
        cart = cart.filter(x => x !== l);
        render();
      });
      if (l.recipe) {
        const status = tr.querySelector('.pos-stock');
        status.textContent = '';
        watchServings(status, l, tr.querySelector('[data-d="1"]'), 'cart', l.selection);
      }
      if (kioskReference) {
        input.disabled = true;
        tr.querySelector('[data-d="1"]').disabled = true;
        const minus = tr.querySelector('[data-d="-1"]');
        minus.setAttribute('aria-label', cart.length === 1 && l.quantity === 1 ? 'Park order' : 'Remove one ' + l.name);
        remove.title = cart.length === 1 ? 'Park order' : 'Remove ' + l.name;
        remove.setAttribute('aria-label', remove.title);
        if (cart.length === 1) remove.querySelector('i').className = 'fa-solid fa-pause';
      }
      if (l.measure_mode && !kioskReference) {
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'btn btn-outline-primary';
        edit.textContent = Number(l.quantity).toFixed(3) + ' ' + l.unit;
        edit.setAttribute('aria-label', 'Edit quantity for ' + l.name);
        if (l.package) {
          edit.disabled = true;
          edit.className = 'btn btn-outline-secondary';
          edit.setAttribute('aria-label', 'Sealed package ' + l.package);
          const code = document.createElement('small');
          code.className = 'd-block text-body-secondary';
          code.textContent = l.package;
          info.append(code);
        } else edit.onclick = () => openMeasure(l, true);
        input.parentElement.replaceWith(edit);
      }
      body.appendChild(tr);
    });
    queueServings();
    $('cartEmpty').style.display = cart.length ? 'none' : '';
    const itemCount = cart.reduce((sum, line) => sum + (line.measure_mode ? 1 : line.quantity), 0);
    $('mobileCartToggleCount').textContent = itemCount.toLocaleString('en-US') + (itemCount === 1 ? ' item' : ' items');
    $('cartItemCount').textContent = $('mobileCartToggleCount').textContent;
    $('mobileCartToggleTotal').textContent = money(c.total);
    $('sumSub').textContent = money(c.subtotal); $('sumDisc').textContent = '-' + money(c.disc);
    $('sumTax').textContent = money(c.tax); $('sumTotal').textContent = money(c.total);
    renderPayments(c);
  }

  function creditMode() { return !!(cfg.canCredit && $('creditMode')?.checked); }
  function resetCreditTerms() {
    if (!$('creditMode')) return;
    $('creditMode').checked = false;
    $('creditDue').max = cfg.creditPolicyRequired ? customer?.credit_max_due || cfg.creditToday : '';
    $('creditDue').value = cfg.creditPolicyRequired ? customer?.credit_max_due || cfg.creditToday : cfg.creditToday;
  }

  function paymentFigures(c) {
    if (creditMode()) {
      const due = $('creditDue').value;
      return {cash: 0, other: 0, cashDue: 0, change: 0, due: c.total,
              valid: c.total > 0 && !!customer && !kioskReference && !holdId &&
                !!due && due >= cfg.creditToday && (!cfg.creditPolicyRequired || (!!customer?.credit_max_due && due <= customer.credit_max_due)) && !pays.some(p => parseFloat(p.amount) > 0)};
    }
    let cash = 0, other = 0;
    pays.forEach(p => { const a = parseFloat(p.amount) || 0; if (p.method === 'cash') cash += a; else other += a; });
    const cashDue = r2(c.total - other);
    const change = cash > cashDue ? r2(cash - Math.max(cashDue, 0)) : 0;
    const due = r2(Math.max(cashDue - cash, 0));
    const valid = c.total > 0 && other <= c.total && due === 0 && !(cashDue <= 0 && cash > 0);
    return { cash: cash, other: other, cashDue: cashDue, change: change, due: due, valid: valid };
  }

  function renderPayments(c) {
    const wrap = $('payments');
    const f = paymentFigures(c);
  
    if (!wrap.dataset.built || wrap.dataset.count !== String(pays.length)) {
      wrap.innerHTML = '';
      wrap.dataset.built = '1';
      wrap.dataset.count = String(pays.length);
  
      pays.forEach(function (p, idx) {
        const row = document.createElement('div');
        row.className = 'mb-3';
  
        const digital = isDigitalPayment(p.method);
        const proofRequired = cfg.requireDigitalPaymentProof && digital;
  
        row.innerHTML =
          '<div class="input-group input-group-sm">' +
            '<select class="form-select pay-method" style="max-width:130px">' +
              cfg.methods.map(m =>
                '<option value="' + esc(m[0]) + '"' +
                (m[0] === p.method ? ' selected' : '') + '>' +
                esc(m[1]) +
                '</option>'
              ).join('') +
            '</select>' +
  
            '<input type="number" min="1" step="1" ' +
              'class="form-control pay-amount text-end" ' +
              'placeholder="Amount" value="' + esc(p.amount) + '">' +
  
            '<button class="btn btn-outline-secondary pay-exact" ' +
              'type="button" title="Fill the remaining amount">Exact</button>' +
  
            (pays.length > 1
              ? '<button class="btn btn-outline-danger pay-remove" ' +
                'type="button" title="Remove">' +
                '<i class="fa-solid fa-xmark"></i></button>'
              : '') +
          '</div>' +
  
          (digital
            ? '<div class="pay-proof-controls mt-1">' +
                '<input class="form-control form-control-sm pay-ref" ' +
                  'placeholder="Reference no. (optional)" aria-label="Payment reference number" ' +
                  'value="' + esc(p.reference) + '">' +
                '<div class="dropdown pay-proof-picker">' +
                  '<button class="btn btn-outline-secondary btn-sm dropdown-toggle" type="button" ' +
                    'data-bs-toggle="dropdown" aria-expanded="false" ' +
                    'title="Capture or choose payment proof">' +
                    '<i class="fa-solid fa-paperclip me-1"></i>Proof' +
                  '</button>' +
                  '<ul class="dropdown-menu dropdown-menu-end">' +
                    '<li><button type="button" class="dropdown-item pay-proof-camera-source" ' +
                      (parseFloat(p.amount) > 0 ? '' : 'disabled') + '>' +
                      '<i class="fa-solid fa-camera me-2"></i>Take photo</button></li>' +
                    '<input type="file" class="pay-proof-camera-input visually-hidden" ' +
                      'accept="image/*" capture="environment" aria-label="Capture payment proof" tabindex="-1" ' +
                      (parseFloat(p.amount) > 0 ? '' : 'disabled') + '>' +
                    '<li><label class="dropdown-item pay-proof-source mb-0">' +
                      '<i class="fa-regular fa-images me-2"></i>Choose from gallery' +
                      '<input type="file" class="pay-proof-gallery-input visually-hidden" ' +
                        'accept="image/jpeg,image/png,image/webp" aria-label="Choose payment proof image" ' +
                        (parseFloat(p.amount) > 0 ? '' : 'disabled') + '>' +
                    '</label></li>' +
                  '</ul>' +
                '</div>' +
                '<span class="small pay-proof-status ' +
                  (p.proof_uploaded ? 'text-success' : 'text-muted') + '" ' +
                  'role="status" aria-live="polite">' +
                  (p.proof_uploaded ? 'Uploaded' : (proofRequired ? 'Not uploaded · Required' : 'Not uploaded · Optional')) +
                '</span>' +
                '<img class="pay-proof-thumb d-none" alt="Payment proof preview">' +
              '</div>'
            : '');
  
        const sel = row.querySelector('.pay-method');
        const amt = row.querySelector('.pay-amount');
        const ref = row.querySelector('.pay-ref');
        const cameraInput = row.querySelector('.pay-proof-camera-input');
        const cameraSourceButton = row.querySelector('.pay-proof-camera-source');
        const galleryInput = row.querySelector('.pay-proof-gallery-input');
        const proofInputs = [cameraInput, galleryInput].filter(Boolean);
        p.proof_row = row;
  
        sel.addEventListener('change', function () {
          p.method = sel.value;
          resetPaymentProof(p);
          wrap.dataset.built = '';
          render();
        });
  
        amt.addEventListener('input', function () {
          p.amount = amt.value;
          resetPaymentProof(p);
          const amountValid = parseFloat(p.amount) > 0;
          proofInputs.forEach(input => { input.disabled = !amountValid; });
          if (cameraSourceButton) cameraSourceButton.disabled = !amountValid;
          update();
        });
  
        if (ref) {
          ref.addEventListener('input', function () {
            p.reference = ref.value;

            // Keep the selected/uploaded image. If its reference metadata changes,
            // update the existing pending proof with the same file after typing pauses.
            if (p.proof_uploaded && p.proof_file) {
              clearTimeout(p.proof_reference_timer);
              p.proof_upload_version = (p.proof_upload_version || 0) + 1;
              p.proof_uploading = true;
              setPaymentProofStatus(row, 'uploading', 'Updating reference…');
              p.proof_reference_timer = setTimeout(async function () {
                p.proof_uploading = false;
                try {
                  await uploadPaymentProof(p);
                } catch (error) {
                  setPaymentProofStatus(row, 'error', error.message || 'Could not update reference.');
                }
                update();
              }, 500);
            }
            update();
          });
        }
  
        async function handleProofFile(selectedFile) {
            resetPaymentProof(p);
            p.proof_file = selectedFile || null;
            const preview = row.querySelector('.pay-proof-thumb');

            if (!p.proof_file) {
              setPaymentProofStatus(row, 'idle', proofRequired ? 'Not uploaded · Required' : 'Not uploaded · Optional');
              update();
              return;
            }

            p.proof_preview_url = URL.createObjectURL(p.proof_file);
            if (preview) {
              preview.src = p.proof_preview_url;
              preview.hidden = false;
              preview.classList.remove('d-none');
            }

            if (!(parseFloat(p.amount) > 0)) {
              p.proof_file = null;
              if (p.proof_preview_url) URL.revokeObjectURL(p.proof_preview_url);
              p.proof_preview_url = null;
              if (preview) {
                preview.removeAttribute('src');
                preview.hidden = true;
                preview.classList.add('d-none');
              }
              setPaymentProofStatus(row, 'error', 'Enter a payment amount before choosing proof.');
              update();
              return;
            }

            setPaymentProofStatus(row, 'selected', 'Image selected');
            update();

            try {
              await uploadPaymentProof(p);
            } catch (error) {
              setPaymentProofStatus(row, 'error', error.message || 'Upload failed. Choose the file to retry.');
            }
            update();
        }

        if (cameraInput) {
          cameraInput.addEventListener('change', function () {
            handleProofFile(cameraInput.files[0] || null);
            cameraInput.value = '';
          });
        }
        if (galleryInput) {
          galleryInput.addEventListener('change', function () {
            handleProofFile(galleryInput.files[0] || null);
            galleryInput.value = '';
          });
        }

        if (cameraSourceButton) {
          cameraSourceButton.addEventListener('click', async function () {
            if (!(parseFloat(p.amount) > 0)) return;
            const useDesktopCamera = window.matchMedia &&
              window.matchMedia('(pointer: fine)').matches &&
              navigator.mediaDevices && navigator.mediaDevices.getUserMedia;

            if (!useDesktopCamera) {
              cameraInput.click();
              return;
            }

            const modalElement = document.getElementById('posCameraModal');
            const video = document.getElementById('posCameraVideo');
            const captureButton = document.getElementById('posCameraCapture');
            const errorElement = document.getElementById('posCameraError');
            if (!modalElement || !video || !captureButton || !window.bootstrap) {
              cameraInput.click();
              return;
            }

            const modal = bootstrap.Modal.getOrCreateInstance(modalElement);
            let stream = null;
            const stopStream = function () {
              if (stream) {
                stream.getTracks().forEach(track => track.stop());
                stream = null;
              }
              video.srcObject = null;
            };
            const onCapture = function () {
              if (!video.videoWidth || !video.videoHeight) return;
              const canvas = document.createElement('canvas');
              canvas.width = video.videoWidth;
              canvas.height = video.videoHeight;
              canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
              canvas.toBlob(async function (blob) {
                if (!blob) {
                  errorElement.textContent = 'Could not capture the image. Please try again.';
                  errorElement.classList.remove('d-none');
                  return;
                }
                stopStream();
                modal.hide();
                const captured = new File([blob], 'payment-proof-' + Date.now() + '.jpg', { type: 'image/jpeg' });
                await handleProofFile(captured);
              }, 'image/jpeg', 0.88);
            };
            captureButton.addEventListener('click', onCapture);
            modalElement.addEventListener('hidden.bs.modal', function cleanup() {
              stopStream();
              captureButton.removeEventListener('click', onCapture);
              modalElement.removeEventListener('hidden.bs.modal', cleanup);
            });

            errorElement.classList.add('d-none');
            errorElement.textContent = '';
            modal.show();
            try {
              stream = await navigator.mediaDevices.getUserMedia({
                video: { facingMode: 'environment' },
                audio: false
              });
              video.srcObject = stream;
              await video.play();
            } catch (error) {
              stopStream();
              errorElement.textContent = error.name === 'NotAllowedError'
                ? 'Camera permission was denied. Allow camera access in your browser settings.'
                : error.name === 'NotFoundError'
                  ? 'No available camera was found on this computer.'
                  : 'Could not open the camera. Check browser permissions and make sure this page uses HTTPS or localhost.';
              errorElement.classList.remove('d-none');
            }
          });
        }
  
        row.querySelector('.pay-exact').addEventListener('click', function () {
          const cc = compute();
          const others = pays.reduce(
            (s, q, j) => j === idx ? s : s + (parseFloat(q.amount) || 0),
            0
          );
  
          p.amount = String(r2(Math.max(cc.total - others, 0)));
          resetPaymentProof(p);
          amt.value = p.amount;
          update();
        });
  
        const rm = row.querySelector('.pay-remove');
  
        if (rm) {
          rm.addEventListener('click', function () {
            pays.splice(idx, 1);
            wrap.dataset.built = '';
            render();
          });
        }
  
        wrap.appendChild(row);
      });
    }
  
    $('sumChange').textContent = money(f.change);
    $('sumDue').textContent = money(f.due);
    $('sumDue').className = f.due > 0 ? (creditMode() ? 'text-warning' : 'text-danger') : 'text-success';
    $('dueLabel').textContent = creditMode() ? 'On account' : 'Still to pay';
    wrap.classList.toggle('d-none', creditMode());
    $('addPay').classList.toggle('d-none', creditMode());
    if ($('creditTerms')) $('creditTerms').hidden = !creditMode();

    const hasItems = cart.length > 0;
    const checkoutPanel = $('posCheckoutPanel');
    checkoutPanel.classList.toggle('is-empty', !hasItems);
    checkoutPanel.querySelectorAll('input, select, textarea, button').forEach(control => {
      const kioskLocked = kioskReference && ['dining', 'priceType', 'holdLabel', 'holdBtn'].includes(control.id);
      control.disabled = !hasItems || !!kioskLocked || (control.id === 'discType' || control.id === 'discValue') && !cfg.canDiscount;
    });
    $('chargeBtn').disabled = !$('invoiceAlert').hidden || shiftBlocked() || cfg.canCheckout === false || needsPricing() || !hasItems || busy || !f.valid || pays.some(p => p.proof_uploading);
    if ($('creditMode')) {
      const policyBlocked = cfg.creditPolicyRequired && !customer?.credit_max_due;
      $('creditMode').disabled = !hasItems || busy || (!creditMode() && (
        !customer || policyBlocked || !!holdId || !!kioskReference || pays.some(p => parseFloat(p.amount) > 0 || p.proof_uploading)));
      if ($('creditPolicyHint')) {
        $('creditPolicyHint').hidden = !cfg.creditPolicyRequired || !customer;
        $('creditPolicyHint').textContent = policyBlocked ? 'Customer credit is not enabled. Ask the owner to review the credit account.' : 'Approved payment terms: due by ' + (customer?.credit_max_due || '') + '. Balance and overdue checks run at checkout.';
      }
      if (!busy) $('chargeBtn').textContent = creditMode() ? 'Record credit sale' : (printer.auto_print === false ? 'Charge' : 'Charge & print receipt');
      if (creditMode()) $('holdBtn').disabled = true;
    }
  }


  function update() { renderPayments(compute()); }

  // --------------------------------------------------------------- scanning and search
  // $('scan').addEventListener('keydown', async function (e) {
  //   if (e.key !== 'Enter') return;
  //   e.preventDefault();
  //   const code = e.target.value.trim(); if (!code) return;
  //   try {
  //     const res = await fetch(cfg.urls.lookup + '?code=' + encodeURIComponent(code));
  //     const data = await res.json();
  //     if (res.ok) addItem(data); else flash(data.error || 'Not found', false);
  //   } catch (err) { flash('Could not reach the server.', false); }
  //   e.target.value = ''; e.target.focus();
  // });

  // --------------------------------------------------------------- scanning and search
let scanning = false;

async function lookupBarcode() {
  const scan = $('scan');
  const code = scan.value.trim();

  if (!code || scanning || busy) return;

  scanning = true;
  $('scanBtn').disabled = true;

  try {
    const res = await fetch(
      cfg.urls.lookup + '?code=' + encodeURIComponent(code)
    );

    const data = await res.json();

    if (res.ok) {
      addItem(data);
      scan.value = '';
    } else {
      flash(data.error || 'Not found', false);
    }

  } catch (err) {
    flash('Could not reach the server.', false);

  } finally {
    scanning = false;
    $('scanBtn').disabled = false;
    if (!measureDialog.open) scan.focus();
  }
}

// Physical barcode scanner or keyboard Enter
$('scan').addEventListener('keydown', function (e) {
  if (e.key !== 'Enter' || e.isComposing) return;

  // Treat Enter/Go as a barcode submission, never as form navigation/submission.
  e.preventDefault();
  e.stopPropagation();
  lookupBarcode();
});

// Mobile button
$('scanBtn').addEventListener('click', lookupBarcode);

  let st;
  async function runProductSearch() {
    const input = $('search');
    const box = $('results');
    const q = input.value.trim();
    box.innerHTML = '';
    if (q.length < 2) return;

    const searchKey = key;
    const field = $('searchField').value;
    try {
      const response = await fetch(
        cfg.urls.search + '?q=' + encodeURIComponent(q) + '&field=' + encodeURIComponent(field)
      );
      if (!response.ok) throw new Error('Search request failed');
      const data = await response.json();

      if (key !== searchKey || input.value.trim() !== q) return;
      data.results.forEach(function (p) {
        if (!p.made_to_order && Number(p.available) <= 0) return;

        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'list-group-item list-group-item-action d-flex justify-content-between align-items-center';
        const identifiers = [p.sku, p.barcode, p.brand, p.category].filter(Boolean).join(' · ');
        const priceDisplay = p.promotion
          ? '<span class="text-end">' +
              '<span class="text-decoration-line-through text-muted small">' + money(parseFloat(p.price)) + '</span> ' +
              '<span class="text-success fw-semibold">' + money(parseFloat(p.promotion.final_price)) + '</span>' +
              '<div class="small text-success">' + esc(p.promotion.name) + '</div>' +
            '</span>'
          : '<span>' + money(parseFloat(p.price)) + '</span>';

        b.innerHTML =
          '<span class="me-2">' + esc(p.name) +
            '<small class="text-muted d-block">' + esc(identifiers) + '</small>' +
          '</span>' +
          '<span class="text-end flex-shrink-0">' + priceDisplay +
            '<small class="text-muted d-block">(' + (p.made_to_order ? 'Made to order' : esc(p.available) + ' ' + esc(p.unit)) + ')</small>' +
          '</span>';
        b.onclick = function () {
          addItem(p);
          box.innerHTML = '';
          input.value = '';
          $('scan').focus();
        };
        if (p.has_recipe) watchServings(b.firstElementChild, p, b, p.menu_groups?.length ? 'options' : 'base');
        box.appendChild(b);
      });
    } catch (err) {
      flash('Could not search products. Please try again.', false);
    }
  }

  $('search').addEventListener('input', function () {
    clearTimeout(st);
    st = setTimeout(runProductSearch, 250);
  });

  $('searchField').addEventListener('change', function () {
    clearTimeout(st);
    runProductSearch();
  });

  // --------------------------------------------------------------- customer
  function showCustomer() {
    const box = $('custSelected');
    box.classList.toggle('d-none', !customer); $('custSearch').classList.toggle('d-none', !!customer);
    if (customer) box.querySelector('span').textContent = customer.name + (parseFloat(customer.discount) > 0 ? ' (' + customer.discount + (cfg.workspaceRevision ? '% retail discount)' : '% discount)') : '');
  }
  let ct; $('custSearch').addEventListener('input', function (e) {
    $('custResults').replaceChildren();
    clearTimeout(ct); ct = setTimeout(async function () {
      const q = e.target.value.trim(), box = $('custResults'); box.innerHTML = '';
      if (q.length < 2) return;
      let data;
      try {
        const response = await fetch(cfg.urls.customers + '?q=' + encodeURIComponent(q), {headers: workspaceHeaders()});
        if (!response.ok) throw Error();
        data = await response.json();
      } catch {
        if (q === e.target.value.trim()) flash('Customer search unavailable. Reopen POS to refresh access.', false);
        return;
      }
      if (customer || q !== e.target.value.trim()) return;
      box.replaceChildren();
      data.results.forEach(function (c) {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'list-group-item list-group-item-action';
        b.innerHTML = esc(c.name) + ' <small class="text-muted">' + esc(c.phone) + '</small>';
        b.onclick = function () {
          customer = c; resetCreditTerms(); box.innerHTML = ''; e.target.value = '';
          if (!cfg.workspaceRevision && cfg.canDiscount && parseFloat(c.discount) > 0) { $('discType').value = 'percent'; $('discValue').value = c.discount; }
          showCustomer(); render();
        };
        box.appendChild(b);
      });
    }, 250);
  });

  $('custClear').addEventListener('click', function () {
        customer = null;
        resetCreditTerms();
        showCustomer();
        render();
    });

  // --------------------------------------------------------------- actions
  function payload() {
    return { key: key, dining: $('dining').value, kiosk_reference: kioskReference, kiosk_claim: kioskClaim, hold_id: holdId, hold_version: cfg.initial.hold_version, customer_id: customer ? customer.id : null, price_type: $('priceType').value,
             discount_type: $('discType').value, discount_value: $('discValue').value || 0, label: $('holdLabel').value,
             items: cart.map(cartLine),
             payments: pays
              .filter(p => parseFloat(p.amount) > 0)
              .map(p => ({
                method: p.method,
                amount: p.amount,
                reference: p.reference,
                ...(isDigitalPayment(p.method)
                  ? { payment_key: p.payment_key }
                  : {})
              })) };
  }
  async function post(url, body) {
    const res = await fetch(url, { method: 'POST', headers: { ...workspaceHeaders(), 'Content-Type': 'application/json', 'X-CSRFToken': cfg.csrf }, body: JSON.stringify(body) });
    let data = {}; try { data = await res.json(); } catch (e) { data = { error: 'Unexpected response from the server.' }; }
    return { ok: res.ok, data: data };
  }

  async function uploadPaymentProof(payment) {
    if (!payment.proof_file) {
      throw new Error('Choose a payment screenshot first.');
    }

    const uploadVersion = payment.proof_upload_version || 0;
    const formData = new FormData();
    formData.append('checkout_key', key);
    formData.append('payment_key', payment.payment_key);
    formData.append('method', payment.method);
    formData.append('amount', payment.amount);
    formData.append('reference', payment.reference || '');
    formData.append('image', payment.proof_file);

    payment.proof_uploading = true;
    setPaymentProofStatus(payment.proof_row, 'uploading', 'Uploading…');
    update();

    try {
      const response = await fetch(cfg.paymentProofUpload, {
        method: 'POST',
        headers: { ...workspaceHeaders(), 'X-CSRFToken': cfg.csrf },
        body: formData
      });

      let data = {};
      try {
        data = await response.json();
      } catch (e) {
        data = { error: 'Unexpected response from the upload server.' };
      }

      if (!response.ok) {
        throw new Error(data.error || 'Payment screenshot upload failed.');
      }

      if (uploadVersion === (payment.proof_upload_version || 0)) {
        payment.proof_uploaded = true;
        setPaymentProofStatus(payment.proof_row, 'uploaded', 'Uploaded');
      }
      return true;
    } catch (error) {
      if (uploadVersion === (payment.proof_upload_version || 0)) {
        payment.proof_uploaded = false;
        setPaymentProofStatus(payment.proof_row, 'error', error.message || 'Upload failed');
      }
      throw error;
    } finally {
      if (uploadVersion === (payment.proof_upload_version || 0)) {
        payment.proof_uploading = false;
      }
    }
  }

  const needsPricing = () => cfg.workspaceRevision && !serverPreview?.ok;
  function pricingStatus(message, retry = false) {
    if (!cfg.workspaceRevision) return;
    $('pricingStatus').textContent = message;
    $('retryPricing').hidden = !retry;
  }
  $('retryPricing')?.addEventListener('click', () => render());

  function schedulePreview() {
      clearTimeout(previewTimer);

      const requestId = ++previewRequestId;
      serverPreview = null;
      pricingStatus(cart.length ? 'Checking prices and discounts…' : '');
      if (!cart.length) {
          // serverPreview = null;
          return;
      }

      previewTimer = setTimeout(async function () {
          const previewData = {
              customer_id: customer ? customer.id : null,
              price_type: $('priceType').value,
              discount_type: $('discType').value,
              discount_value: $('discValue').value || 0,
              items: cart.map(cartLine)
          };

          try {
              const response = await post(cfg.urls.preview, previewData);

              // Ignore outdated responses.
              if (requestId !== previewRequestId) return;

              if (!response.ok || !response.data.ok || !response.data.totals ||
                  response.data.items?.length !== cart.length ||
                  !cart.every((line, i) => Number(response.data.items[i].variant_id) === Number(line.id))) {
                serverPreview = null;
                pricingStatus(response.data.error || 'Could not confirm prices.', true);
                flash(response.data.error || 'Preview failed.', false);
                return;
            }

              serverPreview = response.data;
              pricingStatus('');
              render(true);

          } catch (err) {
              if (requestId !== previewRequestId) return;

              serverPreview = null;
              pricingStatus('Could not confirm prices.', true);
          }
      }, 200);
    }

  function showError(msg) { const el = $('posError'); el.textContent = msg; el.classList.toggle('d-none', !msg); }

  function resetCart() {
    dropClaim(kioskReference, kioskClaim);
    kioskClaim = null;
    kioskReference = '';
    $('dining').value = '';
    cart = []; customer = null;
    resetCreditTerms();
    pays.forEach(resetPaymentProof);
    pays = [{
      method: 'cash',
      amount: '',
      reference: '',
      payment_key: uuid(),
      proof_file: null,
      proof_uploaded: false,
      proof_uploading: false
    }];
    $('payments').dataset.built = '';
    $('discValue').value = ''; key = uuid(); holdId = null; showCustomer(); render();
  }

  const complete = $('saleComplete');
  const paper = $('receiptPaper');
  const printButton = $('printReceipt');
  let completedSale = null;

  let browserCopy = false;

  async function dispatchReceipt(sale) {
    if (!window.printAgent?.connected() || browserCopy) {
      if (browserCopy) {
        const doc = paper.contentDocument;
        for (const receipt of doc.querySelectorAll('.receipt')) {
          if (receipt.querySelector('.copy-label')) continue;
          const label = doc.createElement('strong');
          label.className = 'copy-label';
          label.textContent = 'REPRINT';
          receipt.prepend(label);
        }
      }
      printPaper();
      return;
    }
    printButton.disabled = true;
    $('receiptStatus').textContent = 'Sending to the Windows queue…';
    let message;
    try {
      const queue = await window.printAgent.send(sale, paper.contentDocument.querySelector('.receipt'));
      message = 'Submitted to ' + queue + '. Check the printer for output.';
    } catch (error) {
      message = 'Sale saved. ' + error.message + ' Check the queue before printing a browser copy.';
    }
    if (sale !== completedSale || !complete.open) return;
    browserCopy = true;
    $('receiptStatus').textContent = message;
    printButton.textContent = 'Print browser copy';
    printButton.disabled = false;
  }

  function printPaper() {
    try {
      paper.contentWindow.print();
      browserCopy = true;
      printButton.textContent = 'Print again';
    } catch {
      $('receiptStatus').textContent = 'Printing unavailable. The sale is saved. Try printing again.';
    }
  }

  async function loadPaper(sale, printNow = true) {
    printButton.disabled = true;
    printButton.textContent = 'Print receipt';
    $('receiptStatus').textContent = 'Preparing receipt…';
    try {
      const url = new URL(sale.receipt_url, location.href);
      if (url.origin !== location.origin) throw Error();
      url.searchParams.delete('print');
      const response = await fetch(url.href, {cache: 'no-store', redirect: 'error', headers: workspaceHeaders()});
      if (!response.ok) throw Error();
      const source = new DOMParser().parseFromString(await response.text(), 'text/html');
      if (sale !== completedSale || !complete.open) return;
      const receipt = source.querySelector('.receipt');
      if (!receipt || !source.querySelector('style')) throw Error();
      // Only the server-rendered receipt and its print rules belong in the print frame.
      const doc = paper.contentDocument;
      const style = doc.createElement('style');
      style.textContent = source.querySelector('style').textContent +
        'body{margin:0;line-height:1.5} .text-center{text-align:center} table{border-collapse:collapse}' +
        '.receipt{box-sizing:border-box;max-width:100%;overflow-wrap:anywhere}';
      doc.head.replaceChildren(style);
      doc.title = 'Receipt ' + sale.number;
      doc.body.replaceChildren(doc.importNode(receipt, true));
      window.receiptPrinter.layout(doc, printer);
      paper.classList.toggle('show-preview', !!printer.receipt_preview);
      paper.setAttribute('aria-hidden', String(!printer.receipt_preview));
      paper.tabIndex = printer.receipt_preview ? 0 : -1;
      paper.hidden = false;
      $('receiptStatus').textContent = '';
      printButton.disabled = false;
      if (browserCopy) {
        $('receiptStatus').textContent = 'Sale already recorded. Check the printer before printing a copy.';
        printButton.textContent = 'Print browser copy';
      } else if (printNow) dispatchReceipt(sale);
    } catch {
      if (sale !== completedSale || !complete.open) return;
      $('receiptStatus').textContent = 'Sale saved. Receipt unavailable. Retry without charging again.';
      printButton.textContent = 'Retry receipt';
      printButton.disabled = false;
    }
  }

  printButton.addEventListener('click', () => {
    if (!completedSale) return;
    if (paper.hidden) loadPaper(completedSale);
    else dispatchReceipt(completedSale);
  });
  // A scanner can send Enter or Escape while the cashier is counting change.
  complete.addEventListener('cancel', event => event.preventDefault());
  $('nextSale').addEventListener('click', () => complete.close());
  complete.addEventListener('close', () => {
    completedSale = null;
    paper.hidden = true;
    paper.contentDocument.body.replaceChildren();
    if (activeTerminal && !shiftBlocked()) $('scan').focus();
  });

  async function openCashDrawer(sale) {
    const status = $('drawerStatus');
    status.textContent = '';
    if (!sale.printer?.drawer_pin || sale.duplicate || !(Number(sale.cash_received) > 0)) return;
    status.textContent = 'Requesting cash drawer…';
    let message;
    try {
      await window.printAgent.pulse(sale);
      message = 'Drawer command queued. Check the drawer.';
    } catch {
      message = 'Sale saved. Drawer opening unconfirmed. Check the drawer and queue before handling cash.';
    }
    if (completedSale === sale && complete.open) status.textContent = message;
  }

  function finishSale(sale) {
    const resumed = !!holdId;
    clearTimeout(st);
    clearTimeout(ct);
    for (const id of ['scan', 'search', 'custSearch', 'holdLabel']) $(id).value = '';
    for (const id of ['results', 'custResults', 'scanMsg']) $(id).replaceChildren();
    $('priceType').value = 'retail';
    $('discType').value = 'percent';
    cfg.initial = {items: []};
    kioskClaim = null;
    resetCart();
    if (!$("touchMenu").hidden) loadMenu(1);
    setCheckoutOpen(false);
    if (resumed) {
      if (shift?.pending_holds) shift.pending_holds--;
      const count = document.querySelector('#posHeld .badge');
      if (count) count.textContent = Math.max(0, Number(count.textContent) - 1);
      $('holdBtn').lastChild.textContent = 'Hold';
      const url = new URL(location.href);
      url.searchParams.delete('hold');
      history.replaceState(history.state, '', url.href);
    }
    completedSale = sale;
    browserCopy = !!sale.duplicate;
    if (sale.printer) setPrinter(sale.printer);
    $('saleNumber').textContent = 'Receipt ' + sale.number;
    $('pickupNumber').hidden = !sale.pickup_number;
    $('pickupNumber').textContent = sale.pickup_number ? 'Pickup ' + sale.pickup_number : '';
    $('paidTotal').textContent = money(Number(sale.total));
    $('paidChange').textContent = money(Number(sale.change));
    const cash = Number(sale.cash_received);
    const drawer = cash && !sale.duplicate && printer.simulate_drawer !== false;
    $('drawerArt').toggleAttribute('hidden', !drawer);
    $('cashRow').hidden = $('changeRow').hidden = !cash;
    $('cashReceived').textContent = money(cash);
    $('saleHeading').textContent = sale.credit_due_on ? 'Credit sale recorded' : (drawer ? 'Cash drawer open' : 'Payment complete');
    $('drawerReminder').textContent = sale.credit_due_on ? 'Payment due ' + sale.credit_due_on + '. Collect through Accounts Receivable.' : !cash ? 'You can start the next sale when ready.'
      : Number(sale.change) > 0 ? 'Put the cash away and give the customer their change.'
      : 'Exact cash received. Put the payment away before starting the next sale.';
    complete.showModal();
    openCashDrawer(sale);
    loadPaper(sale, printer.auto_print !== false);
  }

  if (cfg.onlineOrder && $('onlinePost')) $('onlinePost').addEventListener('click', async () => {
    const status = $('onlinePostStatus');
    if (busy || cfg.onlineOrder.posted || !activeTerminal || !$('invoiceAlert').hidden || shiftBlocked() || cfg.canCheckout === false) {
      status.textContent = 'Select an available terminal and open your shift before posting.';
      return;
    }
    if (!$('onlinePostAck').checked) { status.textContent = 'Confirm the order and payment details first.'; return; }
    busy = true;
    $('onlinePost').disabled = true;
    status.textContent = 'Posting order…';
    try {
      const body = {online_order: cfg.onlineOrder.reference, key: cfg.onlineOrder.reference};
      if (cfg.onlineOrder.credit) body.credit_due_on = 'approved_terms';
      if (cfg.onlineOrder.card) body.card_method = $('onlineCardMethod').value;
      const session = window.printAgent?.drawerSession?.();
      if (session) body.drawer_session = session;
      const r = await post(cfg.urls.checkout, body);
      if (!r.ok || !r.data.ok) throw new Error(r.data.error || 'Could not post the order.');
      cfg.onlineOrder.posted = true;
      status.textContent = 'Posted as ' + r.data.number + '. Return to the order to complete fulfillment.';
      finishSale(r.data);
    } catch (err) {
      status.textContent = err.message || 'The order could not be posted.';
    } finally {
      busy = false;
      $('onlinePost').disabled = cfg.onlineOrder.posted;
    }
  });
  $('chargeBtn').addEventListener('click', async function () {
    if (busy || !activeTerminal || !cart.length || !$('invoiceAlert').hidden || shiftBlocked() || cfg.canCheckout === false || needsPricing()) return;
    if (scanning) return showError('Wait for the barcode lookup to finish.');
    if (!paymentFigures(compute()).valid) return showError('Check customer, terms and payment amounts.');
    $('posWorkspace').inert = true;
    let saved;
    const pricedCart = previewRequestId;
    busy = true; showError(''); $('chargeBtn').disabled = true;
    $('chargeBtn').innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Processing...';
    try {

      const activePayments = creditMode() ? [] : pays.filter(
        p => parseFloat(p.amount) > 0
      );
      
      // Upload screenshots before checkout.
      for (const payment of activePayments) {
        if (!isDigitalPayment(payment.method)) {
          continue;
        }
      
        if (payment.proof_file && !payment.proof_uploaded) {
          await uploadPaymentProof(payment);
        }
      
        if (cfg.requireDigitalPaymentProof && !payment.proof_uploaded) {
          throw new Error(
            'Please upload the payment screenshot for ' +
            payment.method.toUpperCase() + '.'
          );
        }
      }
      
      if (cfg.workspaceRevision && pricedCart !== previewRequestId) {
        throw Error('Cart changed. Review the new total before charging.');
      }
      const checkout = payload();
      if (creditMode()) { checkout.credit_due_on = $('creditDue').value; checkout.payments = []; }
      const session = window.printAgent?.drawerSession?.();
      if (session) checkout.drawer_session = session;
      const r = await post(cfg.urls.checkout, checkout);

      if (r.ok && r.data.ok) {
        saved = r.data;
      } else {
        showError(r.data.error || 'The sale could not be confirmed.');
      }
    } catch (err) {
      showError(err.message || 'Could not complete checkout.');
    }
    $('posWorkspace').inert = false;
    busy = false;
    setPrinter(printer);
    if (saved) finishSale(saved);
    else render();
  });
  $('holdBtn').addEventListener('click', async function () {
    if (busy || cfg.canHold === false || creditMode()) return;
    if (kioskReference) return showError('Kiosk orders are already saved. Park the order to retrieve it later.');
    if (!cart.length) return showError('The cart is empty.');
    busy = true;
    $('holdBtn').disabled = $('chargeBtn').disabled = true;
    showError('');
    try {
      const r = await post(cfg.urls.hold, payload());
      if (r.ok) { window.location.replace(r.data.url); return; }
      showError(r.data.error || 'Could not hold the sale. Check your permissions and terminal.');
    } catch (error) {
      showError('Could not confirm the hold. Check Held sales before trying again.');
    }
    busy = false;
    render();
  });
  $('parkKiosk').onclick = () => parkKiosk($('parkKiosk'));
  $('clearBtn').addEventListener('click', async function () {
    if (kioskReference) return parkKiosk(this);
    if (busy) return;
    if (holdId && cfg.workspaceRevision) {
      if (await window.aesConfirm({
        title: 'Start a new sale?', message: 'This sale will stay on hold and its stock will remain reserved.',
        label: 'Start new sale', icon: 'fa-pause', trigger: this
      }) && !busy) {
        window.location.replace(window.location.pathname);
      }
      return;
    }
    if (cart.length && !await window.aesConfirm({
      title: 'Clear this cart?', danger: true, label: 'Clear cart', icon: 'fa-cart-shopping',
      message: 'All items, discounts, customer details and payments will be removed from this sale.',
      trigger: this
    })) return;
    if (busy) return;
    resetCart();
    setCheckoutOpen(false);
    if (!$("touchMenu").hidden) loadMenu(1);
    $('scan').focus();
  });
  $('creditMode')?.addEventListener('change', () => render());
  $('creditDue')?.addEventListener('input', () => render());
  $('addPay').addEventListener('click', function () {
    pays.push({
      method: 'gcash',
      amount: '',
      reference: '',
      payment_key: uuid(),
      proof_file: null,
      proof_uploaded: false,
      proof_uploading: false
    });
  
    $('payments').dataset.built = '';
    render();
  });
  ['priceType', 'discType', 'discValue'].forEach(id => {
      $(id).addEventListener('input', function () {
          console.log('Discount input changed:', {
              id: id,
              value: $(id).value,
              canDiscount: cfg.canDiscount
          });
          render();
      });
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'F2') { e.preventDefault(); $('scan').focus(); } });

  // Tap menu uses the same cart and server-side pricing as a scan.
  let menuRequest = 0;
  const tiles = $('menuTiles');
  const menuEnd = document.createElement('div');
  menuEnd.className = 'menu-end';
  menuEnd.setAttribute('role', 'status');
  const moreMenu = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting) && menuEnd.dataset.next && !$('touchMenu').hidden) {
      loadMenu(Number(menuEnd.dataset.next));
    }
  }, {root: tiles, rootMargin: '0px 0px 100px'});

  const menuPref = 'pos.menu.' + cfg.workspaceRevision;
  const salePref = menuPref + '.minimized';
  let minimizeSale = false;
  try { minimizeSale = localStorage.getItem(salePref) === '1'; } catch {}

  function syncSalePanel() {
    const workspace = $('posWorkspace');
    const button = $('saleToggle');
    // Keep the order visible on narrow checkout screens and barcode-only sales.
    const narrowCheckout = workspace.classList.contains('mobile-cart-view') && matchMedia('(max-width: 767.98px)').matches;
    const reviewingKiosk = kioskReference && workspace.classList.contains('mobile-cart-view');
    button.hidden = $('touchMenu').hidden || narrowCheckout || !!reviewingKiosk;
    const minimized = minimizeSale && !button.hidden;
    workspace.classList.toggle('sale-minimized', minimized);
    $('saleItems').hidden = minimized;
    button.setAttribute('aria-expanded', String(!minimized));
    button.title = minimized ? 'Expand current sale' : 'Minimize current sale';
    button.setAttribute('aria-label', button.title);
    button.querySelector('i').className = 'fa-solid fa-chevron-' + (minimized ? 'up' : 'down');
  }

  matchMedia('(max-width: 767.98px)').addEventListener('change', syncSalePanel);

  $('saleToggle').onclick = () => {
    minimizeSale = !minimizeSale;
    syncSalePanel();
    queueServings();
    try { localStorage.setItem(salePref, minimizeSale ? '1' : '0'); } catch {}
  };

  const picker = $('categoryPicker');
  const featuredSearch = $('featuredSearch');
  let categories = [], applied = new Set(), pending = new Set(), filterTimer;
  let menuQuery = '';

  function syncMenuFilters() {
    const labels = categories.filter(([id]) => applied.has(id)).map(([, name]) => name);
    const summary = labels.length > 1 ? labels.length + ' categories' : labels[0] || 'All featured';
    $('menuCategory').querySelector('span').textContent = summary;
    $('menuCategory').title = labels.join(', ') || 'Filter featured categories';
    $('menuReset').hidden = !applied.size && !menuQuery;
  }
  function updateSelection() {
    $('categoryCount').textContent = pending.size ? pending.size + ' selected' : 'All featured';
  }
  function showCards() {
    const term = $('categorySearch').value.trim().toLocaleLowerCase();
    const cards = $('categoryCards');
    cards.replaceChildren();
    for (const [id, name, count] of categories) {
      if (!name.toLocaleLowerCase().includes(term)) continue;
      const card = document.createElement('button');
      card.type = 'button';
      card.dataset.keepLabel = '';
      card.setAttribute('aria-pressed', String(pending.has(id)));
      card.innerHTML = '<i class="fa-solid fa-circle-check" aria-hidden="true"></i><strong></strong><small></small>';
      card.querySelector('strong').textContent = name;
      card.querySelector('small').textContent = count == null ? 'Featured' : count + ' featured';
      card.onclick = () => {
        if (pending.has(id)) pending.delete(id);
        else pending.add(id);
        card.setAttribute('aria-pressed', String(pending.has(id)));
        updateSelection();
      };
      cards.append(card);
    }
    if (!cards.childElementCount) cards.textContent = 'No matching categories.';
    cards.scrollTop = 0;
    updateSelection();
  }
  $('menuCategory').onclick = () => {
    pending = new Set(applied);
    $('categorySearch').value = '';
    showCards();
    picker.showModal();
  };
  $('categorySearch').oninput = showCards;
  $('categoryCancel').onclick = () => picker.close();
  $('categoryClear').onclick = () => {
    pending.clear();
    $('categorySearch').value = '';
    showCards();
  };
  function refreshFeatured() {
    clearTimeout(filterTimer);
    menuQuery = featuredSearch.value.trim();
    syncMenuFilters();
    loadMenu(1);
  }
  $('categoryApply').onclick = () => {
    applied = new Set(pending);
    picker.close();
    refreshFeatured();
  };
  $('menuReset').onclick = () => {
    applied.clear();
    featuredSearch.value = '';
    refreshFeatured();
  };
  featuredSearch.oninput = () => {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(refreshFeatured, 200);
  };

  async function loadMenu(page) {
    const request = ++menuRequest;
    const params = new URLSearchParams({menu: '1', page, category: [...applied].join(','), q: menuQuery});
    moreMenu.disconnect();
    delete menuEnd.dataset.next;
    if (page === 1) {
      tiles.replaceChildren();
      tiles.scrollTop = 0;
    }
    menuEnd.textContent = 'Loading menu…';
    tiles.append(menuEnd);
    try {
      const response = await fetch(cfg.urls.search + '?' + params, {cache:'no-store'});
      const data = await response.json();
      if (request !== menuRequest) return;
      if (!response.ok) throw Error();
      menuEnd.remove();
      if (page === 1) {
        categories = data.categories || [];
        syncMenuFilters();
        if (!data.results.length) {
          tiles.innerHTML = applied.size || menuQuery ? '<p>No matching featured items. Try another search or reset filters.</p>' :
            '<p>Choose “Featured on POS menu” when adding or editing products in Catalog.</p>';
        }
      }
      if (data.page !== page) return;
      for (const item of data.results) {
        const tile = document.createElement('button');
        tile.type = 'button';
        tile.className = 'menu-item';
        tile.disabled = !item.made_to_order && Number(item.available) <= 0;
        const picture = item.image ? '<img alt="" loading="lazy" src="' + esc(item.image) + '">' :
          '<span class="menu-placeholder"><i class="fa-solid fa-mug-hot fs-3"></i></span>';
        tile.innerHTML = picture + '<span class="d-block small mt-1">' + esc(item.name) +
          '</span><strong>' + (tile.disabled ? 'Sold out' : esc(money(unitPrice(normalise(item, 1)))) + (item.measure_mode ? ' / ' + esc(item.unit) : '')) + '</strong>';
        tile.onclick = () => { if (!busy && activeTerminal && !shiftBlocked()) addItem(item); };
        if (item.has_recipe) watchServings(tile, item, tile, item.menu_groups?.length ? 'options' : 'base');
        tiles.append(tile);
      }
      if (data.more && data.results.length) {
        menuEnd.textContent = '';
        menuEnd.dataset.next = page + 1;
        tiles.append(menuEnd);
        moreMenu.observe(menuEnd);
      }
    } catch {
      if (request !== menuRequest) return;
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'btn btn-outline-primary';
      retry.dataset.keepLabel = '';
      retry.textContent = 'Retry loading products';
      retry.onclick = () => loadMenu(page);
      menuEnd.replaceChildren(retry);
      tiles.append(menuEnd);
    }
  }
  function toggleMenu(on) {
    $('touchMenu').hidden = !on;
    syncSalePanel();
    $('menuToggle').setAttribute('aria-pressed', String(on));
    if (on) loadMenu(1);
    else {
      menuRequest++;
      moreMenu.disconnect();
    }
    try { localStorage.setItem(menuPref, on ? '1' : '0'); } catch {}
  }
  $('menuToggle').onclick = () => toggleMenu($('touchMenu').hidden);

  $('priceType').addEventListener('change', () => { if (!$('touchMenu').hidden) loadMenu(1); });
  try { if (localStorage.getItem(menuPref) === '1') toggleMenu(true); } catch {}

  let heldRequest = 0, heldPage = 1, heldTimer;
  const heldPanel = $('heldPanel');
  function openHolds(message = '') {
    if (busy) return;
    if (drawer.open) drawer.close();
    $('heldHint').textContent = message || (cart.length || holdId ?
      'Finish or clear the current cart before resuming another sale.' : 'Resume a sale or discard it to release reserved stock.');
    $('heldQuery').value = '';
    heldPanel.showModal();
    listHolds(1);
  }
  async function listHolds(page) {
    const request = ++heldRequest;
    const rows = $('heldRows');
    rows.textContent = 'Loading…';
    const url = new URL(location.pathname, location.origin);
    url.search = new URLSearchParams({panel:'holds', q:$('heldQuery').value, page});
    try {
      const response = await fetch(url, {cache:'no-store'});
      const data = await response.json();
      if (heldRequest !== request) return;
      if (!response.ok) throw Error();
      heldPage = data.page;
      $('heldPrev').disabled = data.page === 1;
      $('heldNext').disabled = !data.more;
      $('heldPage').textContent = data.total + ' held · Page ' + data.page;
      if (!$('heldQuery').value) document.querySelector('#posHeld .badge').textContent = data.total;
      rows.textContent = data.rows.length ? '' : 'No matching held sales.';
      for (const row of data.rows) {
        const line = document.createElement('div');
        line.className = 'd-flex align-items-center gap-2 border-bottom py-2';
        line.innerHTML = '<div class="held-label me-auto"><strong>' + esc(row.label || 'Sale #' + row.id) +
          '</strong><small class="d-block">' + esc(row.date) + ' · ' + row.lines + ' lines</small></div>';
        if (row.resume && !cart.length && !holdId) {
          const link = document.createElement('a');
          link.href = row.resume;
          link.className = 'btn btn-outline-success';
          link.title = 'Resume sale';
          link.setAttribute('aria-label', link.title);
          link.innerHTML = '<i class="fa-solid fa-play"></i>';
          line.append(link);
        }
        if (row.discard && row.id !== holdId) {
          const discard = document.createElement('button');
          discard.className = 'btn btn-outline-danger';
          discard.title = 'Discard sale';
          discard.setAttribute('aria-label', discard.title);
          discard.innerHTML = '<i class="fa-solid fa-trash"></i>';
          discard.onclick = async () => {
            if (!await window.aesConfirm({
              title: 'Discard held sale',
              message: 'Discard ' + (row.label || '#' + row.id) + ' and release its reserved stock?',
              label: 'Discard sale', danger: true, trigger: discard
            })) return;
            discard.disabled = true;
            try {
              const result = await fetch(row.discard, {method:'POST', headers:{Accept:'application/json','X-CSRFToken':cfg.csrf},
                body:new URLSearchParams({hold_version:row.version, workspace_revision:cfg.workspaceRevision})});
              const status = await result.json();
              if (!result.ok || !status.ok) throw Error();
              if (shift?.pending_holds) shift.pending_holds--;
              $('heldQuery').value = '';
              listHolds(1);
            } catch { $('heldHint').textContent = 'Discard was not confirmed. Reopen Held sales to check the cart.'; }
          };
          line.append(discard);
        }
        rows.append(line);
      }
    } catch { if (heldRequest === request) rows.textContent = 'Unable to load held sales. Refresh POS and check your permissions.'; }
  }
  if ($('posHeld') && cfg.workspaceRevision && cfg.canViewHolds) {
    $('posHeld').onclick = e => { e.preventDefault(); openHolds(); };
    $('heldQuery').oninput = () => { clearTimeout(heldTimer); heldTimer = setTimeout(() => listHolds(1), 200); };
    $('heldPrev').onclick = () => listHolds(heldPage - 1);
    $('heldNext').onclick = () => listHolds(heldPage + 1);
  }
  showCustomer(); render();
  setWorkspaceEnabled(false);
  refreshTerminalOptions();
})();
