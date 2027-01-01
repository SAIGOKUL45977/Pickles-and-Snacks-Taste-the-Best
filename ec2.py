"""WSGI and timer entry points. Never initialize data when a service starts."""
import os
import re
import sys
import psycopg
from flask import Response
from extensions import Demo
from razorpay_test import RazorpayTest
from scheduler import process, today
from shop import build
from ec2_db import reader, writer, must


def domain():
    host=os.environ.get('JAADI_HOST','')
    must(len(host)<=253 and re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',host)
         and not host.endswith(('.localhost','.invalid','.example','.local')),
         'Set JAADI_HOST to the final DNS hostname only')
    return host


def gateway():
    mode=os.environ.get('JAADI_PAYMENTS','cod')
    keys=[os.environ.get(k,'') for k in ('RAZORPAY_KEY_ID','RAZORPAY_KEY_SECRET','RAZORPAY_WEBHOOK_SECRET')]
    if mode=='cod' and not any(keys):
        return None
    must(mode=='test' and all(keys),'Use COD alone or provide complete test configuration')
    return RazorpayTest(*keys)


def create_app():
    host=domain()
    secret=os.environ.get('JAADI_SESSION_KEY','')
    setup=os.environ.get('JAADI_ENROLLMENT_CODE') or None
    must(re.fullmatch('[0-9a-f]{64}',secret) and len(set(secret))>=8,'Generate a private session key')
    if setup:
        must(re.fullmatch('[A-Za-z0-9_-]{40,100}',setup) and setup!=secret,'Generate a separate enrollment code')
    with writer() as db:
        enrolled=db.execute("select exists(select from passkeys where revoked_at is null and rp_id=%s)",(host,)).fetchone()[0]
        any_key=db.execute('select exists(select from passkeys)').fetchone()[0]
        must((setup and not any_key) or (not setup and enrolled),
             'Owner enrollment and domain configuration do not match. Keep traffic private.')
    app=build(reader,writer,setup=setup,gateway=gateway(),hosted_domain=host,signing_key=secret)

    @app.get('/healthz')
    def health():
        try:
            with writer() as db, reader() as catalog:
                db.execute('select 1 from orders limit 0')
                catalog.execute('select 1 from products limit 0')
        except psycopg.Error:
            return Response('unavailable',status=503)
        return Response('enrolling' if setup else 'ready',mimetype='text/plain')

    @app.after_request
    def harden(response):
        response.headers.update({'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
                                 'X-Frame-Options':'DENY','Content-Security-Policy':"frame-ancestors 'none'; base-uri 'self'; object-src 'none'"})
        return response
    return app


def run_due():
    host=domain()
    with writer() as db:
        if not db.execute('select pg_try_advisory_lock(465702)').fetchone()[0]:
            return
        report=process(Demo(db,host),today())
        print(report.summary())
        if report.errors:
            raise SystemExit(1)


if __name__=='__main__':
    if sys.argv[1:]!=['run-due']:
        sys.exit('Use the WSGI application factory or run-due')
    run_due()
