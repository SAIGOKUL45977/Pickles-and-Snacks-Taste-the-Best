(() => {
  const form = document.querySelector('#test-pay');
  const pay = document.querySelector('#pay-now');
  const info = document.querySelector('#pay-info');
  if (!pay || !window.Razorpay) return;
  pay.hidden = false;
  info.textContent = '';
  let submitted = false;
  pay.addEventListener('click', () => {
    pay.disabled = true;
    const dismiss = () => {
      if (submitted) return;
      pay.disabled = false;
      info.textContent = 'Checkout closed. Check the payment status if you finished paying.';
    };
    try {
      const checkout = new Razorpay({
        key: pay.dataset.key, order_id: pay.dataset.order,
        amount: Number(pay.dataset.amount), currency: 'INR',
        name: 'Jaadi & Crunch', description: 'Portfolio checkout · Test mode',
        theme: { color: '#163e30' }, modal: { ondismiss: dismiss },
        handler: response => {
          if (submitted) return;
          submitted = true;
          info.textContent = 'Checking payment with Razorpay…';
          const values = { action: 'verify', razorpay_order_id: response.razorpay_order_id,
            razorpay_payment_id: response.razorpay_payment_id, razorpay_signature: response.razorpay_signature };
          for (const [name, value] of Object.entries(values)) {
            const input = document.createElement('input');
            Object.assign(input, { type: 'hidden', name, value });
            form.append(input);
          }
          form.submit();
        }
      });
      checkout.on('payment.failed', () => {
        info.textContent = 'Test payment failed. You can try again or return to your cart.';
      });
      checkout.open();
    } catch {
      dismiss();
      info.textContent = 'Could not open checkout. Check your connection and retry.';
    }
  });
})();
