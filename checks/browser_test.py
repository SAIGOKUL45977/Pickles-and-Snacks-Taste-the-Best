import os
from playwright.sync_api import sync_playwright
def exercise_all(writer,app):
 with sync_playwright() as p:
  b=p.chromium.launch(executable_path=os.getenv('DEMO_CHROMIUM'))
  from storefront_browser import exercise as storefront_checks
  storefront_checks(b,"http://127.0.0.1:5058")
  for w in (1366,390):
   t=b.new_page(viewport={'width':w,'height':840})
   t.set_default_timeout(12000)
   t.goto('http://127.0.0.1:5058/')
   def fit(): t.wait_for_load_state('load'); t.evaluate('document.fonts.ready'); assert t.evaluate('document.documentElement.scrollWidth<=innerWidth'),t.url
   fit()
   t.get_by_text('Shop now').click();fit()
   t.locator('.grid [data-product][href^="/product/P006"]').click();fit()
   t.get_by_text('500 g',exact=True).click()
   t.get_by_text('Add to cart').click();t.locator('a[data-bag]:visible').first.click();fit()
   assert '330' in t.locator('main').inner_text()
   assert t.locator("#basket > button[hidden]").is_hidden()
   qty=t.locator('#basket input[type=number]')
   qty.fill('2')
   assert t.locator('#quantity-note').is_visible() and not t.locator('.cart-total [data-saved]').is_visible()
   print('PASS stale total hidden',w)
   t.get_by_text('Sign in to checkout').click()
   t.get_by_text('Create account').click()
   for k,v in dict(name='Example',email=f'b{w}@example.invalid',password='fictional account 123456').items():t.locator('[name='+k+']').fill(v)
   t.get_by_text('Continue').click()
   preview=t.locator('.guest')
   assert '500 g × 2' in preview.inner_text() and '660.00' in preview.inner_text()
   assert 'Your cart is empty' not in t.locator('main').inner_text()
   fit()
   print('PASS guest pack preview',w)
   t.get_by_text('Discard guest cart').click()
   assert '500 g × 2' in preview.inner_text()
   fit()
   t.get_by_text('Keep guest items').click()
   assert '500 g × 2' in preview.inner_text()
   print('PASS cancel guest discard',w)
   t.get_by_text('Merge carts').click()
   assert qty.input_value()=='2' and '660.00' in t.locator('main').inner_text()
   print('PASS guest quantity survives sign-in and merge',w)
   qty.fill('3')
   qty.press('Enter')
   t.get_by_text('Cart updated.').wait_for()
   assert qty.input_value()=='3'
   print('PASS Enter saves without removal',w)
   qty.fill('2')
   t.get_by_text('Checkout',exact=True).click();fit()
   assert '500 g × 2' in t.locator('main').inner_text() and 'Total ₹660.00' in t.locator('main').inner_text()
   print('PASS direct checkout uses edited quantity',w)
   for k,v in dict(name='Example',phone='9000000000',street='Test St',city='City',state='AP',pin='521001').items():t.locator('[name='+k+']').fill(v)
   assert t.locator('#place-order').bounding_box()['y']-t.locator('.order-total').bounding_box()['y']-t.locator('.order-total').bounding_box()['height']<20
   if w==1366:assert t.locator('.order-review').bounding_box()['x']>t.locator('.order-card').first.bounding_box()['x']
   print('PASS summary and submit layout',w)
   t.get_by_text('Place demo order').click();fit()
   assert t.locator('h1').inner_text()=='Confirmed'
   assert 'Pay ₹660.00 on delivery' in t.locator('.payment-note').inner_text()
   receipt=t.url
   assert t.locator('.history li').count()==1
   t.locator('.reference summary').click()
   assert t.locator('.reference code').inner_text()==receipt.split('/')[-1]
   t.locator('.reference summary').click()
   def capture(label):
    if os.getenv('JAADI_QA_OUTPUT'):
     t.evaluate('document.fonts.ready')
     t.screenshot(path=os.path.join(os.environ['JAADI_QA_OUTPUT'],label+str(w)+'.png'))
   capture('receipt')
   t.locator('.back-orders').click();fit()
   assert '500 g × 2' in t.locator('article.purchase').inner_text()
   assert t.locator('.purchase img').evaluate('(i)=>i.complete && i.naturalWidth>0')
   capture('history')
   t.locator('.order-filters').get_by_text('Active',exact=True).click();fit()
   t.locator('.purchase a').click()
   assert t.url==receipt
   print('PASS pack image, full reference and active order link',w)
   t.get_by_text('Cancel order').click();fit()
   t.get_by_text('Keep order').click()
   assert t.locator('h1').inner_text()=='Confirmed'
   print('PASS keep original order',w)
   t.get_by_text('Cancel order').click()
   t.get_by_text('Confirm cancellation').click();fit()
   assert t.locator('h1').inner_text()=='Cancelled'
   assert t.locator('.history li b').all_text_contents()==['Cancelled','Confirmed']
   assert not t.locator('.arrival').count()
   t.locator('.back-orders').click()
   t.locator('.order-filters').get_by_text('Active',exact=True).click()
   t.get_by_text('No active orders').wait_for()
   t.locator('.order-filters').get_by_text('Cancelled',exact=True).click()
   assert 'No payment due' in t.locator('.purchase').inner_text()
   t.locator('.purchase a').click();fit()
   assert t.url==receipt
   print('PASS filter, cancellation history and payment state',w)
   print('PASS browser guest to cancelled order',w)
  from owner_browser import exercise
  exercise(b)
  from account_browser import exercise as account_checks
  account_checks(b)
  from auto_browser import check_auto
  from scheduler import Scheduler
  with Scheduler(writer,interval=.25) as worker:
   app.extensions['box_worker']=worker
   check_auto(b,worker)
  b.close()
