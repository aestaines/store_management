// The box stays visible until a photo loads, including on slow connections.
document.querySelectorAll('img[data-product-thumbnail]').forEach(image => {
  function showPhoto() {
    image.previousElementSibling.hidden = true;
    image.classList.remove('opacity-0');
  }
  function tryAlternate() {
    const fallback = image.dataset.fallbackSrc;
    if (fallback) {
      delete image.dataset.fallbackSrc;
      image.src = fallback;
    } else {
      image.remove();
    }
  }
  image.addEventListener('load', showPhoto);
  image.addEventListener('error', tryAlternate);
  if (image.complete) {
    if (image.naturalWidth) showPhoto();
    else tryAlternate();
  }
});
