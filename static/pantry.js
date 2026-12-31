(() => {
  const one = (s, root=document) => root.querySelector(s);
  const all = (s, root=document) => [...root.querySelectorAll(s)];
  const drawer = one('#cart-panel'), inner=one('#bag-inner');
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
  if(!drawer || !drawer.showModal) return;
  let busy=false;
  async function showBag(endpoint='/cart',data=null) {
    if (busy) return;
    busy=true;
    if (!drawer.open) drawer.showModal();
    inner.setAttribute('aria-busy','true');
    inner.inert=true;
    const focusKey=document.activeElement?.getAttribute('aria-label');
    try {
      const response=await fetch(endpoint,{method:data?'POST':'GET',body:data,headers:{'X-Jaadi-Drawer':'yes'}});
      if (!response.ok || new URL(response.url).pathname!=='/cart') throw Error();
      const tpl=document.createElement('template');
      tpl.innerHTML=await response.text();
      const content=one('[data-amount]',tpl.content);
      if(!content) throw Error();
      inner.replaceChildren(content);
      all('[data-count]').forEach(x=>x.textContent=content.dataset.amount);
      const qty=one('.buy input[type=number]');
      if(qty){
        const id=one('.buy [name=variant]').value;
        const already=Number(one('[name="was_'+id+'"]',inner)?.value || 0);

        const left=Number(qty.dataset.limit)-already;
        qty.max=String(Math.max(1,left));qty.value='1';
        const submit=one('.buy button');
        qty.disabled=submit.disabled=left<=0;
        if(one('#pack-limit')) one('#pack-limit').hidden=left>0;
        submit.lastChild.textContent=left<=0?' At cart limit':' Add to cart';
      }
    } catch {
      inner.innerHTML='<p role="alert">The cart could not be confirmed. Check your cart and pack availability before trying again.</p><a class="under" href="/cart">Review cart</a>';
    } finally {
      busy=false;inner.inert=false;inner.removeAttribute('aria-busy');
      if(drawer.open) (all('button:not(:disabled)',inner).find(b=>b.getAttribute('aria-label')===focusKey && focusKey) || one('[data-close]',drawer)).focus({preventScroll:true});
    }
  }
  document.addEventListener('click',event=>{
    if(event.target.closest('[data-close]') || event.target===drawer && event.clientX<drawer.getBoundingClientRect().left) drawer.close();
    if(event.target.closest('a[data-bag]') && !event.metaKey && !event.ctrlKey && !event.shiftKey) {event.preventDefault();showBag()}
  });
  document.addEventListener('submit',event=>{
    const form=event.target, button=event.submitter;
    if(!form.matches('.quick,.buy,#bag-inner form') || !button || button.value==='checkout') return;
    event.preventDefault();
    if(busy) return;
    const data=new FormData(form);
    data.set(button.name,button.value);
    if(button.dataset.change) {
      const field=one('[name^="qty_"]',button.parentElement);
      data.set(field.name,String(Number(field.value)+Number(button.dataset.change)));
    }
    showBag(form.getAttribute('action'),data);
  });
  window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
})();
