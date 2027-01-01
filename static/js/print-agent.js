// Local, opt-in pairing. The credential lives only in this tab's memory.
window.printAgent = (() => {
  const el = id => document.getElementById(id);
  const dialog = el('agentPanel'), button = el('agentOpen'), status = el('agentStatus');
  let config = {}, paired = null, candidate = null;
  const width = () => ({roll57:57, roll58:58, roll80:80})[config.receipt_format];
  const connected = () => !!paired && paired.profile === config.profile_id && !!width();

  function drawerSession() {
    return connected() && paired.drawerPin === config.drawer_pin ? paired.session : undefined;
  }

  function update(settings) {
    config = settings;
    if (!connected()) paired = null;
    button.hidden = !config.profile_id || !width();
    button.classList.toggle('btn-success', connected());
    button.classList.toggle('btn-outline-secondary', !connected());
    button.title = connected() ? 'Silent printing · ' + paired.queue : 'Connect Windows Print Agent';
    button.setAttribute('aria-label', button.title);
  }

  async function request(auth, action, data = {}) {
    const response = await fetch('http://127.0.0.1:17853/' + action, {
      method:'POST', credentials:'omit', redirect:'error', cache:'no-store', referrerPolicy:'no-referrer',
      signal:AbortSignal.timeout(8000),
      headers:{'Content-Type':'application/json', Authorization:'Bearer ' + auth.token},
      body:JSON.stringify({...data, profile:auth.profile, width:width()})
    });
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 403) throw Error('Check the pairing code and printer ID.');
      if (response.status === 400) throw Error('Unsupported text or job size. Use browser printing.');
      throw Error('Check the Windows queue and printer.');
    }
    return result;
  }

  function reset() {
    candidate = null;
    el('agentCode').value = '';
    el('agentEnable').disabled = true;
    el('agentTest').disabled = !connected();
    el('agentOff').disabled = !connected();
    status.textContent = connected() ? 'Silent printing enabled for ' + paired.queue : 'Browser printing enabled.';
    if (connected() && config.drawer_pin) {
      status.textContent += drawerSession() ? ' Automatic cash drawer enabled.' : ' Drawer unavailable. Check the agent and pin.';
    }
  }
  button.onclick = () => {
    reset();
    el('agentProfile').textContent = config.printer_label + ' · ID ' + config.profile_id + ' · ' + width() + ' mm';
    el('agentOrigin').textContent = location.origin;
    dialog.showModal();
  };
  dialog.onclose = reset;
  el('agentOff').onclick = () => { paired = null; update(config); reset(); };
  el('agentCheck').onclick = async () => {
    const auth = {token:el('agentCode').value.trim(), profile:config.profile_id};
    reset();
    if (!auth.token) { status.textContent = 'Enter the code from the agent window.'; return; }
    el('agentCheck').disabled = true;
    status.textContent = 'Checking the local agent…';
    try {
      const result = await request(auth, 'status');
      if (!dialog.open || config.profile_id !== auth.profile || result.status !== 'ready') return;
      candidate = {...auth, queue:result.queue, drawerPin:result.drawer_pin, session:result.drawer_session};
      status.textContent = 'Windows queue: ' + result.queue + '. Confirm this is the correct ESC/POS printer.';
      el('agentEnable').disabled = el('agentTest').disabled = false;
    } catch (error) {
      status.textContent = 'Cannot connect. Start the agent and allow local access. ' + error.message;
    } finally { el('agentCheck').disabled = false; }
  };
  el('agentEnable').onclick = () => {
    if (!candidate) return;
    paired = candidate;
    update(config);
    reset();
  };
  el('agentTest').onclick = async () => {
    el('agentTest').disabled = true;
    try {
      const result = await request(candidate || paired, 'test');
      status.textContent = 'Test submitted to ' + result.queue + '. Check the paper.';
    } catch (error) { status.textContent = 'Test not confirmed. ' + error.message; }
    finally { el('agentTest').disabled = !candidate && !connected(); }
  };

  async function send(sale, receipt) {
    if (!connected() || sale.printer?.profile_id !== paired.profile) throw Error('Printer assignment changed.');
    if (!sale.print_job) throw Error('Receipt ID missing.');
    const result = await request(paired, 'receipt', {
      job:sale.print_job, text:receipt.innerText, copies:config.receipt_copies || 1
    });
    if (result.status !== 'queued') throw Error('Print outcome unknown.');
    return result.queue;
  }
  async function pulse(sale) {
    if (!drawerSession() || sale.duplicate || !sale.drawer_ticket || sale.printer?.profile_id !== paired.profile) {
      throw Error('Drawer authorization unavailable.');
    }
    const result = await request(paired, 'drawer', {job:sale.print_job, ticket:sale.drawer_ticket});
    if (result.status !== 'queued') throw Error('Drawer command not confirmed.');
  }
  return {update, connected, send, drawerSession, pulse};
})();
