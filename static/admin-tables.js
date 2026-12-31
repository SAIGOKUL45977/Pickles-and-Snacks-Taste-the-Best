(() => {
  for (const button of document.querySelectorAll('.expand')) {
    const info=document.getElementById(button.getAttribute('aria-controls'));
    function show(open) {
      info.hidden=!open;
      button.setAttribute('aria-expanded',String(open));
    }
    show(false);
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
