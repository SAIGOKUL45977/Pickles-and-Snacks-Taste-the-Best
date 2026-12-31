"""Read-only history checks with synthetic status changes in disposable PostgreSQL."""
from contextlib import closing
from uuid import uuid4
from bs4 import BeautifulSoup
from extensions import Demo

def exercise(writer, fixture, app):
    def check(label, ok):
        if not ok:
            raise AssertionError(label)
        print('PASS',label)

    path='/account/points'
    check('guest sign-in required',app.test_client().get(path).location=='/login')
    with closing(writer()) as db:
        d=Demo(db,'localhost')
        def shopper(name):
            email=name+'@example.invalid'
            password='sample loyalty password'
            d.register(name,email,password)
            key=d.login(email,password)
            client=app.test_client()
            with client.session_transaction() as session:
                session.update(auth=key.hex(),csrf='sample')
            return client,key
        a,key=shopper('One')
        b,other=shopper('Two')
        def history(url=path,client=a):
            response=client.get(url)
            assert response.status_code==200
            return BeautifulSoup(response.data,'html.parser')
        check('empty ledger', 'No points yet' in history().text)
        check('no caching',a.get(path).headers.get('Cache-Control')=='no-store')
        check('read only',a.post(path,data={'csrf':'sample','points':'100'}).status_code==405)
        address=d.address(key,['One','9000000000','Sample','Example','AP','521001'])
        def order(sku='AVK-250'):
            variant=db.execute("select variant_id from product_variants where sku=%s",('JC-'+sku,)).fetchone()[0]
            d.add(key,variant,1)
            return d.checkout(key,uuid4(),d.quote(key),address,'UPI')[0]
        def settle(oid,state):
            # Fixture only. Simulate a settled delivery or a later imported refund.
            with fixture.transaction():
                fixture.execute("update orders set status='Delivered' where order_id=%s",(oid,))
                fixture.execute("update payments set state=%s where order_id=%s",(state,oid))
            with db.transaction():
                d._after(oid)
                d._after(oid)
        oid=order()
        check('paid before delivery earns nothing',not history().select('.ledger li'))
        settle(oid,'paid')
        page=history()
        check('one award for repeated processing',[e.text for e in page.select('.award')]==['+1'])
        check('account balance','1 point' in history('/account').select_one('.points-card').text)
        check('local date and receipt','IST' in page.text and page.select_one('.ledger a')['href']=='/order/'+oid)
        check('other customer cannot query ledger',oid not in history(path+'?user_id='+str(d.identity(key)),b).text)
        check('other customer cannot open receipt',b.get('/order/'+oid).status_code==404)
        check('separate balances','0 points' in history('/account',b).text)
        settle(oid,'refunded')
        page=history()
        check('one negative entry for repeated refund',[e.text for e in page.select('.reversal')]==['-1'])
        check('balance restored and history retained','0 points' in page.text and len(page.select('.ledger li'))==2)
        check('reversal first',page.select_one('.ledger li strong').text=='Refund reversal')
        small=order('MIX-100')
        settle(small,'paid')
        check('under 100 earns nothing',small not in history().text)
        for _ in range(9):
            settle(order(),'paid')
        page=history()
        older=history(path+'?page=2')
        check('ten entries per page',len(page.select('.ledger li'))==10 and len(older.select('.ledger li'))==1)
        check('older page retains full balance','9 points' in older.text and '9 points' in page.text)
        check('oldest entry preserved',older.select_one('.ledger a').text==oid and older.select_one('.award').text=='+1')
        check('invalid page',a.get(path+'?page=-1').status_code==400)
        check('no extra page',a.get(path+'?page=3').status_code==404)
        check('another customer has no page two',b.get(path+'?page=2').status_code==404)
