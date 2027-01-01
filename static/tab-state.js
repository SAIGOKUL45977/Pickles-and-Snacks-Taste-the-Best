// An earlier tab may still show a receipt after another tab signed out or switched roles.
// Never copy account data across tabs or replay a previous POST.
(() => {
  const marker = document.body.dataset.tab;
  if (!marker) return;
  let checking = false;
  async function check() {
    if (checking) return;
    checking = true;
    try {
      const reply = await fetch('/tab-state', {cache:'no-store'});
      if (reply.ok && (await reply.json()).tab !== marker) {
        document.body.replaceChildren();
        location.replace('/');
      }
    } catch { /* A network interruption is not evidence of a role change. */ }
    finally { checking = false; }
  }
  if ('BroadcastChannel' in window) {
    const channel = new BroadcastChannel('jaadi-tabs');
    channel.onmessage = event => { if (event.data !== marker) check(); };
    channel.postMessage(marker);
    window.addEventListener('pagehide', () => channel.close(), {once:true});
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  window.addEventListener('pageshow', event => { if (event.persisted) check(); });
})();
