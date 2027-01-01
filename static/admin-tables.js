(() => {
  for (const button of document.querySelectorAll('.expand')) {
    const info=document.getElementById(button.getAttribute('aria-controls'));
    function show(open) {
      info.hidden=!open;
      button.setAttribute('aria-expanded',String(open));
    }
    const target = () => location.hash === '#' + button.closest('tr').id;
    show(target());
    window.addEventListener('hashchange', () => { if (target()) show(true); });
    button.addEventListener('click',()=>show(info.hidden));
  }
  for (const form of document.querySelectorAll('.order-edit')) {
    form.addEventListener('submit',event=>{
      const next=event.submitter?.value || form.elements.namedItem('target')?.value;
      const id=form.closest('tr').querySelector('.expand').textContent.slice(1);
      if(next==='Cancelled' && !confirm('Cancel '+id+' and return its items to stock?')) event.preventDefault();
      if(next==='refund' && !confirm('Record the refund for '+id+'?')) event.preventDefault();
    });
  }
})();

// Only the presentation changes. Keep one set of status controls and event IDs.
(() => {
  const group = document.getElementById('order-layout');
  if (!group) return;
  const frame = document.querySelector('.list-frame');
  const buttons = group.querySelectorAll('button');
  const key = 'jaadi.orders.layout';
  function display(mode) {
    frame.classList.toggle('compact-orders', mode === 'compact');
    for (const b of buttons) b.setAttribute('aria-pressed', String(b.dataset.layout === mode));
    frame.querySelector('.list-scroll').scrollLeft = 0;
  }
  let initial = matchMedia('(max-width: 740px)').matches ? 'compact' : 'table';
  try { initial = localStorage.getItem(key) || initial; } catch {}
  display(initial === 'compact' ? 'compact' : 'table');
  group.hidden = false;
  for (const b of buttons) b.addEventListener('click', () => {
    display(b.dataset.layout);
    try { localStorage.setItem(key,b.dataset.layout); } catch {}
  });
})();
