"""Tests always use disposable data, never the store in .local."""
import sys
import tempfile
from pathlib import Path
import unittest
from local_db import database
from shop import build

sys.path.insert(0,str(Path(__file__).resolve().parent/'checks'))


def run(selected):
    import order_views_test, access_checks, verify, guest_test, checkout_coupon_test, cart_review_test
    import payments_test, coupon_test, delivery_test, loyalty_test, scheduler_test
    for name,suite in (('order_views',order_views_test),('access',access_checks),('routes',verify),('cart',cart_review_test),
        ('checkout',checkout_coupon_test),('guest',guest_test),('coupon',coupon_test),
        ('delivery',delivery_test),('loyalty',loyalty_test),('scheduler',scheduler_test),('payments',payments_test)):
        if selected and name not in selected: continue
        print('Running',name,flush=True)
        with tempfile.TemporaryDirectory() as tmp, database(tmp) as state, state.admin() as c:
            app=build(state.reader,state.writer)
            app.testing=True
            if suite is access_checks:
                with state.check_reader() as r:
                    suite.verify_local(app,c,r,state.writer,tmp,state.port,state.password)
            elif suite is verify:
                suite.verify(app,c)
            elif suite in (guest_test,checkout_coupon_test,cart_review_test):
                suite.exercise(app,c)
            else:
                suite.exercise(state.writer,c,app)
    if not selected or 'unit' in selected:
        tests=unittest.defaultTestLoader.loadTestsFromNames(['test_db_portfolio','test_app_portfolio','test_local_payments'])
        if not unittest.TextTestRunner().run(tests).wasSuccessful(): raise SystemExit(1)
    if not selected or 'integration' in selected:
        from integration import exercise
        exercise()


if __name__=='__main__':
    run(sys.argv[1:])
    print('Checks completed.')
