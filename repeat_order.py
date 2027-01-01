"""A one-time cart addition. Never reuse payment, coupon, plan or delivery details."""
from hashlib import sha256
from flask import abort, flash, g, redirect, request, url_for
from service import MAX_PER_PACK


def repeat_order(oid, view):
    if not g.auth:
        abort(404)
    with g.db.transaction():
        user = g.store.identity(g.token)
        cart = g.store._cart(g.token)
        q = g.db.execute
        history = q("""select l.variant_id,l.product_id,l.product_name,l.weight_grams,sum(l.quantity)
                       from order_items l join orders o using(order_id)
                       where o.user_id=%s and o.order_id=%s
                       group by 1,2,3,4 order by 1""", (user, oid)).fetchall()
        if not history:
            abort(404)
        rows = []
        total = count = 0
        for variant, pid, name, grams, qty in history:
            current = q("""select p.name,v.price_inr,i.stock
                           from product_variants v join inventory i using(variant_id)
                           join products p using(product_id)
                           where v.variant_id=%s and p.product_id=%s and v.weight_grams=%s
                             and p.is_active and v.is_active for share of p,v,i""",
                        (variant, pid, grams)).fetchone()
            existing = q("select quantity from cart_items where cart_id=%s and variant_id=%s",
                         (cart, variant)).fetchone()
            previous = existing[0] if existing else 0
            issue = None
            if not current:
                issue = 'This pack is no longer available.'
            elif previous + qty > MAX_PER_PACK:
                issue = f'This would exceed {MAX_PER_PACK} packs in your cart.'
            elif previous + qty > current[2]:
                issue = f'Only {current[2]} in stock.' if current[2] else 'Out of stock.'
            cost = current[1] * qty if current else None
            if not issue:
                count += qty
                total += cost
            rows.append(dict(pack=(pid, variant, current[0] if current else name, grams, qty),
                             previous=previous, issue=issue, cost=cost))
        # Rebuild under the cart lock on every POST. A duplicate submit or a
        # changed quantity/price must return to review, even in another tab.
        revision = sha256(repr((user, cart, oid, rows)).encode()).hexdigest()
        if request.method == 'POST':
            if not count or request.form.getlist('revision') != [revision]:
                flash('Your cart or the available packs changed. Check the list again. Nothing was added.', 'validation')
                return redirect(url_for('repeat', oid=oid), code=303)
            for row in rows:
                if not row['issue']:
                    g.store._put(cart, row['pack'][1], row['previous'] + row['pack'][4])
            flash(f'Added {count} {"pack" if count == 1 else "packs"} to your cart. Review your cart before checkout.')
            return redirect('/cart', code=303)
    return view('repeat', rows=rows, total=total, count=count, oid=oid, revision=revision)
