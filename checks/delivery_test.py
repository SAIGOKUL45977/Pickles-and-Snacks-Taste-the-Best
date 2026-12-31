"""Run through local.py --test-delivery against a fresh fixture."""
from contextlib import closing
from bs4 import BeautifulSoup
from uuid import uuid4
from extensions import Demo
from delivery_rules import active, estimate, save

def exercise(writer, fixture, app):
    def check(label, ok):
        if not ok: raise AssertionError(label)
        print('PASS', label)

    with closing(writer()) as db:
        q = db.execute
        def form(fee, threshold=''):
            rule, revision, *_ = active(q)
            return dict(rule=str(rule), revision=str(revision), fee=fee, threshold=threshold)
        check('free by default', estimate(q, 18000) == (0,None))
        stale = form('15')
        for fee, threshold in [('-1',''),('1.001',''),('0','5'),('15','0'),('12','nan'),('21474836.48','')]:
            try: save(q,form(fee,threshold))
            except ValueError: check('invalid setting '+fee+' / '+threshold, active(q)[2:] == (0,None))
            else: raise AssertionError(fee)
        check('flat rate', save(q,form('29.50')) and estimate(q,18000)==(2950,None))
        check('old revision refused', not save(q,stale) and active(q)[2]==2950)
        d=Demo(db,'localhost')
        email='delivery@example.invalid'
        pw='example demo password'
        d.register('Shopper',email,pw)
        token=d.login(email,pw)
        address=d.address(token,['Sample','9000000000','Sample','Example','AP','521001'])
        variant=q("select variant_id from product_variants where sku='JC-AVK-250'").fetchone()[0]
        d.add(token,variant,1)
        client=app.test_client()
        with client.session_transaction() as s:
            s.update(auth=token.hex(),csrf='sample')
        check('customer blocked', client.post('/admin/delivery',data=dict(form('5'),csrf='sample')).status_code==403)
        save(q,form('29.50','180'))
        check('one paise below',estimate(q,17999)==(2950,1))
        check('one paise above',estimate(q,18001)==(0,0))
        old=d.quote(token,'JAADI10')
        check('exact threshold before coupon',old[2:4]==(0,16200))
        save(q,form('29.50','180.01'))
        cart=client.get('/cart').get_data(as_text=True)
        check('cart gap and total','₹0.01 more' in cart and '₹209.50' in cart)
        try: d.checkout(token,uuid4(),old,address,code='JAADI10')
        except PermissionError: check('stale delivery refused',d.items(token,False)[variant]==1)
        else: raise AssertionError('stale checkout')
        page=client.get('/checkout?coupon=JAADI10').get_data(as_text=True)
        check('checkout with coupon','Delivery ₹29.50 · Total ₹191.50' in page)
        oid,_=d.checkout(token,uuid4(),d.quote(token,'JAADI10'),address,code='JAADI10')
        save(q,form('0'))
        page=BeautifulSoup(client.get('/order/'+oid).data,'html.parser').get_text(' ',strip=True)
        check('receipt keeps original fee','Delivery ₹29.50' in page and '₹191.50' in page)
        check('payment includes fee',q('select amount from payments where order_id=%s',(oid,)).fetchone()[0]==191.50)
