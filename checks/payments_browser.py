"""Isolated browser check using only fictional users and an intercepted SDK URL."""
import json,os,sys,tempfile,threading,logging
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_db import database
from shop import build
from payments_test import Fixture,sign

def run():
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as temp, database(temp) as db, sync_playwright() as playwright:
        api=Fixture()
        app=build(db.reader,db.writer,gateway=api)
        browser=playwright.chromium.launch(executable_path=os.getenv('DEMO_CHROMIUM'))
        with make_server('127.0.0.1',0,app,threaded=True) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                for width in [390,1366]:
                    root='http://127.0.0.1:'+str(server.server_port)
                    page=browser.new_page(viewport={'width':width,'height':840})
                    page.set_default_timeout(15000)
                    errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    def sdk(route):
                        order=list(api.orders)[-1]
                        pid='pay_'+order.split('_')[1]
                        response=dict(razorpay_order_id=order,razorpay_payment_id=pid,
                                      razorpay_signature=sign((order+'|'+pid).encode()))
                        route.fulfill(content_type='application/javascript',body="""
                        window.Razorpay=class {
                          constructor(options){ this.config=options; }
                          on(name,cb){ this.failed=cb; }
                          open(){
                            window.args=this.config;
                            if (!window.attempted) {
                              window.attempted=true;
                              this.failed(); this.config.modal.ondismiss(); return;
                            }
                            this.config.handler("""+json.dumps(response)+""");
                          }
                        };""")
                    page.route('https://checkout.razorpay.com/v1/checkout.js',sdk)
                    def fill(**fields):
                        for k,v in fields.items():page.locator('[name='+k+']').first.fill(v)
                    def click(name):page.get_by_text(name,exact=True).first.click()
                    page.goto(root+'/register')
                    fill(name='Shopper',email='pay'+str(width)+'@example.invalid',password='fictional browser shopper')
                    click('Continue')
                    page.goto(root+'/product/P006')
                    click('Add to cart')
                    page.locator('a[data-bag]:visible').first.click()
                    click('Checkout')
                    page.select_option('[name=method]','Razorpay')
                    with db.admin() as conn:
                        conn.execute("update coupons set value=100 where code='JAADI10'")
                    fill(coupon='JAADI10')
                    click('Apply')
                    page.get_by_text('Your coupon covers the entire total.',exact=False).wait_for()
                    assert page.locator('[name=method]').input_value()=='COD'
                    assert page.locator('option[value=Razorpay]').evaluate('o => o.disabled'), page.locator('[name=method]').inner_html()
                    assert page.locator('#place-order').inner_text()=='Place demo order'
                    click('Clear')
                    page.wait_for_function("!document.querySelector('[value=Razorpay]').disabled")
                    print('PASS free checkout excludes Razorpay until coupon cleared',width)
                    with db.admin() as conn:
                        conn.execute("update coupons set value=10 where code='JAADI10'")
                    page.select_option('[name=method]','Razorpay')
                    fill(coupon='JAADI10')
                    click('Apply')
                    page.get_by_text('Coupon applied.',exact=True).wait_for()
                    fill(name='Shopper',phone='9000000000',street='Fictional',city='Test',state='AP',pin='521001')
                    click('Continue to Razorpay')
                    click('Pay with Razorpay')
                    assert page.evaluate('window.args.amount')==16200
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert page.locator('#pay-now').is_enabled()
                    api.captured(list(api.orders)[-1])
                    click('Pay with Razorpay')
                    page.wait_for_url('**/order/*')
                    assert 'Razorpay test · Paid' in page.locator('.payment-note').inner_text()
                    assert not errors,errors
                    print('PASS coupon, dismissal, retry and verified receipt with mock provider',width)
                    page.close()
            finally:
                server.shutdown()
                browser.close()
if __name__=='__main__':run()
