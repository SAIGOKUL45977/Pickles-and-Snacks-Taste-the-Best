(() => {
  const filters = document.querySelector('#box-options');
  const start = document.querySelector('#start-box');
  const offers = [...document.querySelectorAll('[data-box]')];
  function update() {
    const match = offers.find(item => item.dataset.diet === filters.elements.diet.value &&
      item.dataset.code === filters.elements.frequency.value);
    offers.forEach(item => item.hidden = item !== match);
    document.querySelector('#no-box').hidden = Boolean(match);
    if (!start) return;
    start.hidden = !match;
    start.elements.plan.value = match ? match.dataset.box + ':' + match.dataset.price : '';
    start.querySelector('button').disabled = !match;
    if (match) {
      document.querySelector('#box-recap').textContent =
        match.querySelector('h2').textContent + ' · ' + match.dataset.diet + ' · ' +
        match.querySelector('strong').textContent + ' per box';
    }
  }
  filters.addEventListener('change',update);
  filters.addEventListener('submit',event => {event.preventDefault();update();});
  window.addEventListener('pageshow',update);
  update();
  document.querySelector('#show-box').hidden = true;
})();
