(() => {
  'use strict';
  const MAX = 1000000000; // quantity in thousandths; service max = 1,000,000 selling units
  const swatches = {black:'#161616',white:'#fff',red:'#dc2626',blue:'#2563eb',green:'#15803d',
    yellow:'#facc15',orange:'#f97316',pink:'#ec4899',purple:'#9333ea',brown:'#92400e',
    beige:'#d8c6a3',gray:'#808080',grey:'#808080',navy:'#172554',cream:'#fff6dc'};
  const scaled = value => {
    if (!/^[0-9]{1,7}(?:\.[0-9]{1,3})?$/.test(value)) return null;
    const [whole, fraction = ''] = value.split('.');
    const n = Number(whole) * 1000 + Number(fraction.padEnd(3, '0'));
    return n > 0 && n <= MAX ? n : null;
  };
  const cents = value => {
    if (!/^[0-9]+(?:\.[0-9]{1,2})?$/.test(value)) return null;
    const [whole, fraction = ''] = value.split('.');
    return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'));
  };
  const money = (symbol, amount) => symbol + (amount / 100n).toLocaleString('en-PH') + '.' + String(amount % 100n).padStart(2, '0');
  const subtotal = (price, quantity) => {
    const value = price * BigInt(quantity);
    const whole = value / 1000n;
    const rem = value % 1000n;
    // Match the server's Decimal.quantize rounding, including exact half cents.
    return whole + (rem > 500n || (rem === 500n && whole % 2n === 1n) ? 1n : 0n);
  };
  function init(root) {
    if (!root || root.dataset.initialized) return;
    root.dataset.initialized = '1';
    const form = root.querySelector('[data-picker-form]');
    const select = form.querySelector('[data-picker-variant]');
    const variants = Array.from(select.options);
    if (!variants.length) return;
    const wrap = form.querySelector('[data-picker-variant-wrap]');
    const attributePanel = form.querySelector('[data-picker-attributes]');
    const sizeGroup = form.querySelector('[data-picker-size]');
    const colorGroup = form.querySelector('[data-picker-color]');
    const photo = root.querySelector('[data-picker-photo]');
    const videoDetails = root.querySelector('[data-product-video]');
    if (videoDetails) {
      const video = videoDetails.querySelector('video');
      const message = videoDetails.querySelector('[data-video-error]');
      videoDetails.addEventListener('toggle', () => {
        photo.parentElement.hidden = videoDetails.open;
        if (!videoDetails.open) video.pause();
      });
      video.addEventListener('error', () => { message.hidden = false; });
    }
    const priceText = root.querySelector('[data-picker-price]');
    const priceLabel = root.querySelector('[data-picker-price-label]');
    const retail = root.querySelector('[data-picker-retail]');
    const quantity = form.elements.quantity;
    const minus = form.querySelector('[data-picker-minus]');
    const plus = form.querySelector('[data-picker-plus]');
    const total = form.querySelector('[data-picker-subtotal]');
    const unit = form.querySelector('[data-picker-unit]');
    const button = form.querySelector('button[type=submit]');
    const feedback = form.querySelector('[data-cart-status]');
    const addLabel = button?.querySelector('[data-add-label]');
    const addIcon = button?.querySelector('[data-add-icon]');
    const addSpinner = button?.querySelector('[data-add-spinner]');
    const setAddState = (state) => {
      if (!addLabel) return;
      addLabel.textContent = state === 'pending' ? 'Adding to cart…' : state === 'success' ? 'Added to cart' : 'Add to cart';
      addSpinner.hidden = state !== 'pending';
      addIcon.hidden = state === 'pending';
      addIcon.className = state === 'success' ? 'fa-solid fa-check' : 'fa-solid fa-cart-plus';
      form.setAttribute('aria-busy', state === 'pending' ? 'true' : 'false');
    };
    const menuPanel = form.querySelector('[data-picker-menu]');
    const menuGroups = Array.from(form.querySelectorAll('[data-menu-group]'));
    const menuChoices = Array.from(form.querySelectorAll('[data-menu-choice]'));
    const menuFeedback = form.querySelector('[data-menu-feedback]');
    function menuState() {
      const complete = menuGroups.every(group => group.dataset.mode !== 'one' || !!group.querySelector('input:checked'));
      const extra = menuChoices.filter(input => input.checked).reduce((sum, input) => sum + (cents(input.dataset.extra) ?? 0n), 0n);
      return {complete, extra};
    }
    const currency = root.dataset.currency;
    const getValues = key => Array.from(new Set(variants.map(v => v.dataset[key])));
    const sizeValues = getValues('size'), colorValues = getValues('color');
    const hasSize = sizeValues.some(Boolean), hasColor = colorValues.some(Boolean);
    let size = variants[0].dataset.size, color = variants[0].dataset.color;
    let pending = false, uncertain = false;
    const availability = root.querySelector('[data-picker-availability]');
    let limit = null, availabilitySequence = 0, availabilityPending = false;
    async function checkAvailability() {
      if (!quantity || !availability) return;
      const seq = ++availabilitySequence;
      const data = select.selectedOptions[0].dataset;
      const quote = !data.price;
      if (!menuState().complete) {
        limit = 0; availabilityPending = false;
        availability.textContent = 'Choose options to check serving capacity.';
        refreshQuantity(); return;
      }
      const initial = data.available === '0' ? 0 : scaled(data.available || '');
      limit = quote ? MAX : initial;
      if (!window.fetch) {
        availability.textContent = quote ? 'Price on request · seller confirms capacity' : limit === null ? 'Capacity checked when added' : (limit / 1000).toLocaleString('en-PH') + ' ' + data.unit + ' available';
        if (limit === null) limit = MAX;
        refreshQuantity(); return;
      }
      availabilityPending = true;
      availability.textContent = 'Checking available quantity…';
      refreshQuantity();
      try {
        const url = new URL(root.dataset.availabilityUrl, location.href);
        url.searchParams.set('listing', select.value);
        if (menuPanel) {
          url.searchParams.set('menu_revision', form.elements.menu_revision.value);
          menuChoices.filter(input => input.checked).forEach(input => url.searchParams.append('menu_choice', input.value));
        }
        const response = await fetch(url, {credentials:'same-origin', cache:'no-store'});
        const result = await response.json();
        if (seq !== availabilitySequence) return;
        const available = result.available === '0' ? 0 : scaled(result.available || '');
        if (!response.ok || available === null) throw Error('Unable to check availability.');
        limit = result.quote ? MAX : available;
        availability.textContent = available === 0 ? (result.quote ? 'Out of stock · quotation for future supply available' : 'Out of stock')
          : (available / 1000).toLocaleString('en-PH') + ' ' + data.unit + ' available to add';
        if (!result.quote && limit > 0 && (scaled(quantity.value) || 0) > limit) quantity.value = String(limit / 1000);
      } catch (err) {
        if (seq !== availabilitySequence) return;
        limit = null;
        availability.textContent = 'Availability unavailable. Change your options or reopen the product.';
      } finally {
        if (seq === availabilitySequence) { availabilityPending = false; refreshQuantity(); }
      }
    }

    const chipGroup = (group, values, key) => {
      group.hidden = !values.some(Boolean);
      if (group.hidden) return;
      const buttons = group.querySelector('.product-option-buttons');
      for (const value of values) {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'product-option-chip';
        chip.dataset.optionValue = value;
        chip.dataset.optionKey = key;
        chip.setAttribute('aria-pressed', 'false');
        if (key === 'color' && Object.hasOwn(swatches, value.trim().toLowerCase())) {
          const sample = document.createElement('span');
          sample.className = 'product-color-swatch';
          sample.style.backgroundColor = swatches[value.trim().toLowerCase()];
          sample.setAttribute('aria-hidden', 'true');
          chip.append(sample);
        }
        chip.append(document.createTextNode(value || 'Not specified'));
        buttons.append(chip);
      }
    };
    chipGroup(sizeGroup, sizeValues, 'size');
    chipGroup(colorGroup, colorValues, 'color');
    attributePanel.hidden = !(hasSize || hasColor);
    function matches(v) { return (!hasSize || v.dataset.size === size) && (!hasColor || v.dataset.color === color); }
    function syncChips() {
      for (const chip of root.querySelectorAll('[data-option-key]')) {
        const isSize = chip.dataset.optionKey === 'size';
        const value = chip.dataset.optionValue;
        const selected = value === (isSize ? size : color);
        chip.setAttribute('aria-pressed', selected ? 'true' : 'false');
        // Sizes can always be changed; colors only reflect actual options for that size.
        chip.disabled = pending || (!isSize && !variants.some(v => (!hasSize || v.dataset.size === size) && v.dataset.color === value));
      }
    }
    function refreshQuantity() {
      const data = select.selectedOptions[0].dataset;
      const config = menuState();
      const base = cents(data.price), regular = cents(data.retail);
      const price = base === null ? null : base + config.extra;
      priceText.textContent = price === null ? 'Price on request' : money(currency, price);
      priceLabel.textContent = (price === null ? '' : (config.complete ? data.priceLabel : 'Base price + selected options') + ' · ') + 'Per ' + data.unit;
      retail.hidden = !data.trade || regular === null;
      retail.textContent = retail.hidden ? '' : 'Retail ' + money(currency, regular + config.extra);
      if (menuFeedback) {
        menuFeedback.hidden = config.complete;
        menuFeedback.textContent = 'Choose all required options.';
      }
      if (!quantity) return;
      const value = scaled(quantity.value);
      const step = data.step === '1' ? 1000 : 1;
      const capacity = limit === null ? 0 : limit;
      quantity.max = String(capacity / 1000);
      const valid = value !== null && value >= step && value % step === 0 && value <= capacity;
      total.textContent = !valid || !config.complete ? '—' : price === null ? 'To be quoted' : money(currency, subtotal(price, value));
      minus.disabled = pending || !valid || value - 1000 < step;
      plus.disabled = pending || availabilityPending || !valid || value + 1000 > capacity;
      button.disabled = pending || uncertain || availabilityPending || !valid || !config.complete;
    }
    function refresh() {
      const selected = select.selectedOptions[0];
      const data = selected.dataset;
      const image = data.photo;
      photo.hidden = !image;
      photo.parentElement.classList.toggle('has-photo', !!image);
      if (image && photo.getAttribute('src') !== image) photo.src = image;
      if (image && photo.complete && !photo.naturalWidth) {
        photo.hidden = true;
        photo.parentElement.classList.remove('has-photo');
      }
      if (quantity) {
        quantity.min = quantity.step = data.step;
        if (unit) unit.textContent = '(' + data.unit + ')';
      }
      syncChips();
      checkAvailability();
    }
    function filter() {
      const matching = variants.filter(matches);
      for (const option of variants) {
        option.hidden = !matching.includes(option);
        option.disabled = option.hidden;
      }
      if (!matching.includes(select.selectedOptions[0])) select.value = matching[0].value;
      wrap.hidden = !!menuPanel || matching.length <= 1 && (hasSize || hasColor || variants.length === 1 && variants[0].dataset.name.toLowerCase() === 'standard');
      refresh();
    }
    root.addEventListener('click', event => {
      const chip = event.target.closest('[data-option-key]');
      if (!chip || chip.disabled || pending) return;
      if (chip.dataset.optionKey === 'size') {
        size = chip.dataset.optionValue;
        if (!variants.some(v => v.dataset.size === size && v.dataset.color === color)) {
          color = variants.find(v => v.dataset.size === size).dataset.color;
        }
      } else color = chip.dataset.optionValue;
      if (feedback && !uncertain) feedback.textContent = '';
      filter();
    });
    select.addEventListener('change', () => {
      const variant = select.selectedOptions[0];
      size = variant.dataset.size; color = variant.dataset.color;
      if (feedback && !uncertain) feedback.textContent = '';
      filter();
    });
    menuChoices.forEach(input => input.addEventListener('change', () => {
      if (feedback && !uncertain) feedback.textContent = '';
      checkAvailability();
    }));
    photo.addEventListener('error', () => { photo.hidden = true; photo.parentElement.classList.remove('has-photo'); });
    if (quantity) {
      quantity.addEventListener('input', refreshQuantity);
      const stepBy = n => {
        const value = scaled(quantity.value);
        if (value === null) return;
        const next = value + n * 1000;
        const min = select.selectedOptions[0].dataset.step === '1' ? 1000 : 1;
        if (next < min || limit === null || next > limit) return;
        quantity.value = String(next / 1000);
        refreshQuantity();
      };
      minus.addEventListener('click', () => stepBy(-1));
      plus.addEventListener('click', () => stepBy(1));
      if (window.fetch) form.addEventListener('submit', async event => {
        event.preventDefault();
        if (pending || uncertain || button.disabled) return;
        const data = new FormData(form);
        const requested = data.get('quantity');
        pending = true;
        root.dataset.pending = '1';
        select.disabled = quantity.disabled = true;
        menuChoices.forEach(input => input.disabled = true);
        refreshQuantity(); syncChips();
        feedback.textContent = 'Adding to cart…';
        setAddState('pending');
        let success = false;
        try {
          const response = await fetch(form.action, {
            method:'POST', body:data, credentials:'same-origin', headers:{Accept:'application/json'}, cache:'no-store'
          });
          if (!response.headers.get('content-type')?.includes('application/json')) {
            uncertain = true;
            throw new Error('Check your cart before retrying.');
          }
          const result = await response.json();
          if (!response.ok) {
            if (response.status >= 500) uncertain = true;
            throw new Error(result.error || 'Item unavailable.');
          }
          if (!Number.isInteger(result.count)) { uncertain = true; throw new Error('Check your cart before retrying.'); }
          const cartCount = document.getElementById('catalog-cart-count');
          if (cartCount) cartCount.textContent = result.count;
          success = true;
          setAddState('success');
          feedback.textContent = requested + ' added to cart.';
        } catch (error) {
          if (error instanceof TypeError || error instanceof SyntaxError) uncertain = true;
          feedback.textContent = uncertain ? 'The cart may have changed. Check your cart before retrying.' : error.message;
        } finally {
          const unlock = () => {
            pending = false;
            delete root.dataset.pending;
            select.disabled = quantity.disabled = false;
            menuChoices.forEach(input => input.disabled = false);
            setAddState('idle');
            syncChips(); checkAvailability();
          };
          if (success) {
            // Keep all add controls locked during confirmation; close only after a verified response.
            window.setTimeout(() => {
              if (!root.isConnected) return;
              const dialog = root.closest('dialog');
              if (dialog?.open) {
                delete root.dataset.pending;
                dialog.close();
              } else {
                unlock();
              }
            }, 1200);
          } else {
            unlock();
          }
        }
      });
    }
    filter();
  }
  window.initializeCustomerProduct = init;
  document.querySelectorAll('[data-product-picker]').forEach(init);
})();
