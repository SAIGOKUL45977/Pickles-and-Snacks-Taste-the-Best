(() => {
  const area=document.querySelector('#content');
  const basket=()=>area.querySelector('#basket');
  const inputs=()=>[...area.querySelectorAll('#basket input[type=number]')];
  const dirty=()=>inputs().some(i=>i.value!==i.defaultValue);
  let timer, busy=false, revision=0;
  function note(message) {
    const el=area.querySelector('#quantity-note');
    el.hidden=false;
    el.textContent=message;
  }
  function limits() {
    inputs().forEach(i=>{
      i.previousElementSibling.disabled=Number(i.value)<=1;
      i.nextElementSibling.disabled=Number(i.value)>=Number(i.max);
    });
  }
  function setup(){
    if(!basket()) return;
    basket().querySelectorAll('[data-step]').forEach(b=>b.hidden=false);
    basket().querySelector('button[value=save]:not([hidden])').hidden=true;
    limits();
  }
  function schedule(){
    revision++;
    clearTimeout(timer);
    limits();
    const changed=dirty()||busy;
    basket().querySelectorAll('[data-saved]').forEach(el=>el.hidden=changed);
    const bad=inputs().find(i=>!i.validity.valid);
    if(bad) return note('Enter a whole quantity from 1 to '+bad.max+'.');
    if(!changed) { area.querySelector('#quantity-note').hidden=true; return; }
    note('Updating cart…');
    if(!busy) timer=setTimeout(()=>save('save'),350);
  }
  async function save(action){
    clearTimeout(timer);
    const form=basket(), version=revision;
    if(!form || busy) return;
    const data=new FormData(form);
    data.set('action',action);
    busy=true;
    form.querySelectorAll('button[name=action]').forEach(b=>b.disabled=true);
    form.setAttribute('aria-busy','true');
    note('Updating cart…');
    try {
      const response=await fetch(form.getAttribute('action'),{method:'POST',body:data});
      if(!response.ok || new URL(response.url).pathname!=='/cart') throw Error();
      const doc=new DOMParser().parseFromString(await response.text(),'text/html');
      const fresh=doc.querySelector('#content'), count=doc.querySelector('[data-count]');
      if(!fresh || !count) throw Error();
      document.querySelectorAll('[data-count]').forEach(b=>b.textContent=count.textContent);
      const focused=document.activeElement;
      const key=focused.name || focused.getAttribute('aria-label');
      const alert=fresh.querySelector('[role=alert]');
      // Keep any edits made during this request, but use the new server snapshot
      // for was_ fields. Never replay edits after a conflict or validation error.
      if(!alert && version!==revision){
        for(const i of inputs()){
          const field=fresh.querySelector('[name="'+i.name+'"]');
          if(field && data.get(i.name)!==i.value) field.value=i.value;
        }
      }
      area.replaceChildren(...fresh.childNodes);
      setup();
      if(alert) { alert.focus(); return; }
      if(key) [...area.querySelectorAll('input[type=number],button[data-step]')].find(
        el=>el.name===key || el.getAttribute('aria-label')===key)?.focus({preventScroll:true});
      if(!basket()) area.querySelector('h1').scrollIntoView({block:'center'});
      else if(version!==revision) {
        busy=false;
        schedule();
      }
    } catch {
      note('Could not confirm changes. Reload the cart to check your quantities.');
      form.querySelector('.cart-total button[value=save]')?.removeAttribute('hidden');
    } finally {
      busy=false;
      form.removeAttribute('aria-busy');
      form.querySelectorAll('button[name=action]').forEach(b=>b.disabled=false);
    }
  }
  area.addEventListener('input',event=>{
    if(event.target.matches('#basket input[type=number]')) schedule();
  });
  area.addEventListener('click',event=>{
    const button=event.target.closest('[data-step]');
    if(!button) return;
    const field=button.parentElement.querySelector('input');
    if(Number(button.dataset.step)>0) field.stepUp(); else field.stepDown();
    schedule();
  });
  area.addEventListener('submit',event=>{
    if(event.target!==basket()) return;
    clearTimeout(timer);
    const action=event.submitter?.value || 'save';
    if(action==='checkout' && !busy) return; // Server validates even unflushed edits.
    event.preventDefault();
    if(!busy) save(action);
  });
  setup();
  if(dirty()) schedule();
})();
