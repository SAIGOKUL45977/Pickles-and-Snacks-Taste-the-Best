"""Guest decisions on a temporary fixture, without JavaScript."""
from bs4 import BeautifulSoup

def exercise(app,c):
    app.testing=True
    t=app.test_client()
    def check(name,condition):
        assert condition,name
        print('PASS',name)
    def post(path,**fields):
        with t.session_transaction() as s:
            fields['csrf']=s['csrf']
        return t.post(path,data=fields)
    def page(path='/cart'):
        return BeautifulSoup(t.get(path).data,'html.parser')
    def ask():
        r=post('/merge',answer='no')
        return page(r.location).select_one('.guest input[name=check]')['value']
    def add(n):
        assert post('/cart',variant=v,mode='add',qty=n).status_code==302
    credentials=dict(email='guest@example.invalid',password='fictional guest password')
    v=t.get('/api/inventory/P006').json['variant_id']
    add(1)
    post('/register',name='Test',**credentials)
    p=page()
    check('preview replaces empty state','250 g × 1' in p.text and '180.00' in p.text and 'cart is empty' not in p.text)
    check('invalid choice fails closed',post('/merge',answer='unknown').status_code==400 and page().select_one('.guest'))
    check('discard requires prior confirmation',post('/merge',answer='discard').status_code==400)
    key=ask()
    post('/merge',answer='cancel')
    check('cancel invalidates confirmation',post('/merge',answer='discard',check=key).status_code==400 and page().select_one('.guest'))
    post('/merge',answer='yes')
    check('one merge only',post('/merge',answer='yes').status_code==403 and page().select_one('#basket input[type=number]')['value']=='1')
    def returning(n):
        post('/logout')
        page()
        add(n)
        post('/login',**credentials)
        return page()
    p=returning(2)
    check('matching packs show combined quantity','1 in account + 2 guest = 3' in p.text)
    check('account total separate','180.00' in p.select_one('#basket').text and '360.00' in p.select_one('.guest').text)
    key=ask()
    c.execute("update cart_items set quantity=3 where cart_id in (select id from carts where guest_digest is not null and state='open')")
    post('/merge',answer='discard',check=key)
    check('changed guest basket needs fresh consent','250 g × 3' in page().text)
    key=ask()
    post('/merge',answer='discard',check=key)
    p=page()
    check('discard preserves account',not p.select_one('.guest') and p.select_one('#basket input[type=number]')['value']=='1')
    check('guest lines deleted',c.execute("select count(*) from cart_items join carts on carts.id=cart_id where guest_digest is not null").fetchone()==(0,))
    p=returning(12)
    check('combined shortage disables merge',p.select_one('.guest button[value=yes][disabled]'))
    post('/merge',answer='yes')
    p=page()
    check('rejected merge keeps both','250 g × 12' in p.text and p.select_one('#basket input[type=number]')['value']=='1')
    c.execute("update carts set expires_at=now() where guest_digest is not null")
    check('expired source clears prompt',not page().select_one('.guest'))
