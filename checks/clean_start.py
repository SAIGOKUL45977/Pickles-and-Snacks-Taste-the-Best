"""Verify the launch baseline in a disposable cluster. Never reset a store."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from local_db import database
from psycopg import sql


def run():
    with TemporaryDirectory() as tmp, database(tmp) as db, db.admin() as conn:
        assert conn.execute("select count(*) from users where account_role='owner'").fetchone() == (1,)
        assert conn.execute("select count(*) from users where account_role<>'owner'").fetchone() == (0,)
        for table in ('orders order_items order_events payments payment_events razorpay_attempts '
                      'addresses carts cart_items wishlist_items subscriptions subscription_deliveries '
                      'coupon_redemptions loyalty_entries reviews sessions challenges passkeys stock_movements').split():
            count = conn.execute(sql.SQL('select count(*) from {}').format(sql.Identifier(table))).fetchone()[0]
            assert count == 0, (table, count)
        assert conn.execute('select count(*) from products').fetchone() == (15,)
        assert conn.execute('select count(*) from product_variants').fetchone() == (33,)
        assert conn.execute('select count(*), min(stock), max(stock) from inventory').fetchone() == (33,12,12)
        print('PASS disposable first start: 15 products, 33 packs, 12 per pack, unclaimed owner only, no customer or transaction data.')


if __name__ == '__main__':
    run()
