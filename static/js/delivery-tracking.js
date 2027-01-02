(() => {
  'use strict';
  const roots = [...document.querySelectorAll('[data-delivery-tracking]')];
  let currentController = null;
  const mapUrl = point => 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(point.lat + ',' + point.lng);
  const routeUrl = (origin, destination) => 'https://www.google.com/maps/dir/?api=1&origin=' + encodeURIComponent(origin.lat + ',' + origin.lng) +
    '&destination=' + encodeURIComponent(destination.lat + ',' + destination.lng) + '&travelmode=driving';
  for (const root of roots) {
    const status = root.querySelector('[data-tracking-status]');
    const detail = root.querySelector('[data-tracking-detail]');
    const map = root.querySelector('[data-tracking-map]');
    const directions = root.querySelector('[data-tracking-directions]');
    const form = root.querySelector('[data-tracking-form]');
    let key = '', interval = null, busy = false, generation = 0;
    const start = form?.querySelector('[data-tracking-start]');
    const stop = form?.querySelector('[data-tracking-stop]');
    const error = form?.querySelector('[data-tracking-error]');
    const point = p => p && p.lat !== undefined && p.lng !== undefined;
    function render(state) {
      status.textContent = state.active ? 'Sharing live location' : 'Not sharing live location';
      detail.textContent = state.active && state.updated ? 'Last report ' + new Date(state.updated).toLocaleTimeString() + ' · ±' + state.driver.accuracy + ' m' : '';
      map.hidden = !state.active || !point(state.driver);
      if (!map.hidden) map.href = mapUrl(state.driver);
      if (directions) {
        directions.hidden = !state.active || !point(state.driver) || !point(state.destination);
        if (!directions.hidden) directions.href = routeUrl(state.driver, state.destination);
      }
    }
    async function read() {
      if (!root.open || key || document.hidden) return;
      try {
        const response = await fetch(root.dataset.readUrl, {cache:'no-store', credentials:'same-origin'});
        if (response.ok) render(await response.json());
        else render({active:false});
      } catch (_) {
        status.textContent = 'Location unavailable';
        detail.textContent = '';
        map.hidden = true;
        if (directions) directions.hidden = true;
      }
    }
    async function post(operation, position, sessionKey = key, keepalive = false) {
      const data = new FormData(form);
      data.set('operation', operation);
      if (sessionKey) data.set('tracking_key', sessionKey);
      if (position) {
        data.set('latitude', position.coords.latitude.toFixed(6));
        data.set('longitude', position.coords.longitude.toFixed(6));
        data.set('accuracy', String(Math.round(position.coords.accuracy)));
      }
      const response = await fetch(form.action, {method:'POST', body:data, credentials:'same-origin', cache:'no-store', keepalive});
      if (!response.headers.get('content-type')?.includes('application/json')) throw Error('Reopen your delivery before sharing location.');
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Location sharing could not be updated.');
      return result;
    }
    function location() {
      return new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(resolve, reject,
        {enableHighAccuracy:true, maximumAge:0, timeout:15000}));
    }
    function localStop() {
      generation++;
      window.clearInterval(interval);
      interval = null;
      key = '';
      busy = false;
      if (currentController === stopSharing) currentController = null;
      start.disabled = false;
      stop.disabled = true;
      render({active:false});
    }
    async function stopSharing() {
      const oldKey = key;
      localStop();
      if (oldKey) {
        try { await post('track_stop', null, oldKey, true); }
        catch (_) { error.textContent = 'Location sharing stopped on this device. The last report expires within two minutes.'; }
      }
    }
    async function refresh() {
      if (!key || busy || document.hidden) return;
      const run = generation, session = key;
      busy = true;
      try {
        const position = await location();
        if (run !== generation || session !== key || document.hidden) return;
        const state = await post('track_update', position, session);
        if (run === generation) { render(state); error.textContent = ''; }
      } catch (err) {
        if (run === generation) {
          await stopSharing();
          error.textContent = err.message || 'GPS unavailable. Start sharing again when safe.';
        }
      } finally { if (run === generation) busy = false; }
    }
    if (form) {
      start.addEventListener('click', async () => {
        if (!window.isSecureContext || !navigator.geolocation) {
          error.textContent = 'Location sharing requires HTTPS or localhost and device permission.';
          return;
        }
        if (currentController && currentController !== stopSharing) await currentController();
        currentController = stopSharing;
        const run = ++generation;
        start.disabled = true;
        stop.disabled = false;
        error.textContent = 'Waiting for GPS permission and position…';
        try {
          const position = await location();
          if (run !== generation || document.hidden) return;
          const state = await post('track_start', position);
          if (run !== generation || document.hidden) {
            // If the user stopped during the request, close the returned session.
            if (state.tracking_key) await post('track_stop', null, state.tracking_key, true);
            if (run === generation) localStop();
            return;
          }
          key = state.tracking_key;
          render(state);
          error.textContent = 'Sharing while this page remains visible.';
          interval = window.setInterval(refresh, 20000);
        } catch (err) {
          if (run === generation) {
            localStop();
            error.textContent = err.message || 'GPS permission denied or location unavailable.';
          }
        }
      });
      stop.addEventListener('click', () => {
        error.textContent = 'Location sharing stopped.';
        stopSharing();
      });
    }
    root.addEventListener('toggle', () => { if (root.open) read(); });
    window.setInterval(read, 20000);
  }
  // Never intentionally track from a hidden page or after navigation.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && currentController) currentController();
  });
  window.addEventListener('pagehide', () => currentController?.());
})();
