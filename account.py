"""Customer-owned address book for the local Flask preview."""
from contextlib import contextmanager
import re
from uuid import UUID
from flask import abort, flash, g, redirect, request

FIELDS = ('name', 'phone', 'street', 'city', 'state', 'pin')
COLUMNS = 'id,recipient,phone,street,city,state,pin,is_default,revision'

def customer(lock=False):
    uid = g.store.identity(g.token)
    if lock:
        g.db.execute('select user_id from users where user_id=%s for no key update', (uid,))
    return uid

def book(uid):
    return g.db.execute(f'''select {COLUMNS} from addresses where user_id=%s
        order by is_default desc, created_at desc, id''', (uid,)).fetchall()

def contact(uid):
    return g.db.execute('select name,phone,email from users where user_id=%s',(uid,)).fetchone()

def delivery_options():
    uid = customer()
    return dict(addresses=book(uid), profile=contact(uid))

def details(form):
    values = tuple(form.get(k,'').strip() for k in FIELDS)
    if not all(0 < len(v) <= n for v,n in zip(values,(90,10,240,80,80,6))):
        raise ValueError('Complete every address field within the length limits.')
    if not re.fullmatch('[6-9][0-9]{9}',values[1]) or not re.fullmatch('[1-9][0-9]{5}',values[5]):
        raise ValueError('Enter a 10-digit phone and a 6-digit PIN starting with 1–9.')
    return values

def owned(uid, aid, revision=None):
    row = g.db.execute(f'select {COLUMNS} from addresses where user_id=%s and id=%s',
                       (uid,aid)).fetchone()
    if row is None: abort(404)
    if revision is not None and str(row[-1]) != revision:
        abort(409, 'This address changed. Reload the page and check the delivery details.')
    return row

@contextmanager
def delivery(form):
    # Called inside the checkout or subscription transaction. Both operations
    # snapshot the address, so one-time contacts can be removed immediately.
    uid = customer(lock=True)
    selected = form.get('saved','')
    if selected:
        key, _, version = selected.partition(':')
        yield owned(uid,UUID(key),version)[0]
        return
    save = form.get('remember')=='yes'
    aid = g.store.address(g.token,details(form),default=save and not book(uid))
    yield aid
    if not save:
        g.db.execute('delete from addresses where user_id=%s and id=%s',(uid,aid))

def install_accounts(app, view):
    @app.route('/account',methods=['GET','POST'])
    def account():
        if not g.auth:return redirect('/login')
        error=None
        if request.method=='POST':
            f=request.form
            try:
                name=f.get('name','').strip()
                phone=f.get('phone','').strip()
                if not 1<=len(name)<=90 or (phone and not re.fullmatch('[6-9][0-9]{9}',phone)):
                    raise ValueError('Enter your name and a 10-digit phone number, or leave the phone blank.')
                with g.db.transaction():
                    uid=customer(lock=True)
                    g.db.execute('update users set name=%s,phone=%s where user_id=%s',(name,phone or None,uid))
                flash('Profile saved.')
                return redirect('/account')
            except ValueError as exc:
                error=str(exc)
        from loyalty import balance
        uid=customer()
        summary=g.db.execute("""select count(*), coalesce(sum(o.total_inr) filter(where p.state='paid'),0),
                (select status from subscriptions where user_id=%s)
                from orders o join payments p using(order_id) where o.user_id=%s and o.status!='Cancelled'""",
                (uid,uid)).fetchone()
        return view('account',summary=summary,balance=balance(),error=error,**delivery_options()),422 if error else 200

    @app.route('/account/addresses/new',defaults={'aid':None},methods=['GET','POST'])
    @app.route('/account/addresses/<uuid:aid>',methods=['GET','POST'])
    def address_editor(aid):
        if not g.auth:return redirect('/login')
        f=request.form
        error=None
        with g.db.transaction():
            uid=customer(lock=request.method=='POST')
            row=owned(uid,aid,f.get('revision','') if request.method=='POST' else None) if aid else None
            if request.method=='POST':
                action=f.get('action','save')
                q=g.db.execute
                if row and action=='delete':
                    q('delete from addresses where id=%s and user_id=%s',(aid,uid))
                    remaining=book(uid)
                    if row[7] and remaining:
                        q('update addresses set is_default=true where user_id=%s and id=%s',(uid,remaining[0][0]))
                    flash('Address removed.')
                elif row and action=='default':
                    q('update addresses set is_default=false where user_id=%s and is_default',(uid,))
                    q('update addresses set is_default=true where user_id=%s and id=%s',(uid,aid))
                    flash('Default address updated.')
                elif action=='save':
                    try:
                        data=details(f)
                    except ValueError as exc:
                        error=str(exc)
                    else:
                        if row:
                            q('''update addresses set recipient=%s,phone=%s,street=%s,city=%s,state=%s,pin=%s,
                               revision=revision+1 where user_id=%s and id=%s''',(*data,uid,aid))
                        else:
                            g.store.address(g.token,data,default=not book(uid))
                        flash('Address saved.')
                else:abort(400)
                if not error:return redirect('/account')
            return view('address',row=row,error=error,profile=contact(uid)),422 if error else 200
