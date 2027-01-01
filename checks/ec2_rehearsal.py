"""Isolated Linux rehearsal on a temporary cluster. No AWS calls."""
import getpass, os, secrets, sys, tempfile, subprocess
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_db import prepare, run
import ec2_db as data
from ec2 import create_app,run_due
from bs4 import BeautifulSoup

@contextmanager
def isolated():
    # CI can prohibit Unix socket creation. Never point the rehearsal at an existing DB.
    prepare()
    with tempfile.TemporaryDirectory() as tmp, patch.object(data,'SOCKET',tmp):
        db=Path(tmp)/'db'
        args=['-h',tmp,'-p','5432','-U','postgres']
        tcp='--loopback' in sys.argv
        if tcp:
            import socket
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                port=sock.getsockname()[1]
            pw=secrets.token_hex(32)
            file=Path(tmp)/'pw'
            file.write_text(pw+'\n')
            run('initdb','--no-locale','-E','UTF8','--auth=scram-sha-256','--pwfile='+str(file),'-D',db,'-U','postgres')
            file.unlink()
            settings=f"listen_addresses='127.0.0.1'\nunix_socket_directories=''\nport={port}"
        else:
            run('initdb','--no-locale','-E','UTF8','--auth-local=peer','--auth-host=reject','-D',db,'-U','postgres')
            user=getpass.getuser()
            (db/'pg_ident.conf').write_text(''.join(f'provision {user} {role}\n' for role in ('postgres',data.READER,data.WRITER)))
            (db/'pg_hba.conf').write_text('local all all peer map=provision\n')
            settings=f"listen_addresses=''\nunix_socket_directories='{tmp}'\nport=5432"
        with (db/'postgresql.conf').open('a') as out:
            out.write('\n'+settings+'\n')
        run('pg_ctl','-D',db,'-l',Path(tmp)/'postgres.log','-w','start')
        try:
            if tcp:
                def conn(role,dbname=data.DATABASE):
                    return data.psycopg.connect(host='127.0.0.1',port=port,password=pw,user=role,
                        dbname=dbname,autocommit=True,options='-c search_path=pg_catalog,pickles_demo',
                        row_factory=data.dict_row if role==data.READER else data.psycopg.rows.tuple_row)
                with conn('postgres','postgres') as c:
                    c.execute('create database jaadi_portfolio')
                with patch.object(data,'connect',conn):
                    with conn('postgres') as c:
                        refused(lambda:data.bootstrap(c))
                    def init(c):
                        data._initialize(c)
                        for role in (data.READER,data.WRITER):
                            c.execute(data.sql.SQL('alter role {} password {}').format(data.sql.Identifier(role),data.sql.Literal(pw)))
                    yield init
            else:
                run('createdb',*args,data.DATABASE)
                yield data.bootstrap
        finally:
            run('pg_ctl','-D',db,'-m','fast','-w','stop')


def refused(operation,exception=RuntimeError):
    try: operation()
    except exception: return
    raise AssertionError('Expected refusal')

def run_checks():
    with isolated() as init,patch.dict(os.environ,{'JAADI_HOST':'pantry.example.test','JAADI_SESSION_KEY':secrets.token_hex(32)},clear=True):
        with data.connect('postgres') as db:
            with patch.object(data,'check_empty',side_effect=RuntimeError):
                refused(lambda:init(db))
            assert db.execute("select to_regnamespace('pickles_demo')").fetchone()==(None,)
            init(db)
            data.check_empty(db)
            refused(lambda:init(db))
        print('PASS bootstrap, rollback, empty data, repeat initialization refused')
        with data.reader() as db:
            assert db.execute('select count(*) as n from product_variants').fetchone()['n']==33
            assert not db.execute("select has_table_privilege('orders','select') as ok").fetchone()['ok']
        print('PASS reader permissions and role separation')
        refused(create_app)
        os.environ['JAADI_ENROLLMENT_CODE']=secrets.token_urlsafe(32)
        app=create_app()
        app.testing=True
        root='https://pantry.example.test'
        c=app.test_client()
        assert c.get('/',base_url=root).status_code==503
        assert c.get('/healthz',base_url=root).data==b'enrolling'
        assert c.get('/admin/login',base_url='http://pantry.example.test').status_code==400
        assert c.get('/admin/login',base_url='https://other.example.test').status_code==400
        page=c.get('/admin/login',base_url=root)
        cookie=page.headers['Set-Cookie']
        assert all(k in cookie for k in ['Secure','HttpOnly','SameSite=Lax','__Host-jaadi'])
        csrf=BeautifulSoup(page.data,'html.parser').select_one('[name=csrf]')['value']
        def start(code):
            return c.post('/admin/login',base_url=root,data={'csrf':csrf,'action':'start','setup':code})
        assert start('wrong').status_code==403
        assert start(os.environ['JAADI_ENROLLMENT_CODE']).json['rp']['id']=='pantry.example.test'
        print('PASS private mode, HTTPS, domain, session cookie and WebAuthn options')

        from playwright.sync_api import sync_playwright
        from werkzeug.serving import make_server
        import threading, logging
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        with make_server('127.0.0.1',0,app,threaded=True,ssl_context='adhoc') as server, sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            args=['--no-proxy-server',f'--host-resolver-rules=MAP pantry.example.test 127.0.0.1:{server.server_port}']
            browser=pw.chromium.launch(args=args,executable_path=os.environ.get('DEMO_CHROMIUM') or CHROME)
            try:
                owner=browser.new_page(ignore_https_errors=True)
                owner.set_default_timeout(15000)
                dev=owner.context.new_cdp_session(owner)
                dev.send('WebAuthn.enable')
                dev.send('WebAuthn.addVirtualAuthenticator',{'options':{'protocol':'ctap2','transport':'internal','hasResidentKey':True,'hasUserVerification':True,'isUserVerified':True,'automaticPresenceSimulation':True}})
                owner.goto(root+'/admin/login')
                owner.locator('[name=setup]').fill(os.environ['JAADI_ENROLLMENT_CODE'])
                owner.get_by_text('Create passkey').click()
                owner.locator('#offline').wait_for()
                refused(create_app)
                del os.environ['JAADI_ENROLLMENT_CODE']
                with patch.dict(os.environ,JAADI_HOST='new.example.test'):
                    refused(create_app)
                with patch.dict(os.environ,JAADI_PAYMENTS='live'):
                    refused(create_app)
                with patch.dict(os.environ,JAADI_PAYMENTS='test'):
                    refused(create_app)
                with patch.dict(os.environ,JAADI_PAYMENTS='test',RAZORPAY_KEY_ID='rzp_live_fixture',RAZORPAY_KEY_SECRET='fictional',RAZORPAY_WEBHOOK_SECRET='separate fictional hook'):
                    refused(create_app,ValueError)
                print('PASS fresh owner passkey, wrong domain and invalid payment settings refused')
                server.app=create_app()
                owner.get_by_text('I saved the code').click()
                owner.get_by_text('Sign in with passkey').click()
                owner.wait_for_url('**/admin/dashboard')
                assert owner.locator('.metrics strong').all_inner_texts()==['15','0','0','₹0.00']
                print('PASS HTTPS sign-in and empty owner dashboard')
                guest=browser.new_page(ignore_https_errors=True)
                guest.set_default_timeout(15000)
                guest.goto(root+'/')
                assert not guest.locator('a[href*="Recruiter"]').count()
                assert guest.goto(root+'/static/Jaadi-Recruiter-Demo.html').status==404
                assert guest.goto(root+'/healthz').text()=='ready'
                guest.goto(root+'/register')
                for k,v in dict(name='Test',email='qa@example.invalid',password='fictional password here').items():
                    guest.locator('[name='+k+']').fill(v)
                guest.get_by_text('Continue',exact=True).click()
                guest.goto(root+'/product/P006')
                guest.locator('.buy button').click()
                guest.locator('a[data-bag]:visible').first.click()
                guest.get_by_text('Checkout',exact=True).click()
                for k,v in dict(name='Test',phone='9000000000',street='Fictional',city='Test',state='AP',pin='521001').items():
                    guest.locator('[name='+k+']').first.fill(v)
                guest.get_by_text('Place demo order').click()
                guest.locator('.back-orders').wait_for()
                receipt=guest.url
                assert owner.goto(receipt).status==403
                server.app=create_app()
                guest.reload()
                guest.locator('.back-orders').click()
                assert guest.locator('article.purchase').count()==1
                owner.goto(root+'/admin/dashboard')
                assert owner.locator('.metrics strong').all_inner_texts()==['15','1','1','₹0.00']
                with data.connect('postgres') as db:
                    assert db.execute("select count(*),sum(stock) from inventory").fetchone()==(33,395)
                    refused(lambda:data.check_empty(db))
                    refused(lambda:init(db))
                print('PASS hosted order, stock, role separation, saved sessions and app restart without reseed')
                run_due()
                with data.writer() as db:
                    db.execute('select pg_advisory_lock(465702)')
                    with patch('ec2.process',side_effect=AssertionError('duplicate worker')):
                        run_due()
                print('PASS timer and duplicate runner lock')
            finally:
                browser.close()
                server.shutdown()

if __name__=='__main__':
    CHROME=os.environ.get('DEMO_CHROMIUM')
    run_checks()
