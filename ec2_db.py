"""Dedicated single-host PostgreSQL. Bootstrap is an explicit, one-time operator action."""
from pathlib import Path
import sys
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from catalogue import initialize, packs

SOCKET = '/var/run/postgresql'
DATABASE = 'jaadi_portfolio'
READER = 'pickles_catalog_reader'
WRITER = 'demo_writer'
EMPTY = ('orders order_items order_events payments payment_events razorpay_attempts addresses carts '
         'cart_items wishlist_items subscriptions subscription_deliveries coupon_redemptions '
         'loyalty_entries reviews sessions challenges passkeys stock_movements product_images').split()


def connect(role):
    return psycopg.connect(host=SOCKET, port=5432, dbname=DATABASE, user=role, autocommit=True,
                           connect_timeout=5, application_name='jaadi',
                           options='-c search_path=pg_catalog,pickles_demo -c statement_timeout=20000 -c lock_timeout=5000',
                           row_factory=dict_row if role==READER else psycopg.rows.tuple_row)


def reader():
    return connect(READER)


def writer():
    return connect(WRITER)


def must(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_empty(db):
    q=db.execute
    must(q("select current_database()").fetchone()==(DATABASE,), 'Unexpected database')
    must(q("select account_role from pickles_demo.users").fetchall()==[('owner',)], 'Unexpected accounts')
    for name in EMPTY:
        statement=sql.SQL('select exists(select from pickles_demo.{})').format(sql.Identifier(name))
        must(not q(statement).fetchone()[0], 'Non-empty table: '+name)
    actual=q("""select product_id,variant_id,weight_grams,price_inr,stock
                from pickles_demo.product_variants join pickles_demo.inventory using(variant_id)""").fetchall()
    must(set(actual)=={tuple(row[:5]) for row in packs()},'Stock, price or size mismatch')
    must(q('select count(*) from pickles_demo.products').fetchone()==(15,), 'Unexpected products')


def bootstrap(db):
    must(db.execute('select current_database(), inet_server_addr() is null').fetchone()==(DATABASE,True),
         'Dedicated local database required')
    _initialize(db)


def _initialize(db):
    with db.transaction():
        q=db.execute
        must(q('select current_database()').fetchone()==(DATABASE,), 'Unexpected database')
        q('select pg_advisory_xact_lock(465701)')
        must(not q("""select exists(select from pg_namespace where nspname not in
                     ('public','information_schema') and nspname !~ '^pg_') or
                     exists(select from pg_class where relnamespace='public'::regnamespace) or
                     exists(select from pg_roles where rolname in ('pickles_catalog_reader','demo_writer'))""").fetchone()[0],
             'Database or roles already in use. No reset performed.')
        initialize(db,atomic=True)
        q((Path(__file__).parent/'sql/05_razorpay.sql').read_text(encoding='utf-8'))
        q('revoke all on database jaadi_portfolio from public')
        q('revoke create on schema public from public')
        q('grant connect on database jaadi_portfolio to pickles_catalog_reader,demo_writer')
        q('alter role pickles_catalog_reader login password null')
        q('alter role demo_writer login password null')
        check_empty(db)


if __name__ == '__main__':
    if sys.argv[1:] not in (['check-empty'], ['init-empty-jaadi-portfolio']):
        sys.exit('Choose check-empty or init-empty-jaadi-portfolio')
    with connect('postgres') as db:
        if sys.argv[1]=='check-empty':
            with db.transaction():
                db.execute('set transaction read only')
                check_empty(db)
        else:
            bootstrap(db)
    print('Clean baseline verified. 15 products, 33 packs, no customer or transaction history.')
