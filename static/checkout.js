// Refresh only the quote. Keep unsaved contact and payment fields in the page.
const orderForm = document.getElementById('checkout');
const summary = document.getElementById('quote');
const message = document.getElementById('quote-error');
let pending = false;
function labelPayment() {
  const place = orderForm.querySelector('#place-order');
  const amount = Number(place.dataset.paise);
  const method = orderForm.elements.namedItem('method');
  const online = method.querySelector('[value=Razorpay]');
  online.disabled = amount < 100 || orderForm.querySelector('.payment-fields').dataset.online !== '1';
  if (online.disabled) method.value = 'COD';
  method.querySelector('[value=COD]').textContent = amount === 0 ? 'No payment required' : 'Cash on delivery';
  orderForm.querySelector('#method-help').hidden = amount < 100;
  place.textContent = method.value === 'Razorpay' ? 'Continue to Razorpay' : 'Place demo order';
}
orderForm.elements.namedItem('method').addEventListener('change',labelPayment);
labelPayment();
orderForm.addEventListener('submit', async event => {
  if (pending) {
    event.preventDefault();
    return;
  }
  const button = event.submitter;
  if (!button || button.name !== 'coupon_action') return;
  event.preventDefault();
  const body = new URLSearchParams({coupon_action: button.value});
  for (const field of ['csrf','ref','coupon']) {
    body.set(field,orderForm.elements.namedItem(field).value);
  }
  pending = true;
  message.textContent = '';
  summary.setAttribute('aria-busy','true');
  orderForm.querySelectorAll('button, input[name=coupon]').forEach(el => el.disabled = true);
  try {
    const response = await fetch('/checkout', {
      method:'POST', body, redirect:'error', headers:{'X-Checkout-Quote':'1'}
    });
    if (!response.ok || response.headers.get('X-Checkout-Quote') !== '1') throw Error();
    const html = await response.text();
    summary.innerHTML = html;
    labelPayment();
    summary.querySelector('[name=coupon]').focus();
  } catch {
    message.textContent = 'Could not refresh the total. Check your cart and reload checkout before ordering.';
    orderForm.querySelector('#place-order').disabled = true;
  } finally {
    pending = false;
    summary.removeAttribute('aria-busy');
    summary.querySelectorAll('button, input[name=coupon]').forEach(el => el.disabled = false);
    orderForm.querySelector('#place-order').disabled = Boolean(message.textContent);
  }
});
