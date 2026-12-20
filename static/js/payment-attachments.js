document.querySelectorAll('[data-payment-files]').forEach(root => {
  const find = selector => root.querySelector(selector);
  const upload = find('#attachments'), camera = find('#camera');
  const open = find('[data-open-camera]'), preview = find('[data-preview]');
  const shutter = find('[data-shutter]'), remove = find('[data-remove-photo]');
  const video = find('video'), photo = find('img'), status = find('[data-file-list]');
  let encoding = false;
  function syncSubmit() {
    root.closest('form').querySelector('button:not([type=button])').disabled = open.disabled || encoding;
  }
  function refresh() {
    const files = [...upload.files, ...camera.files];
    const invalid = files.length > 5 || files.some(f => f.size > 5 * 1024 ** 2) ||
      files.reduce((total, file) => total + file.size, 0) > 15 * 1024 ** 2;
    upload.setCustomValidity(invalid ? 'Check the attachment limits above.' : '');
    status.textContent = (invalid ? 'Check the attachment limits. ' : '') + files.map(f => f.name).join(' · ');
    status.classList.toggle('text-danger', invalid);
    if (photo.src) URL.revokeObjectURL(photo.src);
    photo.hidden = remove.hidden = !camera.files.length;
    if (camera.files.length) photo.src = URL.createObjectURL(camera.files[0]);
  }
  function stop() {
    video.srcObject?.getTracks().forEach(track => track.stop());
    video.srcObject = null;
    preview.hidden = true;
    open.disabled = false;
    syncSubmit();
  }
  upload.addEventListener('change', refresh);
  camera.addEventListener('change', refresh);
  remove.onclick = () => { camera.value = ''; refresh(); };
  // Keep native capture on phones and on browsers without a live camera API.
  if (!navigator.mediaDevices?.getUserMedia || !window.DataTransfer || matchMedia('(pointer: coarse)').matches) return;
  camera.hidden = true;
  find('label[for=camera]').hidden = true;
  open.hidden = false;
  open.onclick = async () => {
    open.disabled = true;
    syncSubmit();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: {ideal: 'environment'}}});
      video.srcObject = stream;
      if (document.hidden) { stop(); return; }
      preview.hidden = false;
      shutter.disabled = true;
      video.onloadeddata = () => { shutter.disabled = false; };
    } catch {
      stop();
      status.textContent = 'Camera unavailable. Allow camera access or use Upload files.';
    }
  };
  shutter.onclick = () => {
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 2400 / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = video.videoWidth * scale;
    canvas.height = video.videoHeight * scale;
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    encoding = true;
    stop();
    canvas.toBlob(blob => {
      encoding = false;
      syncSubmit();
      if (!blob) { status.textContent = 'Capture failed. Retake the photo.'; return; }
      const transfer = new DataTransfer();
      transfer.items.add(new File([blob], 'capture.jpg', {type: 'image/jpeg'}));
      camera.files = transfer.files;
      refresh();
    }, 'image/jpeg', 0.9);
  };
  find('[data-close-camera]').onclick = stop;
  window.addEventListener('pagehide', stop);
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
});
