(() => {
  const header = document.querySelector('.store-head');
  const toggle = header.querySelector('details');
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && toggle.open) {
      toggle.open = false;
      toggle.querySelector('summary').focus();
    }
  });
  function closeOutside(event) {
    if (toggle.open && !header.contains(event.target)) toggle.open = false;
  }
  document.addEventListener('click', closeOutside);
  document.addEventListener('focusin', closeOutside);
  window.addEventListener('pageshow', () => { toggle.open = false; });
})();
