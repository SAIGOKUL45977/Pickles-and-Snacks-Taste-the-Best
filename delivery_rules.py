"""Local preview. All amounts in integer paise."""
from flask import request, g, redirect, flash, render_template
from campaigns import number
from service import require

def active(q):
    return require(q("""select id, revision, fee, free_over from delivery_rules
        where valid @> statement_timestamp() for share""").fetchone())

def estimate(q, subtotal):
    _, _, fee, threshold = active(q)
    gap = None if threshold is None or not fee else max(0, threshold - subtotal)
    return (0 if gap == 0 else fee), gap

def save(q, fields):
    fee = number(fields['fee'].strip(), True)
    raw = fields['threshold'].strip()
    threshold = number(raw, True) if raw else None
    if threshold == 0:
        raise ValueError('Enter a positive threshold or leave it blank.')
    if threshold and not fee:
        raise ValueError('For free delivery on every order, clear the threshold.')
    result = q("""update delivery_rules set fee=%s, free_over=%s, revision=revision+1
        where valid @> statement_timestamp() and id::text=%s and revision::text=%s""",
        (fee, threshold, fields['rule'], fields['revision']))
    return result.rowcount == 1

def manage():
    q = g.db.execute
    error = None
    if request.method == 'POST':
        try:
            if any(len(request.form.getlist(k)) != 1 for k in ('fee','threshold','rule','revision')):
                raise ValueError('Submit each setting once.')
            if save(q, request.form):
                flash('Delivery settings saved.')
                return redirect('/admin/delivery')
            error = 'Settings changed elsewhere. Review the latest values below before saving.'
        except ValueError as exc:
            error = str(exc)
    rule, revision, fee, threshold = active(q)
    return render_template('owner.html', page='delivery', rule=rule, revision=revision,
                           fee=fee, threshold=threshold, error=error), 409 if error else 200
