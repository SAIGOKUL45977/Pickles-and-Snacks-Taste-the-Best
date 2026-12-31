(() => {
  const one = (s, root=document) => root.querySelector(s);
  const all = (s, root=document) => [...root.querySelectorAll(s)];

  const sort=one('#sort'), grid=one('.products');
  if (sort) {
    one('#sort-label').hidden=false;
    const cards = all('.sale',grid);
    function reorder() {
      const price = node => Number(one('option:checked',node)?.dataset.price);
      const compare=(a,b) => {
        if(sort.value==='name') return a.dataset.name.localeCompare(b.dataset.name);
        if(sort.value==='default') return a.dataset.index-b.dataset.index;
        if(isNaN(price(a))||isNaN(price(b))) return Number(isNaN(price(a)))-Number(isNaN(price(b)));
        return (price(a)-price(b))*(sort.value==='desc'?-1:1);
      };
      cards.slice().sort(compare).forEach(card=>grid.append(card));
    }
    function update(select) {
      const opt=select.selectedOptions[0], card=select.closest('.sale');
      one('[data-rate]',card).textContent=opt.dataset.unit;
      const photo=one('img',card);
      photo.src=opt.dataset.image; photo.alt=opt.dataset.alt;
      const link=one('[data-product]',card);
      link.href=link.pathname+'?variant_id='+encodeURIComponent(opt.value);
      one('.ratings',card).href=link.href+'#reviews';
      one('[data-stock-count]',card).textContent=opt.dataset.stock;
      const view=one('.view-pack',card);
      if(view) view.href=link.href;
    }
    for (const select of all('.quick select')) {
      select.addEventListener('change',()=>{update(select); if (['asc','desc'].includes(sort.value)) {
        reorder(); select.focus({preventScroll:true});select.scrollIntoView({block:'nearest'});
      }});
    }
    sort.addEventListener('change',reorder);
    window.addEventListener('pageshow',()=>{all('.quick select').forEach(update);reorder()});
  }
  const enlarge=one('.enlarge');
  if (enlarge) {
    const zoom=one('.zoom'), main=one('img',enlarge);
    const buttons=all('.thumbs button');
    for(const btn of buttons) btn.onclick=()=>{
      const img=one('img',btn);
      main.src=img.src;main.alt=img.alt;
      buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===btn)));
    };
    enlarge.onclick=()=>{
      const img=one('img',zoom);
      img.src=main.src; img.alt=main.alt; zoom.showModal();
    };
    zoom.onclick=()=>zoom.close();
  }
  // Serialize additions, including creation of the first guest session.
  let queue=Promise.resolve(), pending=0;
  async function add(form,data) {
    one('.cart-error',form)?.remove();
    try {
      const response=await fetch('/cart',{method:'POST',body:data,headers:{'X-Jaadi-Cart':'count'}});
      if(!response.ok) throw Error();
      const {count,quantity}=await response.json();
      if(!Number.isInteger(count)) throw Error();
      all('[data-count]').forEach(el=>el.textContent=count);
      one('#bag-status').textContent='Cart quantity '+count;
      const input=one('input[type=number]',form);
      if(input){
        const left=Number(input.dataset.limit)-quantity;
        input.max=String(Math.max(1,left)); input.value='1';
        input.disabled=one('button',form).disabled=left<=0;
        if(left<=0) one('button',form).lastChild.textContent=' At cart limit';
      }
    } catch {
      const error=document.createElement('p');
      error.className='cart-error'; error.setAttribute('role','alert');
      error.textContent='Could not confirm this quantity. Check your cart and available stock.';
      form.append(error);
    } finally { pending--; }
  }
  document.addEventListener('submit',event=>{
    const form=event.target;
    if(!form.matches('.quick,.buy') || !one('[name=mode]',form)) return;
    event.preventDefault();
    const data=new FormData(form);
    data.set('mode','add');
    pending++;
    queue=queue.then(()=>add(form,data));
  });
  document.addEventListener('click',event=>{
    if(pending && event.target.closest('a[data-bag]') && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      queue.then(()=>location.assign('/cart'));
    }
  });
  window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
})();
