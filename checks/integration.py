"""Cross-version acceptance tests with isolated data."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4
import csv
from catalogue import packs,ROOT
from local_db import database
from extensions import Demo
from shop import build


def check(label, outcome):
    if not outcome:
        raise AssertionError(label)
    print("PASS", label)


def exercise():
    with TemporaryDirectory() as temp:
        rows=list(packs())
        def by_sku(packed):
            return {r["proposed_sku"]:(pid,uid,weight,price) for pid,uid,weight,price,_,r in packed}
        ids=by_sku(rows)
        check("33 unique, repeatable pack IDs",len({x[1] for x in ids.values()})==33)
        file=Path(temp)/"reversed.csv"
        with file.open("w",newline="",encoding="utf8") as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0][-1]))
            w.writeheader()
            w.writerows(r[-1] for r in reversed(rows))
        check("CSV order never changes mappings",by_sku(packs(file))==ids)
        file.write_text(file.read_text(encoding="utf8").replace('P003,','P001,'),encoding="utf8")
        try:
            list(packs(file))
        except ValueError:
            check("conflicting ID rejected",True)
        else: raise AssertionError("conflicting product")
        small,large=(ids[k][1] for k in ("JC-MNG-250","JC-MNG-500"))
        with database(temp) as db,db.admin() as c,db.writer() as con:
            app=build(db.reader,db.writer)
            app.testing=True
            t=app.test_client()
            check("trim and case insensitive", b'Lemon Pickle' in t.get('/products?search=%20LeMoN%20').data)
            check("P003 is garlic",b'Garlic Pickle' in t.get('/product/P003').data)
            check("Mango half kilo", b'220.00' in t.get('/product/P001?variant_id='+str(large)).data)
            q=c.execute
            q("update inventory set stock=100 where variant_id=%s",(small,))
            with t.session_transaction() as s: csrf=s['csrf']
            def add(n):
                return t.post('/cart',data=dict(csrf=csrf,variant=small,qty=str(n),mode='add'))
            check("50 units accepted with sufficient stock",add(50).status_code==302)
            check("51st addition rejected",add(1).status_code==409 and q('select quantity from cart_items').fetchall()==[(50,)])
            check("limit visible at product",b'Cart limit reached' in t.get('/product/P001').data)
            check("direct 51 rejected",add(51).status_code==400)
            store=Demo(con,'localhost')
            def customer(label):
                email=label+'@example.invalid'
                pw='local demo test '+label
                store.register(label,email,pw)
                key=store.login(email,pw)
                address=store.address(key,[label,'9000000000','Sample','City','AP','521001'])
                return key,address
            a,addr=customer('Alpha')
            b,baddr=customer('Beta')
            store.add(a,small,1)
            guest=store.guest()
            store.put(guest,small,50,True)
            try:store.merge(a,guest)
            except PermissionError: pass
            check('over-limit merge retains both carts',store.items(a)=={small:1} and store.items(guest,True)=={small:50})
            store.remove(a,small)
            q('update inventory set stock=1 where variant_id=%s',(large,))
            for key in (a,b):store.add(key,large,1)
            args=[(key,uuid4(),store.quote(key),address) for key,address in [(a,addr),(b,baddr)]]
            def compete(tasks):
                gate=Barrier(2)
                def buy(job):
                    with closing(db.writer()) as connection:
                        gate.wait(8)
                        try: return Demo(connection,'localhost').checkout(*job)[0]
                        except PermissionError:return None
                with ThreadPoolExecutor(2) as pool:return list(pool.map(buy,tasks))
            result=compete(args)
            check('one order for the last pack',result.count(None)==1 and q('select count(*) from orders').fetchone()==(1,))
            loser=args[result.index(None)]
            check('losing shopper keeps the cart',store.items(loser[0])=={large:1})
            def stock(key):
                return q('select stock from inventory where variant_id=%s',(key,)).fetchone()[0]
            check('independent weights',stock(large)==0 and stock(small)==100)
            winner=args[1-result.index(None)][0]
            oid=next(x for x in result if x)
            for _ in range(2):store.transition(winner,oid,'Cancelled','Demo')
            check('two cancellation requests restore stock once',stock(large)==1)
            retry=compete([loser,loser])
            check('concurrent repeated checkout returns same ID',retry[0] and retry[0]==retry[1] and stock(large)==0)
            check('exact line snapshot',q('select weight_grams,unit_price_inr,quantity from order_items where order_id=%s',(retry[0],)).fetchall()==[(500,220,1)])
        with database(temp) as db,db.admin() as c:
            check('restart retains order and pack data',c.execute("select count(*) from orders").fetchone()==(2,) and
                  c.execute("select stock from inventory where variant_id=%s",(large,)).fetchone()==(0,))
            from bs4 import BeautifulSoup
            app=build(db.reader,db.writer)
            app.testing=True
            first,second=app.test_client(),app.test_client()
            def post(client,path,**fields):
                with client.session_transaction() as sess: fields['csrf']=sess['csrf']
                resp=client.post(path,data=fields)
                return resp
            credentials=dict(email='alpha@example.invalid',password='local demo test Alpha')
            for client in (first,second):
                client.get('/login')
                assert post(client,'/login',**credentials).status_code==302
                client.get('/account')
            check('invalid mobile number rejected',post(first,'/account',name='Alpha',phone='0000000000').status_code==422)
            check('wrong recovery password',post(first,'/account/recovery-code',current='wrong').status_code==302)
            code=BeautifulSoup(post(first,'/account/recovery-code',current=credentials['password']).data,'html.parser').select_one('#offline').text
            check('one-time recovery code issued',len(code)==43)
            third=app.test_client()
            third.get('/reset-password')
            fields=dict(email=credentials['email'],password='a new test passphrase')
            check('invalid reset code refused',post(third,'/reset-password',code='wrong',**fields).status_code==422)
            check('valid reset',post(third,'/reset-password',code=code,**fields).location=='/login')
            check('existing sessions revoked',all(c.get('/account').location=='/login' for c in (first,second)))
            third.get('/login')
            check('used recovery code refused',post(third,'/reset-password',code=code,**fields).status_code==422)
            check('old password rejected',post(third,'/login',**credentials).status_code==422)
            check('new password works',post(third,'/login',**fields).location=='/cart')
