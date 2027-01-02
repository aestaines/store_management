(() => {
  'use strict';
  const items = document.getElementById('cart-items');
  const summary = document.getElementById('cart-summary');
  const form = document.getElementById('cart-request-form');
  const feedback = document.getElementById('cart-feedback');
  const status = document.getElementById('cart-checkout-status');
  const readiness = document.getElementById('cart-readiness');
  const actionMessage = document.getElementById('cart-action-message');
  const keepForm = document.getElementById('cart-keep-orderable');
  const layout = form?.closest('.cart-layout');
  if (!items || !summary || !form || !feedback || !status || !readiness || !actionMessage || !keepForm || !layout) return;
  const kind = form.elements.kind;
  const method = form.elements.method;
  const address = form.elements.address;
  const addressField = document.getElementById('cart-address-field');
  const send = document.getElementById('cart-send');
  const agree = form.elements.agree_price;
  const agreement = document.getElementById('cart-agreement');
  const requestedDate = form.elements.requested_date;
  const contact = form.elements.contact;
  const payment = document.getElementById('cart-payment');
  const paymentEmpty = document.getElementById('cart-payment-empty');
  const paymentOptions = Array.from(payment.querySelectorAll('[data-payment-fulfillment]'));
  function syncPayment(isOrder) {
    payment.hidden = !isOrder;
    const available = [];
    paymentOptions.forEach(option => {
      const input = option.querySelector('input');
      const enabled = isOrder && (!option.dataset.paymentFulfillment || option.dataset.paymentFulfillment === method.value);
      option.hidden = !enabled;
      input.disabled = !enabled;
      input.required = enabled;
      if (enabled) available.push(input);
      else input.checked = false;
    });
    if (available.length && !available.some(input => input.checked)) available[0].checked = true;
    paymentEmpty.hidden = !isOrder || available.length > 0;
    return available.some(input => input.checked);
  }
  let pending = false;
  let uncertain = false;

  function syncKind() {
    document.querySelectorAll('[data-cart-kind]').forEach(element => {
      element.hidden = element.dataset.cartKind !== kind.value;
    });
    const block = summary.querySelector('[data-cart-kind="' + (kind.value === 'order' ? 'order' : 'rfq') + '"]');
    const isOrder = kind.value === 'order';
    agreement.hidden = !isOrder;
    agree.required = isOrder;
    agree.disabled = !isOrder;
    const hasPayment = syncPayment(isOrder);
    const cartBlocked = !block || block.dataset.cartBlocked === 'true';
    const missing = [];
    if (!contact.value.trim() || !contact.validity.valid) missing.push('enter your contact details');
    if (method.value === 'delivery' && (!address.value.trim() || !address.validity.valid)) missing.push('enter your delivery address');
    if ((method.value === 'delivery' && !requestedDate.value) || !requestedDate.validity.valid) missing.push('choose a valid fulfillment date');
    if (isOrder && !hasPayment) missing.push('select an available payment method');
    if (isOrder && !agree.checked) missing.push('agree to the displayed prices and quantities');
    send.disabled = pending || uncertain || cartBlocked || missing.length > 0;
    readiness.textContent = pending ? 'Updating cart…' :
      uncertain ? 'Refresh the cart before placing your request.' :
      cartBlocked ? 'Resolve the selected product issues above to continue.' :
      missing.length ? 'To continue, ' + missing.join('; ') + '.' :
      (isOrder ? 'Ready to place your order.' : 'Ready to request a quotation.');
    send.innerHTML = '<i class="fa-solid fa-paper-plane me-1" aria-hidden="true"></i> ' +
      (kind.value === 'order' ? 'Place order' : 'Request quotation');
  }
  function syncMethod() {
    if (!addressField || !address || !method) return;
    addressField.hidden = method.value !== 'delivery';
    address.required = method.value === 'delivery';
    requestedDate.required = method.value === 'delivery';
  }
  function showMessage(message, error = false) {
    feedback.classList.toggle('is-error', error);
    feedback.textContent = message;
    actionMessage.hidden = !error;
    actionMessage.textContent = error ? message : '';
    actionMessage.classList.toggle('text-danger', error);
  }
  const showPlaceholder = img => { img.hidden = true; };
  items.addEventListener('error', event => {
    if (event.target.tagName === 'IMG') showPlaceholder(event.target);
  }, true);
  const checkImages = () => items.querySelectorAll('img').forEach(img => {
    if (img.complete && !img.naturalWidth) showPlaceholder(img);
  });
  kind.addEventListener('change', () => { agree.checked = false; syncKind(); });
  agree.addEventListener('change', syncKind);
  method.addEventListener('change', () => { syncMethod(); syncKind(); });
  payment.addEventListener('change', syncKind);
  form.addEventListener('input', syncKind);
  status.addEventListener('click', event => {
    if (!event.target.closest('[data-cart-quote]')) return;
    kind.value = 'rfq';
    agree.checked = false;
    syncKind();
  });
  syncMethod();
  syncKind();
  checkImages();
  if (!window.fetch) return;

  // All updates use the server's revision, authorization, quantity and price rules.
  layout.addEventListener('submit', async event => {
    const target = event.target;
    if (!target.matches('[data-cart-mutation]')) return;
    event.preventDefault();
    if (pending || uncertain) return;
    const data = new FormData(target);
    const button = event.submitter;
    if (button?.name) data.set(button.name, button.value);
    else if (target.hasAttribute('data-cart-quantity')) data.set('operation', 'set');
    const focusKey = button?.dataset.cartFocus;
    pending = true;
    syncKind();
    showMessage('Updating cart…');
    // Disable only previously enabled mutation controls; preserve min/max disabled buttons.
    const controls = Array.from(layout.querySelectorAll('#cart-items button:not(:disabled), #cart-items input[type="number"]:not(:disabled), #cart-checkout-status button:not(:disabled)'));
    controls.forEach(control => { control.disabled = true; });
    try {
      const response = await fetch(target.action, {
        method:'POST', body:data, credentials:'same-origin',
        headers:{Accept:'application/json','X-Cart-View':'1'}, cache:'no-store'
      });
      if (!response.headers.get('content-type')?.includes('application/json')) {
        uncertain = true;
        throw new Error('The cart may have changed. Refresh before continuing.');
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Unable to update the cart. Refresh and try again.');
      if (result.empty) { uncertain = true; location.reload(); return; }
      if (typeof result.revision !== 'string' || typeof result.items_html !== 'string' ||
          typeof result.summary_html !== 'string' || typeof result.status_html !== 'string' || typeof result.price_token !== 'string') {
        uncertain = true;
        throw new Error('The cart may have changed. Refresh before continuing.');
      }
      // These are escaped server-rendered fragments containing only the current buyer's cart.
      items.innerHTML = result.items_html;
      summary.innerHTML = result.summary_html;
      status.innerHTML = result.status_html;
      keepForm.elements.revision.value = result.revision;
      form.elements.revision.value = result.revision;
      form.elements.price_token.value = result.price_token;
      agree.checked = false;
      document.getElementById('cart-retry-error')?.setAttribute('hidden', '');
      checkImages();
      showMessage('Cart updated.');
      if (focusKey) {
        const focus = Array.from(layout.querySelectorAll('[data-cart-focus]'))
          .find(element => element.dataset.cartFocus === focusKey && !element.disabled);
        focus?.focus({preventScroll:true});
      }
    } catch (error) {
      // A lost response may have committed a mutation. Do not silently retry.
      if (error instanceof TypeError) uncertain = true;
      showMessage(uncertain ? 'The cart may have changed. Refresh before continuing.' : error.message, true);
    } finally {
      pending = false;
      controls.forEach(control => { if (control.isConnected) control.disabled = uncertain; });
      syncKind();
    }
  });
  form.addEventListener('submit', event => {
    if (pending || uncertain || send.disabled) {
      event.preventDefault();
      showMessage(uncertain ? 'Refresh the cart before submitting.' : readiness.textContent, true);
    }
  });
})();
