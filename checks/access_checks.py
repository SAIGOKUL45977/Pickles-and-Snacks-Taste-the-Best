"""Run only through local.py on its disposable loopback cluster."""
import os
from pathlib import Path
import subprocess
from secrets import token_bytes
import psycopg
from psycopg import sql
from bs4 import BeautifulSoup
from service import Store, digest


def check(label, value):
    if not value:
        raise AssertionError(label)
    print('PASS', label, flush=True)


def snapshot(conn):
    # Compare the rows themselves without writing private fields to test output.
    names=conn.execute("""select tablename from pg_tables
        where schemaname='pickles_demo' order by tablename""").fetchall()
    return {name: conn.execute(sql.SQL(
        'select to_jsonb(t)::text from pickles_demo.{} t order by 1').format(
            sql.Identifier(name))).fetchall() for name, in names}


def policies(conn):
    return conn.execute("""select tablename, policyname, permissive, roles, cmd, qual, with_check
        from pg_policies where schemaname='pickles_demo' order by 1,2""").fetchall()


def permissions(conn):
    return conn.execute("""select grantee,table_name,column_name,privilege_type
        from information_schema.column_privileges where table_schema='pickles_demo'
        and grantee in ('pickles_catalog_reader','demo_writer','PUBLIC') order by 1,2,3,4""").fetchall()


def restore_fixture(c,tmp,port,password):
    host='127.0.0.1'
    user='fixture_owner'
    archive=Path(tmp)/'sample.dump'
    pgpass=Path(tmp)/'restore.pgpass'
    pgpass.touch(mode=0o600,exist_ok=False)
    pgpass.write_text(f'{host}:{port}:*:{user}:{password}\n')
    flags=['-h',host,'-p',str(port),'-U',user,'-w']
    env=dict(os.environ,PGPASSFILE=str(pgpass))
    subprocess.run(['pg_dump',*flags,'-Fc','-d','postgres','-f',str(archive)],env=env,check=True)
    c.execute('create database restore_check template template0')
    subprocess.run(['pg_restore',*flags,'--exit-on-error','-d','restore_check',str(archive)],env=env,check=True)
    with psycopg.connect(host=host,port=port,user=user,password=password,dbname='restore_check',
                         options='-c search_path=pg_catalog,pickles_demo') as restored:
        check('restored rows match every fixture table',snapshot(c)==snapshot(restored))
        check('restored policies match',policies(c)==policies(restored))
        check('restored column permissions match',permissions(c)==permissions(restored))
        check('restored sequence state matches',c.execute("select * from editor_id").fetchone()
              ==restored.execute("select * from editor_id").fetchone())
        restored.execute('set local role pickles_catalog_reader')
        check('restored reader sees 33 packs',restored.execute('select count(*) from product_variants').fetchone()==(33,))
        check('restored reader has no order access',not restored.execute(
            "select has_any_column_privilege('orders','SELECT')").fetchone()[0])


def verify_local(app,c,reader,writer,tmp,port,password):
    q=c.execute
    app.testing=True
    check('local hosts only',set(app.config['TRUSTED_HOSTS'])=={'localhost','127.0.0.1'})
    check('debug disabled',not app.debug)
    check('HTTP-only and same-site cookies',app.config['SESSION_COOKIE_HTTPONLY'] and
          app.config['SESSION_COOKIE_SAMESITE']=='Lax')
    tables=q("select tablename,rowsecurity from pg_tables where schemaname='pickles_demo'").fetchall()
    check(f'row security enabled on {len(tables)} tables',len(tables)>20 and all(r for _,r in tables))
    for role in ['pickles_catalog_reader','demo_writer']:
        check(role+' is an ordinary role',q("""select not (rolsuper or rolcreaterole or rolcreatedb
            or rolbypassrls or rolreplication) and not has_schema_privilege(rolname,'pickles_demo','CREATE')
            from pg_roles where rolname=%s""",(role,)).fetchone()==(True,))
    check('only four reader tables', {name for name,_ in tables if reader.execute(
        "select has_any_column_privilege(%s,'SELECT')",(name,)).fetchone()[0]}==
        {'products','product_variants','inventory','product_images'})
    check('no reader writes',all(not reader.execute("""select has_any_column_privilege(%s,'INSERT, UPDATE')
        or has_table_privilege(%s,'DELETE, TRUNCATE')""",(name,name)).fetchone()[0] for name,_ in tables))
    check('no public column grants',not any(r[0]=='PUBLIC' for r in permissions(c)))
    check('seed inventory',reader.execute("""select count(distinct product_id),count(*),sum(stock)
        from product_variants join inventory using(variant_id)""").fetchone()==(15,33,396))
    q("update products set is_active=false where product_id='P006'")
    check('archive hides product packs and stock',reader.execute("""select
        (select count(*) from products),(select count(*) from product_variants),
        (select count(*) from inventory)""").fetchone()==(14,30,30))
    q("update products set is_active=true where product_id='P006'")
    for label,query in [
        ('negative stock',"update inventory set stock=-1"),
        ('zero price',"update product_variants set price_inr=0"),
        ('mismatched photo',"""insert into product_images(product_id,variant_id,object_path,alt_text,source)
           select 'P002',variant_id,'sample.webp','Example','Fixture' from product_variants
           where product_id='P006' limit 1""")]:
        try:
            with c.transaction(force_rollback=True):
                q(query)
        except (psycopg.errors.CheckViolation,psycopg.errors.ForeignKeyViolation):
            check('database rejects '+label,True)
        else:
            raise AssertionError(label)
    a,b=app.test_client(),app.test_client()
    def token(client):
        with client.session_transaction() as s:
            return s['csrf']
    def post(client,url,**data):
        return client.post(url,data=dict(csrf=token(client),**data))
    for client,name in [(a,'First'),(b,'Second')]:
        client.get('/')
        old=token(client)
        response=post(client,'/register',name=name,email=name+'@example.invalid',password='local test shopper phrase')
        client.get('/cart')
        check(name+' registration rotates form token',response.status_code==302 and old!=token(client))
    check('other session form token refused',b.post('/logout',data={'csrf':token(a)}).status_code==403)
    for path in ['dashboard','products','stock','orders','coupons','reviews','delivery','plans']:
        check('customer excluded from '+path,b.get('/admin/'+path).location=='/admin/login')
    check('customer cannot change stock',post(b,'/admin/stock').status_code==403)
    address=dict(name='First',phone='9000000000',street='Sample Street',city='City',state='AP',pin='521001')
    check('save sample address',post(a,'/account/addresses/new',**address).status_code==302)
    aid=q('select id from addresses').fetchone()[0]
    path='/account/addresses/'+str(aid)
    check('address isolated',a.get(path).status_code==200 and b.get(path).status_code==404 and
          post(b,path,action='delete').status_code==404)
    pack=a.get('/api/inventory/P006').json['variant_id']
    post(a,'/cart',variant=pack,qty=1,mode='add')
    ref=BeautifulSoup(a.get('/checkout').data,'html.parser').select_one('[name=ref]')['value']
    receipt=post(a,'/checkout',ref=ref,method='COD',result='success',**address).location
    check('private receipt',receipt and receipt.startswith('/order/') and a.get(receipt).status_code==200
          and b.get(receipt).status_code==404 and post(b,receipt,action='review').status_code==404)
    check('private pages not cached',a.get(receipt).cache_control.no_store)
    with a.session_transaction() as s:
        raw=bytes.fromhex(s['auth'])
    post(a,'/logout')
    check('logout recorded',q('select revoked_at is not null from sessions where token_digest=%s',
                               (digest(raw),)).fetchone()==(True,))
    q("""update sessions set created_at=now()-interval '9 hours',expires_at=now()-interval '1 hour'
        where revoked_at is null""")
    check('expired customer session signed out',b.get('/account').location=='/login')
    # Synthetic owner session for timing tests only. No passkey ceremony is exercised.
    owner=q("select user_id from users where account_role='owner'").fetchone()[0]
    key=q("""insert into passkeys(user_id,credential_id,public_key,rp_id,label)
             values(%s,%s,%s,'localhost','Fixture') returning id""",(owner,token_bytes(16),token_bytes(32))).fetchone()[0]
    with writer() as db:
        store=Store(db,'localhost')
        for case in ['idle','revoked']:
            session=store._issue(owner,'owner',key)
            check(case+' baseline owner session',store.identity(session,'owner')==owner)
            if case=='idle':
                q("update sessions set last_seen=now()-interval '16 minutes' where token_digest=%s",(digest(session),))
            else:
                q("update passkeys set revoked_at=now() where id=%s",(key,))
            try:
                store.identity(session,'owner')
            except PermissionError:
                check(case+' owner session rejected',True)
            else:
                raise AssertionError(case)
    restore_fixture(c,tmp,port,password)
