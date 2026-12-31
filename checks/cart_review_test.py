"""Cart form tests on disposable PostgreSQL. No JavaScript required."""
from bs4 import BeautifulSoup
from werkzeug.datastructures import MultiDict

def exercise(app, db):
    t=app.test_client()
    def check(label,ok):
        if not ok: raise AssertionError(label)
        print('PASS',label)
    def form():
        soup=BeautifulSoup(t.get('/cart').data,'html.parser')
        return {el['name']:el['value'] for el in soup.select('#basket input')}
    def submit(data):
        return t.post('/cart/review',data=data)
    t.get('/')
    with t.session_transaction() as s: csrf=s['csrf']
    t.post('/register',data=dict(csrf=csrf,name='Example',email='sample@example.invalid',
                                 password='sample fictitious password'))
    t.get('/cart')
    with t.session_transaction() as s: csrf=s['csrf']
    keys=[str(r[0]) for r in db.execute(
        "select variant_id from product_variants where sku in ('JC-AVK-500','JC-MIX-100') order by variant_id")]
    for key in keys:
        assert t.post('/cart',data=dict(csrf=csrf,mode='add',variant=key,qty=1)).status_code==302
    a,b=['qty_'+key for key in keys]
    initial=form()
    edited=dict(initial,action='checkout')
    edited[a]=edited[b]='2'
    check('missing CSRF rejected',submit(dict(edited,csrf='')).status_code==403)
    def unchanged(label,data):
        check(label,submit(data).location=='/cart' and form()==initial)
    for bad in ['0','-1','1.5','','abc','1000','13']:
        unchanged('reject quantity '+repr(bad),{**edited,b:bad})
    unchanged('missing line',{k:v for k,v in edited.items() if k!=a})
    unchanged('extra line',dict(edited,qty_other='1'))
    duplicate=MultiDict(edited)
    duplicate.add(a,'3')
    unchanged('duplicate quantity',duplicate)
    db.execute('update inventory set stock=0 where variant_id=%s',(keys[1],))
    unchanged('unavailable line rolls back first edit',edited)
    unchanged('revalidate unchanged quantities',dict(initial,action='checkout'))
    db.execute('update inventory set stock=12 where variant_id=%s',(keys[1],))
    check('direct submit saves both lines',submit(edited).location=='/checkout' and form()[a]==form()[b]=='2')
    check('new quote for both packs','Total ₹820.00' in t.get('/checkout').get_data(as_text=True))
    initial=form()
    unchanged('stale tab blocked',{**edited,a:'5'})
    remove={**initial,a:'3',b:'', 'action':'remove_'+keys[1]}
    check('remove preserves other changes',submit(remove).location=='/cart' and form()[a]=='3' and b not in form())
    initial=form()
    unchanged('old tab cannot recreate removed item',dict(edited,action='save'))
    check('no order placed by review',db.execute('select count(*) from orders').fetchone()==(0,))
