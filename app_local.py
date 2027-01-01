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
    from local_payments import choose_gateway
    gateway = None
    if '--razorpay-test' in sys.argv or '--choose-payment' in sys.argv:
        try:
            gateway = choose_gateway(test_only='--razorpay-test' in sys.argv)
        except (KeyboardInterrupt, EOFError):
            sys.exit('Startup cancelled.')
    if gateway is not None:
        print('Cash on delivery + Razorpay Test Mode. Credentials checked on first API call.')
    else:
        print('Cash on delivery only. For Razorpay, run Start-Local.cmd and select 1.')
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
