"""Form fallback and quote-only checks on a disposable database."""
from bs4 import BeautifulSoup

def exercise(app,db):
    app.testing=True
    client=app.test_client()
    def check(label,condition):
        if not condition:raise AssertionError(label)
        print('PASS',label)
    def post(url,data,partial=False):
        with client.session_transaction() as s:csrf=s['csrf']
        return client.post(url,data=dict(data,csrf=csrf),
                           headers={'X-Checkout-Quote':'1'} if partial else {})
    def html(response):
        assert response.status_code==200,response.status_code
        return BeautifulSoup(response.data,'html.parser')
    client.get('/')
    post('/register',dict(name='Test',email='checkout@example.invalid',password='sample fictitious password'))
    pack=db.execute("select variant_id from product_variants where sku='JC-AVK-500'").fetchone()[0]
    client.get('/cart')
    post('/cart',dict(variant=pack,qty=1,mode='add'))
    draft=dict(name='Someone else',phone='8000000000',street='Sample Road',city='Sample City',state='AP',pin='521002')
    for i in range(2):
        post('/account/addresses/new',dict(draft,street='Saved '+str(i)))
    page=html(client.get('/checkout'))
    def ref():return page.select_one('[name=ref]')['value']
    def counts():
        return [db.execute('select count(*) from '+table).fetchone()[0] for table in
                ('addresses','orders','payments','coupon_redemptions')]
    initial=counts()
    check('two saved addresses',initial[0]==2)
    old=ref()
    saved=page.select('#saved option')[1]['value']
    settings=dict(draft,method='Card',result='cancelled',remember='yes',saved='')
    for action,code,total in [('apply','jaadi10','297'),('apply','BAD','297'),('clear','BAD','330')]:
        page=html(post('/checkout',dict(settings,ref=ref(),coupon_action=action,coupon=code)))
        check('fallback fields '+action+code,all(page.select_one('[name='+k+']')['value']==v for k,v in draft.items()))
        check('fallback choices '+action+code,page.select_one('[name=remember][checked]') and
              page.select_one('#saved option[selected]')['value']=='' and
              all(page.select_one('[name='+k+'] option[selected]').text==settings[k] for k in ('method','result')))
        check('server quote '+action+code,'Total ₹'+total+'.00' in page.text)
    check('previous review rejected',post('/checkout',dict(settings,ref=old)).status_code==409)
    page=html(post('/checkout',dict(settings,saved=saved,ref=ref(),coupon_action='apply',coupon='JAADI10')))
    check('nondefault saved address preserved',page.select_one('#saved option[selected]')['value']==saved)
    data=dict(ref=ref(),coupon_action='clear',coupon='JAADI10')
    check('missing form token rejected',client.post('/checkout',data=data).status_code==403)
    check('ambiguous codes rejected',post('/checkout',dict(data,coupon=['BAD','JAADI10'])).status_code==400)
    response=post('/checkout',data,True)
    page=html(response)
    check('partial response excludes delivery details',response.headers['X-Checkout-Quote']=='1' and
          not page.select('#contact,#saved') and 'Sample Road' not in page.text and 'Saved 1' not in page.text)
    with client.session_transaction() as s:
        check('draft absent from session',draft['street'] not in str(s) and draft['phone'] not in str(s))
    check('no checkout side effects',initial==counts())
    page=html(post('/checkout',dict(ref=ref(),coupon_action='apply',coupon='JAADI10'),True))
    result=post('/checkout',dict(draft,ref=ref(),method='COD',result='success'))
    check('discounted order after edits',result.location.startswith('/order/') and '₹297.00' in html(client.get(result.location)).text)
    check('only one redemption and no new saved address',counts()==[2,1,1,1])
