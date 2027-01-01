"""Test-only checkout coordination. Browser fields never decide whether an order is paid."""
from hashlib import sha256
import json
from uuid import uuid4
from flask import abort, current_app, flash, g, redirect, request, session
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from service import require
from extensions import Demo
from account import delivery
from razorpay_test import GatewayError, ensure, valid_id

def fingerprint(quote):
    return sha256(json.dumps(quote,default=str,separators=(',',':')).encode()).hexdigest()

def get(db,ref,lock=False):
    with db.cursor(row_factory=dict_row) as c:
        return c.execute('select * from razorpay_attempts where ref=%s'+(' for update' if lock else ''),(ref,)).fetchone()

def outstanding(user):
    row=g.db.execute("""select ref from razorpay_attempts where customer=%s
        and state in ('open','creating')""",(user,)).fetchone()
    return row[0] if row else None

def pending(user):
    return g.db.execute("""select ref,amount,state from razorpay_attempts where customer=%s
        and state in ('open','creating','refund_due') order by created_at desc""",(user,)).fetchall()

def price(store,user,cart,code):
    require(store.q("select id from carts where id=%s and user_id=%s and state='open' for update",
                    (cart,user)).fetchone())
    lines=store._lines(cart)
    return (cart,lines,*store._price(user,lines,code))

def start(ref):
    api=current_app.extensions['razorpay']
    if not api or 'result' in request.form:abort(400)
    store=g.store
    user=store.identity(g.token)
    path='/pay/'+str(ref)
    with g.db.transaction():
        store.q('select user_id from users where user_id=%s for no key update',(user,))
        active=outstanding(user)
        if active:return redirect('/pay/'+str(active))
        if get(g.db,ref):return redirect(path)
        review=session['review'][1]
        code=session.get('coupon')
        quote=price(store,user,review[0],code)
        require(quote==review and quote[3]>=100)
        with delivery(request.form) as addr:
            contact=store.q("""select recipient,phone,street,city,state,pin from addresses
                         where id=%s and user_id=%s for share""",(addr,user)).fetchone()
            store.q("""insert into razorpay_attempts(ref,customer,cart,amount,quote_digest,coupon,contact,key_id,state)
                  values(%s,%s,%s,%s,%s,%s,%s,%s,'creating')""",
                  (ref,user,quote[0],quote[3],fingerprint(quote),code,Jsonb(contact),api.key))
    try:
        remote=api.create(ref,quote[3])
    except GatewayError:
        store.q("update razorpay_attempts set state='closed',contact=null where ref=%s",(ref,))
        flash('Could not open Razorpay Test Mode. Check the key pair or use cash on delivery.','validation')
        return redirect('/checkout')
    store.q("update razorpay_attempts set remote_id=%s,state='open' where ref=%s and state='creating'",(remote,ref))
    return redirect(path)

def reconcile(store,api,a,pid):
    p=api.payment(a,pid)
    ensure(p.get('status')=='captured' and p.get('captured') is True and p.get('amount_refunded')==0)
    user,ref=a['customer'],a['ref']
    with store.db.transaction():
        store.q('select user_id from users where user_id=%s for no key update',(user,))
        a=get(store.db,ref,True)
        if a['payment_id']:
            ensure(a['payment_id']==pid)
            return
        # Recheck the whole quote at capture. A stale or abandoned cart must not be fulfilled.
        oid=None
        if a['state']=='open':
            try:
                with store.db.transaction():
                    quote=price(store,user,a['cart'],a['coupon'])
                    require(fingerprint(quote)==a['quote_digest'] and quote[3]==a['amount'])
                    oid,_=store._place(user,ref,quote,None,'Razorpay','success',a['coupon'],
                                       snapshot_contact=a['contact'])
            except PermissionError:
                pass
        store.q("""update razorpay_attempts set state=%s,local_id=%s,payment_id=%s,contact=null
                   where ref=%s""",('ordered' if oid else 'refund_due',oid,pid,ref))

def refund(store,api,ref):
    # Serialize refund attempts. Never record completion on a timeout or pending refund.
    with store.db.transaction():
        a=get(store.db,ref,True)
        if a['state']=='refunded':return True
        if a['local_id']:
            _,status,pid,state,amount=store._lock(a['local_id'])
            require(status=='Cancelled' and state=='refund_due')
        else:require(a['state']=='refund_due')
        ensure(api is not None)
        if not api.refund(a):return False
        if a['local_id']:
            store._event(pid,'refund',amount,uuid4())
            store.q("update payments set state='refunded' where id=%s",(pid,))
            store._after(a['local_id'])
        store.q("update razorpay_attempts set state='refunded' where ref=%s",(ref,))
        return True

def admin_refund(oid):
    row=g.db.execute('select ref from razorpay_attempts where local_id=%s',(oid,)).fetchone()
    if not row:return False
    try:
        ok=refund(g.store,current_app.extensions['razorpay'],row[0])
        flash('Test refund processed.' if ok else 'Test refund pending. Check again later.')
    except GatewayError:
        flash('Refund not verified. Check Test Mode and retry.','validation')
    return True

def install(app,writer,view):
    @app.route('/pay/<uuid:ref>',methods=['GET','POST'])
    def payment_page(ref):
        if not g.auth:abort(404)
        api=app.extensions['razorpay']
        a=get(g.db,ref)
        if not a or a['customer']!=g.store.identity(g.token):abort(404)
        if a['local_id']:return redirect('/order/'+a['local_id'])
        ready=api and a['key_id']==api.key
        if request.method=='GET':
            return view('pay',a=a,ready=bool(ready))
        action=request.form.get('action')
        path='/pay/'+str(ref)
        if action=='leave' and a['state']=='creating':
            g.db.execute("""update razorpay_attempts set state='closed',contact=null where ref=%s
                          and state='creating' and created_at < now()-interval '30 seconds'""",(ref,))
            return redirect(path)
        if not ready:abort(409)
        try:
            if action=='refund' and a['state']=='refund_due':
                if not refund(g.store,api,ref):flash('Test refund pending. Check again later.')
                return redirect(path)
            if action=='verify':
                pid=request.form.get('razorpay_payment_id')
                if not a['remote_id'] or a['remote_id']!=request.form.get('razorpay_order_id') or not api.signed(
                        a['remote_id'],pid,request.form.get('razorpay_signature')):abort(403)
            elif action in ('check','leave') and a['state'] in ('open','closed'):
                pid=api.find(a)
                if not pid:
                    if action=='leave':
                        g.db.execute("update razorpay_attempts set state='closed',contact=null where ref=%s and state='open'",(ref,))
                        return redirect('/cart')
                    flash('No captured payment yet. Check again if you completed the test.')
                    return redirect(path)
            else:abort(400)
            reconcile(g.store,api,a,pid)
        except GatewayError:
            flash('Payment status unconfirmed. Check again before retrying.','validation')
        return redirect(path)

    @app.post('/payments/razorpay/webhook')
    def razorpay_hook():
        api=app.extensions['razorpay']
        raw=request.get_data()
        if not api or not api.webhook(raw,request.headers.get('X-Razorpay-Signature')):abort(403)
        try:
            event=json.loads(raw)
            if event['event'] not in ('payment.captured','order.paid'):return '',204
            p=event['payload']['payment']['entity']
            remote,pid=p['order_id'],p['id']
            if not valid_id(remote,'order') or not valid_id(pid,'pay'):abort(400)
        except (KeyError,TypeError,ValueError):
            abort(400)
        with writer() as db:
            row=db.execute('select ref from razorpay_attempts where remote_id=%s',(remote,)).fetchone()
            if not row:return '',204
            try:
                reconcile(Demo(db,app.config.get('HOSTED_DOMAIN','localhost')),api,get(db,row[0]),pid)
            except GatewayError:
                return '',503
        return '',204
