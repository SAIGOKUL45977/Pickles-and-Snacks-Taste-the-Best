"""Synchronize the visible basket under the same cart lock as checkout."""
import re
from service import MAX_PER_PACK
from flask import g, request, abort, flash, redirect


def synchronize(form, action):
    cart = g.store._cart(g.token, not g.auth)
    current = dict(g.db.execute(
        'select variant_id,quantity from cart_items where cart_id=%s order by variant_id for update',
        (cart,)))
    expected = {'csrf', 'action'}
    for key in current:
        expected.update((f'qty_{key}', f'was_{key}'))
    if not current or set(form) != expected or any(len(form.getlist(k)) != 1 for k in expected):
        raise ValueError('The basket changed or the form was incomplete. Review the current cart.')
    if action not in ('save','checkout') and action not in {f'remove_{k}' for k in current}:
        abort(400)
    for key, previous in current.items():
        if form[f'was_{key}'] != str(previous):
            raise ValueError('The basket changed elsewhere. Review the current quantities.')
        if action == f'remove_{key}':
            g.db.execute('delete from cart_items where cart_id=%s and variant_id=%s',(cart,key))
            continue
        raw = form[f'qty_{key}']
        if not re.fullmatch('[1-9][0-9]{0,2}',raw) or int(raw)>MAX_PER_PACK:
            raise ValueError(f'Enter a whole quantity from 1 to {MAX_PER_PACK}. No edits were saved.')
        # Allow removal of a sold-out pack even if another line is also sold out.
        if action == 'checkout' or int(raw) != previous:
            g.store._put(cart,key,int(raw))


def review_cart():
    if not g.token:
        return redirect('/cart')
    action = request.form.get('action')
    try:
        with g.db.transaction():
            synchronize(request.form, action)
    except ValueError as error:
        flash(str(error),'validation')
        return redirect('/cart')
    except PermissionError:
        flash('A pack is unavailable or exceeds current stock. No changes were saved. Check the quantities.','validation')
        return redirect('/cart')
    if action == 'checkout':
        return redirect('/checkout' if g.auth else '/login')
    flash('Cart updated.')
    return redirect('/cart')
