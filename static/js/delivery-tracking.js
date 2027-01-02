(() => {
  'use strict';
  const roots = [...document.querySelectorAll('[data-delivery-tracking]')];
  let currentController = null;
  const mapUrl = point => 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(point.lat + ',' + point.lng);
  const routeUrl = (origin, destination) => 'https://www.google.com/maps/dir/?api=1&origin=' + encodeURIComponent(origin.lat + ',' + origin.lng) +
    '&destination=' + encodeURIComponent(destination.lat + ',' + destination.lng) + '&travelmode=driving';
  // Private coordinate preview with an optional, on-demand road tile background.
  // Straight-line guide is not turn-by-turn navigation. Only visible map tiles
  // are requested, never driver coordinates or customer addresses as parameters.
  function liveMap(panel) {
    if (!panel) return () => {};
    const viewport = panel.querySelector('[data-map-viewport]');
    const note = panel.querySelector('[data-map-note]');
    const button = panel.querySelector('[data-map-tiles]');
    const attribution = panel.querySelector('[data-map-attribution]');
    const layer = document.createElement('div');
    const overlay = document.createElement('div');
    for (const node of [layer, overlay]) {
      Object.assign(node.style, {position:'absolute', inset:'0', pointerEvents:'none'});
      viewport.append(node);
    }
    let state = {}, roads = false, tileLayout = '';
    const valid = p => p && p.lat != null && p.lng != null && p.lat !== '' && p.lng !== '' &&
      Number.isFinite(Number(p.lat)) && Number.isFinite(Number(p.lng)) &&
      Math.abs(Number(p.lat)) <= 90 && Math.abs(Number(p.lng)) <= 180;
    const project = (p, zoom) => {
      const size = 256 * 2**zoom, lat = Math.max(-85.051128, Math.min(85.051128, Number(p.lat))) * Math.PI / 180;
      return [(Number(p.lng)+180)/360*size, (1-Math.log(Math.tan(lat)+1/Math.cos(lat))/Math.PI)/2*size];
    };
    function draw() {
      const w = viewport.clientWidth, h = viewport.clientHeight;
      if (!w || !h) return;
      const points = [
        ['Store', state.origin, '#2563eb'],
        ['Customer', state.destination, '#dc2626'],
        ['Driver', state.active ? state.driver : null, '#00855c']
      ].filter(([,p]) => valid(p));
      overlay.replaceChildren();
      if (!points.length) {
        layer.replaceChildren(); tileLayout='';
        note.textContent = 'No location pins available. Set the store and customer pins to view the delivery.';
        return;
      }
      function coordinates(z) {
        const size=256*2**z, center=project(points[0][1],z)[0];
        return points.map(([,p]) => {
          let [x,y]=project(p,z);
          while(x-center > size/2) x-=size;
          while(x-center < -size/2) x+=size;
          return [x,y];
        });
      }
      let z=17, coords, minX, maxX, minY, maxY;
      do {
        coords=coordinates(z);
        minX=Math.min(...coords.map(p=>p[0])); maxX=Math.max(...coords.map(p=>p[0]));
        minY=Math.min(...coords.map(p=>p[1])); maxY=Math.max(...coords.map(p=>p[1]));
        if ((maxX-minX <= Math.max(40,w-100) && maxY-minY <= Math.max(40,h-64)) || z===0) break;
        z--;
      } while(z>=0);
      const left=(minX+maxX-w)/2, top=(minY+maxY-h)/2;
      const positions=coords.map(([x,y])=>[x-left,y-top]);
      const size=2**z, x0=Math.floor(left/256), x1=Math.floor((left+w)/256),
        y0=Math.max(0,Math.floor(top/256)), y1=Math.min(size-1,Math.floor((top+h)/256));
      const template=panel.dataset.tileUrl;
      const useRoads=roads && typeof template==='string' && template.startsWith('https://') &&
        ['{z}','{x}','{y}'].every(token=>template.includes(token));
      const layout = useRoads ? [z,x0,x1,y0,y1].join(':') : '';
      if (layout!==tileLayout) {
        layer.replaceChildren(); tileLayout=layout;
        if(useRoads) for(let y=y0;y<=y1;y++) for(let x=x0;x<=x1;x++){
          const tile=document.createElement('img');
          tile.alt=''; tile.decoding='async'; tile.draggable=false;
          tile.referrerPolicy='origin';
          tile.dataset.x=String(x); tile.dataset.y=String(y);
          Object.assign(tile.style,{position:'absolute',width:'256px',height:'256px'});
          tile.src=template.replace('{z}',String(z)).replace('{x}',String((x%size+size)%size)).replace('{y}',String(y));
          tile.addEventListener('error',()=>{tile.style.visibility='hidden';});
          layer.append(tile);
        }
      }
      for(const tile of layer.children){
        tile.style.left=(Number(tile.dataset.x)*256-left)+'px';
        tile.style.top=(Number(tile.dataset.y)*256-top)+'px';
      }
      if (attribution) attribution.hidden=!useRoads;
      // Connect the two endpoint pins with a dashed geographic guide.
      const origin=points.findIndex(p=>p[0]==='Store'), destination=points.findIndex(p=>p[0]==='Customer');
      if(origin>=0 && destination>=0){
        const [ax,ay]=positions[origin], [bx,by]=positions[destination];
        const line=document.createElement('div');
        Object.assign(line.style,{position:'absolute',left:ax+'px',top:ay+'px',width:Math.hypot(bx-ax,by-ay)+'px',
          borderTop:'2px dashed #536a85',transformOrigin:'left center',transform:'rotate('+Math.atan2(by-ay,bx-ax)+'rad)'});
        overlay.append(line);
      }
      for(let i=0;i<points.length;i++){
        const [label,,color]=points[i], [x,y]=positions[i];
        const marker=document.createElement('div');
        Object.assign(marker.style,{position:'absolute',left:x+'px',top:y+'px',transform:'translate(-50%,-50%)',
          background:color,color:'#fff',border:'2px solid white',borderRadius:'999px',padding:'2px 7px',fontSize:'11px',
          fontWeight:'600',whiteSpace:'nowrap',boxShadow:'0 1px 5px #0005'});
        marker.textContent=label;
        overlay.append(marker);
      }
      note.textContent='Straight-line location guide, not a driving route.' + (!state.active ? ' Driver not sharing live location.' : '') +
        (points.length < (state.active?3:2) ? ' Store or customer pin is missing.' : '');
    }
    button?.addEventListener('click',()=>{
      roads=!roads; button.textContent=roads?'Hide road map':'Show road map'; draw();
    });
    if(typeof ResizeObserver!=='undefined') new ResizeObserver(draw).observe(viewport);
    return next=>{state=next;draw();};
  }
  for (const root of roots) {
    const status = root.querySelector('[data-tracking-status]');
    const detail = root.querySelector('[data-tracking-detail]');
    const map = root.querySelector('[data-tracking-map]');
    const directions = root.querySelector('[data-tracking-directions]');
    const form = root.querySelector('[data-tracking-form]');
    const renderMap = liveMap(root.querySelector('[data-live-map]'));
    let lastState = {};
    let key = '', interval = null, busy = false, generation = 0;
    const start = form?.querySelector('[data-tracking-start]');
    const stop = form?.querySelector('[data-tracking-stop]');
    const error = form?.querySelector('[data-tracking-error]');
    const point = p => p && p.lat !== undefined && p.lng !== undefined;
    function render(state) {
      lastState = {...lastState, ...state};
      const motion = {moving:'Moving', stationary:'No movement detected', unknown:'Movement not yet known'};
      status.textContent = state.active ? 'Live · ' + (motion[state.motion] || motion.unknown) : 'Not sharing live location';
      renderMap({...lastState, active:!!state.active, driver:state.active?state.driver:null});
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
        render({active:false});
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
    if (root.open) read();
  }
  // Never intentionally track from a hidden page or after navigation.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && currentController) currentController();
  });
  window.addEventListener('pagehide', () => currentController?.());
})();
