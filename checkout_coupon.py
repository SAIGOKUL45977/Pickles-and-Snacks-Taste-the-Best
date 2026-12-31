"""Quote-only submissions never create addresses, payment attempts or orders."""
from uuid import uuid4
from flask import abort, g, make_response, render_template, request, session
from account import delivery_options

def refresh(view):
    f = request.form
    action = f['coupon_action']
    if action not in ('apply','clear') or any(len(f.getlist(k)) != 1 for k in ('coupon_action','coupon','ref')):
        abort(400)
    requested = f['coupon'].strip().upper() if action == 'apply' else ''
    code = requested
    notice = 'Coupon cleared.' if action == 'clear' else 'Coupon applied.'
    try:
        if action == 'apply' and (not requested or len(requested)>32):
            raise PermissionError
        quote = g.store.quote(g.token, code)
    except PermissionError:
        # A rejected replacement must not silently drop an existing discount.
        code = session.get('coupon','')
        try:
            quote = g.store.quote(g.token,code)
        except PermissionError:
            code = ''
            quote = g.store.quote(g.token,code)
        notice = 'Coupon unavailable. ' + (f'{code} is still applied.' if code else 'No discount applied.')
    ref = uuid4()
    session.update(coupon=code, review=(ref,quote))
    values = dict(ref=ref,quote=quote,notice=notice)
    if request.headers.get('X-Checkout-Quote') == '1':
        response = make_response(render_template('checkout_quote.html',**values))
        response.headers['X-Checkout-Quote'] = '1'
        return response
    return view('checkout', **values, **delivery_options())
