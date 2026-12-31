"""Jaadi & Crunch • local portfolio review, Python 3.12."""
from pathlib import Path
import secrets
import sys
import threading
import webbrowser
from werkzeug.serving import make_server
from local_db import database
from shop import build
from scheduler import Scheduler

ROOT = Path(__file__).resolve().parent


def main():
    print("Preparing your local store. Keep this window open.",flush=True)
    gateway=None
    if '--razorpay-test' in sys.argv:
        from getpass import getpass, GetPassWarning
        import warnings
        from razorpay_test import RazorpayTest
        key=input('Razorpay TEST Key ID (rzp_test_...): ').strip()
        if not key.startswith('rzp_test_'):
            sys.exit('Only Razorpay Test Mode key IDs are allowed.')
        with warnings.catch_warnings():
            warnings.simplefilter('error',GetPassWarning)
            try:
                secret=getpass('Test Key Secret (hidden): ').strip()
            except GetPassWarning:
                sys.exit('A private prompt is required. Run Start-Razorpay-Test.cmd directly.')
        try:
            gateway=RazorpayTest(key,secret)
        except ValueError as exc:
            print(str(exc))
            sys.exit(1)
        del secret
        print('Razorpay Test Mode selected. Credentials checked on first online checkout.')
    with database(ROOT / ".local") as db:
        setup=secrets.token_urlsafe(24)
        app=build(db.reader, db.writer, setup=setup, gateway=gateway)
        with make_server("127.0.0.1",5058,app,threaded=True) as server, Scheduler(db.writer) as worker:
            app.extensions["box_worker"]=worker
            print("Store:  http://localhost:5058/")
            print("Owner:  http://localhost:5058/admin/login")
            if not db.enrolled:
                print("Private first-time setup code:",setup)
            print("Fictional details only. Stop with Ctrl+C before closing.",flush=True)
            if "--no-browser" not in sys.argv:
                threading.Timer(0.6,webbrowser.open,["http://localhost:5058/"]).start()
            server.serve_forever()


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
