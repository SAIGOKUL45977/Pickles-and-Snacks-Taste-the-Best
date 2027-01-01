"""Disposable local campaign and checkout tests. Uses separate shopper connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from contextlib import closing
from uuid import uuid4
from campaigns import change
from extensions import Demo

def exercise(writer,fixture,app):
    def check(label,ok):
        if not ok: raise AssertionError(label)
        print('PASS',label)
    def rejected(label,fn,expected=PermissionError):
        try:fn()
        except expected:check(label,True)
        else:raise AssertionError(label)
    def value(sql,*args):return fixture.execute(sql,args).fetchone()[0]
    def getid(code):return value('select (select id from coupons where code=%s)',code)
    base=dict(kind='percent',value='10',minimum='0',total_limit='5',per_user='1')
    def edit(code,**kw):
        with closing(writer()) as db,db.transaction():
            change(db.execute,getid(code),dict(base,code=code,**kw))
    def create(code,**kw):
        edit(code,**kw)
        edit(code,action='toggle',revision='1')
    for k,bad in [('code','BAD NAME'),('value','1.25'),('minimum','-1'),('per_user','6'),('total_limit','0')]:
        rejected('invalid '+k,lambda:edit('BAD',**{k:bad}) if k!='code' else edit(bad),ValueError)
    rejected('inverted dates',lambda:edit('BAD',starts='2027-01-01T12:00',ends='2027-01-01T11:00'),ValueError)
    create('EXPIRED',ends='2020-01-01T00:00')
    create('FUTURE',starts='2090-01-01T00:00')
    create('MINIMUM',minimum='180.01')
    create('FULL',value='100')
    create('FIXED',kind='fixed',value='25.75',minimum='180')
    create('LAST',total_limit='1')
    create('PERSONAL')
    edit('OFF')
    clients=[]
    with closing(writer()) as db:
        d=Demo(db,'localhost')
        for idx,sku in enumerate(('AVK','MIX')):
            email=f'test{idx}@example.invalid'
            pw='example demo password'
            d.register('Shopper',email,pw)
            token=d.login(email,pw)
            address=d.address(token,['Sample','9000000000','Sample','Example','AP','521001'])
            variant=value('select variant_id from product_variants where sku=%s',f'JC-{sku}-250')
            d.add(token,variant,1)
            clients.append((token,address,variant))
        token,aid,vid=clients[0]
        client=app.test_client()
        with client.session_transaction() as session:
            session['auth']=token.hex()
            session['csrf']='sample'
        check('shopper cannot create',client.post('/admin/coupons?edit=new',data={'csrf':'sample'}).status_code==403)
        check('multiple coupon parameters rejected',client.get('/checkout?coupon=FULL&coupon=FIXED').location=='/checkout')
        check('checkout shows discount',b'25.75 off' in client.get('/checkout?coupon=fixed').data)
        for code in ('OFF','FUTURE','EXPIRED','MINIMUM','UNKNOWN'):
            rejected(code+' rejected',lambda:d.quote(token,code))
        check('exact minimum and paise',d.quote(token,' fixed ')[3]==15425)
        check('full merchandise discount',d.quote(token,'FULL')[3]==0)
        free=d.checkout(token,uuid4(),d.quote(token,'FULL'),aid,code='FULL')[0]
        d.transition(token,free,'Cancelled','Test')
        check('zero-value cancellation needs no refund',value('select state from payments where order_id=%s',free)=='void')
        d.add(token,vid,1)
        fixture.execute('update delivery_rules set fee=1200')
        check('delivery excluded',d.quote(token,'FULL')[3]==1200)
        fixture.execute('update delivery_rules set fee=0')
        old=d.quote(token,'FIXED')
        edit('FIXED',kind='fixed',value='12',revision='2')
        rejected('changed quote rejected',lambda:d.checkout(token,uuid4(),old,aid,code='FIXED'))
        check('old quote preserves basket',d.items(token)=={vid:1})
        quote=d.quote(token,'PERSONAL')
        d.checkout(token,uuid4(),quote,aid,'UPI','failed','PERSONAL')
        check('failed payment preserves coupon',d.quote(token,'PERSONAL')==quote)
        ref=uuid4()
        oid=d.checkout(token,ref,quote,aid,code='PERSONAL')[0]
        check('idempotent checkout',d.checkout(token,ref,quote,aid,code='PERSONAL')[0]==oid)
        d.add(token,vid,1)
        rejected('per customer cap',lambda:d.quote(token,'PERSONAL'))
        check('another customer still eligible',d.quote(clients[1][0],'PERSONAL')[5]==1850)
        d.transition(token,oid,'Cancelled','Test')
        check('cancel releases one use',d.quote(token,'PERSONAL')[5]==1800)
        quotes=[d.quote(t,'LAST') for t,_,_ in clients]
        gate=Barrier(2)
        def buy(index):
            t,address,_=clients[index]
            with closing(writer()) as conn:
                gate.wait(timeout=5)
                try:return Demo(conn,'localhost').checkout(t,uuid4(),quotes[index],address,code='LAST')[0]
                except PermissionError:return None
        with ThreadPoolExecutor(2) as pool:orders=list(pool.map(buy,range(2)))
        check('only one final redemption',orders.count(None)==1 and value('select count(*) from coupon_redemptions where coupon=%s',getid('LAST'))==1)
        t,_,v=clients[orders.index(None)]
        check('losing basket retained',d.items(t)=={v:1})
        rejected('global cap',lambda:d.quote(t,'LAST'))
