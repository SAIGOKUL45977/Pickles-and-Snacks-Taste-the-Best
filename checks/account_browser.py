def exercise(browser):
    for width in (390,1366):
        page=browser.new_page(viewport=dict(width=width,height=850))
        page.set_default_timeout(5000)
        base='http://localhost:5058'
        def click(text):
            if text in ('Pantry Boxes','Logout') and page.locator('.nav-switch').is_visible():
                page.locator('.nav-switch summary').click()
            page.locator('.bottom a[href="/account"]:visible, .utilities a[href="/account"]:visible').first.click() if text=='Account' else page.get_by_text(text,exact=True).first.click()
        def fill(**kwargs):
            for field,value in kwargs.items():
                page.locator('[name="'+field+'"]').fill(value)
        def check(label):
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            print('PASS',label,width)
        page.goto(base+'/register')
        fill(name='Tester',email=f'book{width}@example.invalid',password='sample account fixture')
        click('Continue')
        click('Account')
        click('View points history →')
        assert 'No points yet' in page.locator('body').inner_text()
        check('empty points history')
        click('← My account')
        fill(name='Demo Customer',phone='9000000000')
        click('Save profile')
        click('Add address')
        assert page.locator('[name=name]').input_value()=='Demo Customer'
        assert page.locator('[name=phone]').input_value()=='9000000000'
        check('saved profile prefills form')
        fill(street='Fictional Street',city='Example',state='AP',pin='521001')
        click('Save address')
        assert 'DEFAULT' in page.locator('main').inner_text()
        check('first address default')
        page.goto(base+'/product/P006')
        click('Add to cart')
        page.locator('a[data-bag]:visible').first.click(); click('Checkout')
        assert page.locator('#contact').is_hidden()
        # The owner scenario can reprice this pack earlier in the same run.
        from decimal import Decimal
        subtotal=Decimal(page.locator('#quote strong').inner_text().split('Total ₹')[1])
        discounted=f"{subtotal*Decimal('0.90'):.2f}"
        original=f"{subtotal:.2f}"
        fill(coupon='JAADI10')
        click('Apply')
        page.get_by_text('Coupon applied.',exact=True).wait_for()
        assert page.locator('#contact').is_hidden() and page.locator('#saved').input_value()
        check('coupon keeps saved address')
        page.locator('#saved').select_option('')
        draft=dict(name='Another shopper',phone='8000000000',street='Sample Lane',city='Example',state='AP',pin='521002')
        fill(**draft)
        page.locator('[name=remember]').check()
        assert page.locator('[name=method] option[value=Razorpay]').evaluate('option => option.disabled')
        assert page.locator('[name=result]').count()==0
        for button,code,info,total in [('Apply','WRONG','Coupon unavailable. JAADI10 is still applied.',discounted),
                                       ('Clear','','Coupon cleared.',original),
                                       ('Apply','INVALID','Coupon unavailable. No discount applied.',original),
                                       ('Apply','JAADI10','Coupon applied.',discounted)]:
            old=page.locator('[name=ref]').input_value()
            fill(coupon=code)
            click(button)
            page.get_by_text(info,exact=True).wait_for()
            assert old!=page.locator('[name=ref]').input_value()
            assert 'Total ₹'+total in page.locator('#quote').inner_text(),(total,page.locator('#quote').inner_text())
            assert page.locator('[name=remember]').is_checked()
            assert page.locator('#saved').input_value()==''
            for key,value in dict(draft,method='COD').items():
                assert page.locator('[name='+key+']').input_value()==value
            check('draft retained '+info)
        page.select_option('[name=method]','COD')
        click('Clear')
        page.get_by_text('Coupon cleared.',exact=True).wait_for()
        assert page.locator('#contact').is_visible()
        page.locator('#saved').select_option(index=0)
        check('switch between saved and new')
        click('Place demo order')
        url=page.url
        assert '/order/' in url and 'Fictional Street' in page.locator('main').inner_text()
        check('saved delivery order')
        click('Pantry Boxes')
        assert page.locator('#contact').is_hidden()
        click('Start demo subscription')
        assert 'YOUR BOX' in page.locator('main').inner_text()
        check('saved delivery subscription')
        click('Account')
        click('Edit')
        fill(street='Updated Avenue')
        click('Save address')
        assert 'Updated Avenue' in page.locator('main').inner_text()
        page.on('dialog',lambda dialog:dialog.accept())
        click('Remove')
        page.get_by_text('No saved addresses',exact=False).wait_for()
        page.goto(url)
        assert 'Fictional Street' in page.locator('main').inner_text()
        check('order retained address after edit and removal')
        page.close()
