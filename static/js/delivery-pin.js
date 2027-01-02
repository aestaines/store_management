(() => {
  'use strict';
  for (const root of document.querySelectorAll('[data-location-pin]')) {
    if (root.dataset.locationInitialized) continue;
    root.dataset.locationInitialized = '1';
    const latitude = root.querySelector('[data-pin-lat]');
    const longitude = root.querySelector('[data-pin-lng]');
    const button = root.querySelector('[data-pin-capture]');
    const clear = root.querySelector('[data-pin-clear]');
    const feedback = root.querySelector('[data-pin-status]');
    const map = root.querySelector('[data-pin-map]');
    const refresh = () => {
      const lat = Number(latitude.value), lng = Number(longitude.value);
      const valid = latitude.value.trim() && longitude.value.trim() && Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180;
      map.hidden = !valid;
      if (valid) map.href = 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(lat + ',' + lng);
    };
    latitude.addEventListener('input', refresh);
    longitude.addEventListener('input', refresh);
    clear.addEventListener('click', () => {
      latitude.value = longitude.value = '';
      refresh(); feedback.textContent = 'Location pin removed.';
      latitude.dispatchEvent(new Event('input', {bubbles:true}));
    });
    button.addEventListener('click', () => {
      if (!navigator.geolocation || !window.isSecureContext) {
        feedback.textContent = 'Device location requires HTTPS or localhost. Enter coordinates manually instead.';
        return;
      }
      button.disabled = true;
      feedback.textContent = 'Finding your device location…';
      navigator.geolocation.getCurrentPosition(position => {
        latitude.value = position.coords.latitude.toFixed(6);
        longitude.value = position.coords.longitude.toFixed(6);
        refresh();
        feedback.textContent = 'Pin captured (accuracy approximately ' + Math.round(position.coords.accuracy) + ' m). Check the map before saving.';
        button.disabled = false;
        latitude.dispatchEvent(new Event('input', {bubbles:true}));
      }, () => {
        feedback.textContent = 'Location unavailable. You can enter coordinates manually.';
        button.disabled = false;
      }, {enableHighAccuracy:true, maximumAge:0, timeout:20000});
    });
    refresh();
  }
})();
