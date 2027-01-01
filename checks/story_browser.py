"""Exercise customer navigation and an owner role switch in two tabs on an isolated copy."""
import logging, os, secrets, sys, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_db import database
from shop import build

def run():
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    base='http://localhost:5058'
    setup=secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory() as tmp, database(tmp) as db, sync_playwright() as pw:
        app=build(db.reader,db.writer,setup=setup)
        with make_server('127.0.0.1',5058,app,threaded=True) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            b=pw.chromium.launch(executable_path=os.environ.get('DEMO_CHROMIUM'))
            try:
                t=b.new_context().new_page()
                t.set_default_timeout(15000)
                errors=[]
                t.on('pageerror',lambda e:errors.append(str(e)))
                t.on('response',lambda r:errors.append(r.url) if r.status>=400 else None)
                for width in (1366,390,320,768,1024):
                    t.set_viewport_size({'width':width,'height':880})
                    t.goto(base+'/')
                    assert t.locator('#store-links a').all_text_contents()==['Shop all','Pantry Boxes','Our Story']
                    if t.locator('.nav-switch summary').is_visible():t.locator('.nav-switch summary').click()
                    t.locator('#store-links a[href="/our-story"]').click()
                    t.wait_for_url('**/our-story')
                    t.evaluate('document.fonts.ready')
                    assert t.locator('h1').count()==1 and t.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    assert t.locator('.story img').evaluate_all('images=>images.length===3 && images.every(i=>i.complete && i.naturalWidth)')
                    if os.getenv('JAADI_QA_OUTPUT'):
                        t.screenshot(full_page=True,path=os.path.join(os.environ['JAADI_QA_OUTPUT'],f'story{width}.png'))
                    t.locator('.story-end a').click()
                    t.wait_for_url('**/products')
                    print('PASS story navigation, images and viewport',width)
                for cat,diet in [('Pickles','Veg'),('Pickles','Non-Veg'),('Snacks','All diets')]:
                    t.locator('select[name=category]').select_option(label=cat)
                    t.locator('select[name=food_type]').select_option(label=diet)
                    t.locator('.pantry-search button').click()
                    cards=t.locator('.products article')
                    assert cards.count()>0
                    if cat=='Pickles':assert set(cards.locator('.mark').all_text_contents())=={diet}
                    else:assert t.locator('h1').inner_text()=='Snacks'
                    print('PASS category selection',cat,diet)
                assert not errors,errors
                t.goto(base+'/register')
                for k,v in dict(name='Test',email='order@example.invalid',password='a fictional password').items():
                    t.locator('[name='+k+']').fill(v)
                t.get_by_text('Continue',exact=True).click()
                t.goto(base+'/product/P006')
                t.locator('.buy button').click()
                t.locator('a[data-bag]:visible').first.click()
                t.get_by_text('Checkout',exact=True).click()
                for k,v in dict(name='Test',phone='9000000000',street='Fictional',city='Test',state='AP',pin='521001').items():
                    t.locator('[name='+k+']').first.fill(v)
                t.get_by_text('Place demo order',exact=True).click()
                t.locator('.back-orders').click()
                t.locator('.purchase').wait_for()
                t.get_by_role('link',name='Order again',exact=False).click()
                for width in (390,1366):
                    t.set_viewport_size({'width':width,'height':850})
                    t.get_by_text('Add 1 pack to cart',exact=True).wait_for()
                    assert t.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    if os.getenv('JAADI_QA_OUTPUT'):
                        t.screenshot(path=os.path.join(os.environ['JAADI_QA_OUTPUT'],f'repeat{width}.png'))
                t.get_by_text('Add 1 pack to cart',exact=True).click()
                t.wait_for_url('**/cart')
                assert 'Added 1 pack' in t.locator('body').inner_text()
                t.goto(base+'/my-orders')
                assert t.locator('article.purchase').count()==1
                print('PASS order again from history only adds to cart')
                admin=t.context.new_page()
                admin.set_default_timeout(15000)
                admin.goto(base+'/admin/login')
                assert 'every tab' in admin.locator('body').inner_text()
                cdp=admin.context.new_cdp_session(admin)
                cdp.send('WebAuthn.enable')
                cdp.send('WebAuthn.addVirtualAuthenticator',{'options':{'protocol':'ctap2','transport':'internal','hasResidentKey':True,'hasUserVerification':True,'isUserVerified':True,'automaticPresenceSimulation':True}})
                admin.locator('[name=setup]').fill(setup)
                admin.get_by_text('Create passkey').click()
                admin.wait_for_selector('#offline')
                admin.get_by_text('I saved the code').click()
                admin.get_by_text('Sign in with passkey').click()
                admin.wait_for_url('**/admin/dashboard')
                t.wait_for_url(base+'/')
                assert 'Browse only' in t.locator('body').inner_text() and not t.locator('.purchase,a[href="/my-orders"]').count()
                print('PASS previous Orders tab switches to a clean owner preview')
                admin.locator('a.sale').first.click()
                admin.locator('.order-info:visible').wait_for()
                assert 'Fictional' in admin.locator('.order-info:visible').inner_text()
                print('PASS dashboard order opens matching details')
                for width in (1366,390,320,768):
                    admin.set_viewport_size({'width':width,'height':880})
                    for label in ['Full table','Compact']:
                        admin.get_by_role('button',name=label,exact=True).click()
                        assert admin.evaluate('document.documentElement.scrollWidth<=innerWidth')
                        if label=='Compact' and width<740:
                            assert admin.locator('.list-scroll').evaluate('n=>n.scrollWidth<=n.clientWidth')
                        assert admin.locator('select[name=target]').count()==1
                        if os.getenv('JAADI_QA_OUTPUT'):
                            admin.screenshot(path=os.path.join(os.environ['JAADI_QA_OUTPUT'],f'{label.replace(" ","")}{width}.png'),full_page=True)
                    print('PASS admin order layouts',width)
                admin.set_viewport_size({'width':390,'height':880})
                admin.select_option('.order-edit select','Processing')
                admin.locator('.order-edit button').click()
                admin.locator('.entry .tag',has_text='Processing').wait_for()
                assert admin.locator('[data-layout=compact]').get_attribute('aria-pressed')=='true'
                print('PASS mobile compact layout saves the next step and retains layout')
                admin.set_viewport_size({'width':1366,'height':900})
                admin.get_by_text('Logout',exact=True).first.click()
                t.locator('a[data-bag]:visible').first.wait_for()
                assert not t.locator('a[href="/admin/dashboard"]').count()
                assert not errors,errors
                print('PASS logout clears the old owner preview in the other tab')
            finally:
                b.close()
                server.shutdown()
if __name__=='__main__':run()
