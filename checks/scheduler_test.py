"""Run via local.py --test-scheduler in its own disposable cluster."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from threading import Barrier
from time import monotonic, sleep
from extensions import Demo
from scheduler import Scheduler, process, Report

def exercise(writer,fixture,app):
    q=fixture.execute
    def check(label,ok):
        if not ok:raise AssertionError(label)
        print('PASS',label)
    def value(sql,*args):return q(sql,args).fetchone()[0]
    def due(sid):return value('select next_date from subscriptions where subscription_id=%s',sid)
    def total():return value('select count(*) from orders')
    def stock():return dict(q('select variant_id,stock from inventory'))
    def batch(day):
        with closing(writer()) as db:return process(Demo(db,'localhost'),day)
    day=date(2027,1,31)
    with closing(writer()) as db:
        store=Demo(db,'localhost')
        user=store.register('Example','scheduler@example.invalid','demo scheduler account')
        token=store.login('scheduler@example.invalid','demo scheduler account')
        address=store.address(token,['Example','9000000000','Sample','City','AP','521001'])
        def subscribe(code,start,diet='Veg'):
            plan,price=q('select id,price from plans where code=%s and diet=%s',(code,diet)).fetchone()
            return store.subscribe(token,plan,price,address,start,start)
        client=app.test_client()
        with client.session_transaction() as s:s['auth']=token.hex()
        mango=value("select variant_id from product_variants where sku='JC-AVK-250'")
        store.add(token,mango,1)
        sid=subscribe('monthly',day)
        check('future ignored',batch(day-timedelta(days=1))==Report() and total()==0)
        barrier=Barrier(2)
        def concurrent(_):
            barrier.wait(timeout=5)
            return batch(day)
        with ThreadPoolExecutor(2) as pool:reports=list(pool.map(concurrent,range(2)))
        check('overlap produces one order',total()==1 and sum(r.ordered for r in reports)==1)
        check('single deduction',stock()[mango]==8)
        check('repeat run no-op',batch(day)==Report() and total()==1)
        check('February clamp',due(sid)==date(2027,2,28))
        check('March anchor restored',batch(date(2027,2,28))==Report(ordered=1) and due(sid)==date(2027,3,31))
        check('private cart unaffected',store.items(token)=={mango:1})
        store.change(token,sid,'Paused',day)
        check('paused ignored',batch(date(2027,4,1))==Report() and total()==2)
        store.change(token,sid,'Active',date(2027,4,1))
        check('resume omits missed date',due(sid)==date(2027,4,30))
        store.change(token,sid,'Cancelled',day)
        check('cancelled ignored',batch(date(2027,6,1))==Report() and total()==2)
        sid=subscribe('weekly',day)
        late=day+timedelta(days=21)
        check('overdue creates just one',batch(late)==Report(ordered=1) and total()==3)
        check('intervening dates recorded',value("select count(*) from subscription_deliveries where subscription_id=%s and state='skipped'",sid)==3)
        check('no backlog replay',due(sid)==day+timedelta(days=28) and batch(late)==Report())
        check('cycle history visible',b'Skipped' in client.get('/subscriptions').data)
        next_day=due(sid)
        q('update inventory set stock=0 where variant_id=%s',(mango,))
        before=stock()
        check('shortage holds entire box',batch(next_day)==Report(held=1) and stock()==before and total()==3)
        check('no shortage payment',value('select count(*) from payments')==3)
        check('customer sees hold',b'Your subscription box is on hold' in client.get('/').data)
        check('guest cannot see hold',b'Your subscription box is on hold' not in app.test_client().get('/').data)
        q('update inventory set stock=12 where variant_id=%s',(mango,))
        check('restock retries once',batch(next_day)==Report(ordered=1) and batch(next_day)==Report() and total()==4)
        check('hold clears after success',b'Your subscription box is on hold' not in client.get('/').data)
        q('update inventory set stock=0 where variant_id=%s',(mango,))
        overdue=due(sid)+timedelta(days=15)
        batch(overdue)
        store.skip_shortage(token,sid,due(sid),overdue)
        check('skip avoids overdue replay',due(sid)>overdue and batch(overdue)==Report() and total()==4)
        store.change(token,sid,'Cancelled',overdue)
        q('update inventory set stock=20')
        sid=subscribe('seasonal',day,'Non-Veg')
        # Exercise a real repeating thread, initially too early and then due.
        clock=[day-timedelta(days=1)]
        def wait_for(fn):
            end=monotonic()+6
            while not fn() and monotonic()<end:sleep(.02)
            return fn()
        with Scheduler(writer,.08,lambda:clock[0]) as worker:
            app.extensions['box_worker']=worker
            check('automatic early poll',wait_for(lambda:'0 due cycles' in worker.status()) and total()==4)
            clock[0]=day
            check('automatic next poll orders without a request',wait_for(lambda:total()==5))
            check('seasonal cadence',due(sid)==date(2027,4,30))
            check('automatic repeat safe',wait_for(lambda:'0 due cycles' in worker.status()) and total()==5)
        check('worker stops cleanly',not worker.thread.is_alive())
        check('unpaid demo COD only',value("select count(*) from payments where method='COD' and state='unpaid'")==5)
        # Inject a transaction failure after an order write for only one user.
        second=store.register('Other','second@example.invalid','another test password')
        token2=store.login('second@example.invalid','another test password')
        aid=store.address(token2,['Other','9000000000','Sample','City','AP','521001'])
        plan,price=q("select id,price from plans where code='weekly' and diet='Veg'").fetchone()
        date2=due(sid)
        sid2=store.subscribe(token2,plan,price,aid,date2,date2)
        class BrokenPayment(Demo):
            def _event(self,*args):
                if self.q('select 1 from orders where user_id=%s and placed_at>=transaction_timestamp()',(user,)).fetchone():
                    raise RuntimeError('Injected payment event failure')
                return super()._event(*args)
        before=stock()
        result=process(BrokenPayment(db,'localhost'),date2)
        check('one failed box does not block the next',result==Report(ordered=1,errors=1) and due(sid2)>date2)
        chicken=value("select variant_id from product_variants where sku='JC-CHK-250'")
        check('failed order rolls back stock and payment',stock()[chicken]==before[chicken] and total()==6 and value('select count(*) from payments')==6 and due(sid)==date2)
        check('failed cycle retries independently',batch(date2)==Report(ordered=1) and total()==7)
