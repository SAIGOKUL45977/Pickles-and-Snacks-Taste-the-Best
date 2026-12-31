"""Disposable PostgreSQL and a deterministic substitute for the external HTTPS API."""
import json, hmac
from uuid import uuid4
from secrets import token_bytes
from bs4 import BeautifulSoup
from razorpay_test import RazorpayTest,GatewayError
from extensions import Demo

KEY='rzp_test_localfixture'
SECRET='fake-secret-for-tests'
HOOK='webhook-for-tests-only'

def sign(data,key=SECRET):
    return hmac.digest(key.encode(),data,'sha256').hex()

class Fixture(RazorpayTest):
    def __init__(self):
        super().__init__(KEY,SECRET,HOOK)
        self.requests=[]
        self.orders={}
        self.payments={}
        self.refunds={}
        self.down=False

    def request(self,path,data=None):
        self.requests.append((path,data))
        if self.down:raise GatewayError()
        if path=='orders':
            oid='order_'+str(len(self.orders)+1)
            self.orders[oid]=dict(data,id=oid,status='created')
            return self.orders[oid]
        parts=path.split('/')
        if parts[0]=='orders':
            assert parts[2]=='payments'
            return dict(items=[p for p in self.payments.values() if p['order_id']==parts[1]])
        assert parts[0]=='payments'
        pid=parts[1]
        if len(parts)==2:return self.payments[pid]
        if parts[2]=='refunds':return dict(items=[self.refunds[pid]] if pid in self.refunds else [])
        assert parts[2]=='refund' and pid not in self.refunds
        self.refunds[pid]=dict(data,payment_id=pid,status='pending',currency='INR')
        return self.refunds[pid]

    def captured(self,oid):
        pid='pay_'+oid.split('_')[1]
        p=dict(id=pid,status='captured',captured=True,order_id=oid,amount=self.orders[oid]['amount'],
               currency='INR',amount_refunded=0)
        self.payments[pid]=p
        return p

def exercise(writer,db,app):
    try:RazorpayTest('rzp_live_fixture',SECRET)
    except ValueError:pass
    else:raise AssertionError()
    print('PASS live key rejected')
    api=Fixture()
    app.extensions['razorpay']=api
    q=db.execute
    t=app.test_client()
    t.get('/')
    def post(path,client=t,**fields):
        with client.session_transaction() as s:fields['csrf']=s['csrf']
        return client.post(path,data=fields)
    def register(client,n):
        client.get('/')
        post('/register',client,name=n,email=n+'@example.invalid',password='fictional test password')
    register(t,'One')
    other=app.test_client()
    register(other,'Two')
    v=q("select variant_id from product_variants where sku='JC-AVK-500'").fetchone()[0]
    stock=lambda:q('select stock from inventory where variant_id=%s',(v,)).fetchone()[0]
    before=stock()
    def add():
        t.get('/cart')
        assert post('/cart',variant=v,qty=1,mode='add').status_code==302
    add()
    address=dict(name='Buyer',phone='9000000000',street='Sample Road',city='Example',state='AP',pin='521001')
    def begin(code=''):
        ref=BeautifulSoup(t.get('/checkout?coupon='+code).data,'html.parser').select_one('[name=ref]')['value']
        assert post('/checkout',**address,ref=ref,method='Razorpay',result='success').status_code==400
        result=post('/checkout',**address,ref=ref,method='Razorpay')
        assert result.location=='/pay/'+ref,result.status_code
        assert post('/checkout',**address,ref=ref,method='Razorpay').location==result.location
        assert post('/checkout',**address,ref=ref,method='COD').location==result.location
        return result.location,list(api.orders)[-1]
    def hook(p,valid=True):
        raw=json.dumps(dict(event='payment.captured',payload=dict(payment=dict(entity=p)))).encode()
        return t.post('/payments/razorpay/webhook',data=raw,headers={
             'X-Razorpay-Signature':sign(raw,HOOK) if valid else 'bad'}).status_code
    url,oid=begin('JAADI10')
    assert len(api.orders)==1 and api.orders[oid]['amount']==29700
    page=t.get(url)
    assert page.status_code==200 and SECRET.encode() not in page.data and b'checkout.razorpay.com' in page.data
    assert b'Resume or check' in t.get('/my-orders').data
    assert other.get(url).status_code==404 and t.post(url).status_code==403
    assert stock()==before and not q('select 1 from orders').fetchone()
    print('PASS server quote, COD collision, retry, isolation and no premature sale')
    p=api.captured(oid)
    pid=p['id']
    signed=dict(action='verify',razorpay_payment_id=pid,razorpay_order_id=oid,
                razorpay_signature=sign((oid+'|'+pid).encode()))
    assert post(url,**dict(signed,razorpay_signature='bad')).status_code==403
    assert post(url,**dict(signed,razorpay_order_id='order_invalid')).status_code==403
    assert hook(p,False)==403
    for k,val in [('currency','USD'),('amount',10),('order_id','order_2'),('captured',False),('status','authorized'),('amount_refunded',29700)]:
        old=p[k]
        p[k]=val
        post(url,**signed)
        assert stock()==before
        p[k]=old
    print('PASS bad signatures, order, amount, currency and unsettled payments rejected')
    post(url,**signed)
    receipt=t.get(url).location
    assert receipt.startswith('/order/') and b'Razorpay test' in t.get(receipt).data
    assert post(url,**signed).location==receipt and hook(p)==204 and hook(p)==204
    assert stock()==before-1 and q('select count(*) from orders').fetchone()==(1,)
    assert q('select count(*) from coupon_redemptions').fetchone()==(1,)
    assert not q('select 1 from addresses').fetchone()
    print('PASS verified checkout with coupon, callback and webhook replays')
    owner=q("select user_id from users where account_role='owner'").fetchone()[0]
    key=q("""insert into passkeys(user_id,credential_id,public_key,rp_id,label) values(%s,%s,%s,'localhost','Fixture') returning id""",(owner,token_bytes(16),token_bytes(32))).fetchone()[0]
    with writer() as c:
        token=Demo(c,'localhost')._issue(owner,'owner',key)
    o=app.test_client()
    with o.session_transaction() as s:s.update(owner=token.hex(),csrf='test')
    def update(action):
        assert post('/admin/orders',o,target=action,oid=receipt.split('/')[-1],event=uuid4()).status_code==302
    update('Cancelled')
    update('refund')
    assert stock()==before and q("select state from payments").fetchone()==('refund_due',)
    api.refunds[pid]['status']='processed'
    update('refund')
    update('refund')
    assert q("select state from payments").fetchone()==('refunded',) and len(api.refunds)==1
    print('PASS full refund waits for provider and skips duplicates')
    add()
    url,oid=begin()
    api.down=True
    post(url,action='check')
    assert stock()==before
    api.down=False
    p=api.captured(oid)
    p.update(status='failed',captured=False)
    assert post(url,action='leave').location=='/cart' and stock()==before
    print('PASS unavailable gateway and failed attempt preserve stock and cart')
    url,oid=begin()
    q("update product_variants set price_inr=250 where variant_id=%s",(v,))
    p=api.captured(oid)
    assert hook(p)==204 and stock()==before
    assert b'full test refund' in t.get(url).data
    post(url,action='refund')
    api.refunds[p['id']]['status']='processed'
    post(url,action='refund')
    assert b'Test refund processed' in t.get(url).data
    print('PASS stale quote after capture goes to refund without fulfilment')
    url,oid=begin()
    p=api.captured(oid)
    post(url,action='check')
    assert t.get(url).location.startswith('/order/') and stock()==before-1
    print('PASS missed callback recovered through order payments API')
    add()
    url,oid=begin()
    p=api.captured(oid)
    assert hook(p)==204 and t.get(url).location.startswith('/order/') and stock()==before-2
    print('PASS signed webhook alone reconciles an open checkout')
