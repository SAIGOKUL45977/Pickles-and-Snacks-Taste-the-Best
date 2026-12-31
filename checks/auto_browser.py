def check_auto(browser, worker):
    import time
    page=browser.new_page(viewport={'width':390,'height':850})
    page.set_default_timeout(5000)
    base='http://localhost:5058'
    page.goto(base+'/login')
    page.locator('[name=email]').fill('book390@example.invalid')
    page.locator('[name=password]').fill('sample account fixture')
    page.get_by_text('Continue').click()
    end=time.monotonic()+6
    while 'due cycles' not in worker.status() and time.monotonic()<end:
        time.sleep(.05)
    page.goto(base+'/subscriptions')
    page.get_by_text('View box order').first.click()
    assert '/order/BOX-' in page.url and 'Fictional Street' in page.locator('main').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('PASS automatic box order from mobile history')
    page.close()
