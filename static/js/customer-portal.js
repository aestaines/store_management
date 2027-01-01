(() => {
  'use strict';
  const placeholder = image => {
    image.hidden = true;
    image.parentElement.classList.remove('buyer-business-photo');
  };
  document.addEventListener('error', event => {
    if (event.target.matches?.('img[data-business-photo]')) placeholder(event.target);
  }, true);
  document.querySelectorAll('img[data-business-photo]').forEach(image => {
    if (image.complete && !image.naturalWidth) placeholder(image);
  });
})();
