"""Cross-check both order views against a single isolated PostgreSQL transaction history."""
from uuid import uuid4
from secrets import token_bytes
from bs4 import BeautifulSoup
from extensions import Demo

def exercise(writer,db,app):
    q=db.execute
    def check(title,value):
        assert value,title
        print('PASS',title)
    def post(c,url,**data):
        with c.session_transaction() as s:data['csrf']=s['csrf']
        return c.post(url,data=data)
    def html(c,path):
        res=c.get(path)
        assert res.status_code==200,(path,res.status_code)
        return BeautifulSoup(res.data,'html.parser')
    customer,other,admin=[app.test_client() for _ in range(3)]
    for i,c in enumerate([customer,other]):
        c.get('/')
        assert post(c,'/register',name='Customer',email=f'sample{i}@example.invalid',password='fictional demo shopper').status_code==302
        c.get('/cart')
    owner=q("select user_id from users where account_role='owner'").fetchone()[0]
    k=q("insert into passkeys(user_id,credential_id,public_key,rp_id,label) values(%s,%s,%s,'localhost','Fixture') returning id",(owner,token_bytes(16),token_bytes(32))).fetchone()[0]
    with writer() as conn:
        key=Demo(conn,'localhost')._issue(owner,'owner',k)
    with admin.session_transaction() as s:s.update(owner=key.hex(),csrf='local-owner')
    admin.get('/admin/dashboard')
    variant=customer.get('/api/inventory/P006').json['variant_id']
    stock=lambda:q('select stock from inventory where variant_id=%s',(variant,)).fetchone()[0]
    def order(n):
        assert post(customer,'/cart',mode='add',variant=variant,qty=n).status_code==302
        ref=html(customer,'/checkout').select_one('[name=ref]')['value']
        res=post(customer,'/checkout',ref=ref,method='COD',name='Test',phone='9000000000',street='Example St',city='Example',state='AP',pin='521001')
        assert res.status_code==302 and res.location.startswith('/order/')
        return res.location
    receipt=order(2)
    oid=receipt.split('/')[-1]
    label=html(customer,'/my-orders').select_one('.purchase h2').get_text(strip=True)
    check('customer-visible order label finds the same owner row',html(admin,'/admin/orders?q='+label.replace('#','%23')).select_one('[name=oid]')['value']==oid)
    check('same customer name does not grant receipt access',other.get(receipt).status_code==404 and not html(other,'/my-orders').select('article.purchase'))
    check('owner preview cannot access a customer receipt or order history',admin.get(receipt).status_code==403 and admin.get('/my-orders').status_code==403)
    check('owner preview has no cart forms',not html(admin,'/products').select('[action="/cart"]'))
    check('owner preview has story and no private links',not html(admin,'/our-story').select('a[href="/my-orders"],a[href="/cart"]'))
    check('customer cannot update orders',post(customer,'/admin/orders',oid=oid,target='Cancelled').status_code==403)
    def update(target):
        res=post(admin,'/admin/orders',target=target,oid=oid,event=uuid4())
        assert res.status_code==302
    for status in ['Confirmed','Processing','Shipped','Delivered']:
        if status!='Confirmed':update(status)
        row=html(admin,'/admin/orders').select_one('.entry')
        card=html(customer,'/my-orders').select_one('.purchase')
        detail=html(customer,receipt)
        check('order, amount, stock and timeline agree at '+status,
              status in row.text and status in card.text and detail.select_one('.history li b').text==status
              and all('360.00' in el.text for el in (row,card,detail)) and stock()==10)
    check('uncollected COD excluded from revenue', '₹0.00' in html(admin,'/admin/dashboard').select('.metrics strong')[-1].text)
    update('capture');update('capture')
    check('COD collection counted once in receipt and dashboard','Demo payment received' in html(customer,receipt).text
          and '₹360.00' in html(admin,'/admin/dashboard').select('.metrics strong')[-1].text)
    receipt=order(1)
    oid=receipt.split('/')[-1]
    challenge=BeautifulSoup(post(customer,receipt,action='review').data,'html.parser').select_one('[name=check]')['value']
    update('Processing')
    res=post(customer,receipt,action='confirm',check=challenge)
    check('stale cancellation returns a helpful conflict without restocking',res.status_code==409 and b'View updated order' in res.data and stock()==9)
    update('Cancelled');update('Cancelled')
    check('owner cancellation restores once and customer sees no payment due',stock()==10 and 'No payment due' in html(customer,receipt).text)
    again=receipt+'/again'
    def preview():
        return html(customer,again).select_one('[name=revision]')['value']
    check('repeat needs the original shopper',other.get(again).status_code==404 and post(other,again,revision=preview()).status_code==404 and admin.get(again).status_code==403 and post(admin,again).status_code==403)
    check('repeat requires CSRF',customer.post(again,data={'revision':preview()}).status_code==403)
    counts=lambda:q("select (select count(*) from orders),(select count(*) from payments),(select sum(quantity) from cart_items)").fetchone()
    before=counts()
    rev=preview()
    q('update product_variants set price_inr=190 where variant_id=%s',(variant,))
    check('price change forces another review',post(customer,again,revision=rev).location==again and counts()==before and '190.00' in html(customer,again).text)
    rev=preview()
    post(customer,'/cart',mode='add',variant=variant,qty=2)
    check('existing cart retained after stale repeat',post(customer,again,revision=rev).location==again and counts()[2]==2)
    rev=preview()
    check('reorder adds only requested quantity to existing cart',post(customer,again,revision=rev,qty=45).location=='/cart' and counts()[2]==3)
    check('duplicate repeat leaves quantities, orders, payments and stock unchanged',post(customer,again,revision=rev).location==again and counts()==(*before[:2],3) and stock()==10)
    rev=preview()
    q('update inventory set stock=3 where variant_id=%s',(variant,))
    check('insufficient stock blocks repeat',post(customer,again,revision=rev).location==again and counts()[2]==3 and 'Skipped' in html(customer,again).text)
    q('update inventory set stock=10 where variant_id=%s',(variant,))
    another=customer.get('/api/inventory/P002').json['variant_id']
    post(customer,'/cart',mode='add',variant=another,qty=2)
    again=order(1)+'/again'
    q('update product_variants set is_active=false where variant_id=%s',(another,))
    check('archived pack skipped, remaining quantities preserved','Skipped' in html(customer,again).text and post(customer,again,revision=preview()).location=='/cart' and counts()[2]==4 and stock()==6)
