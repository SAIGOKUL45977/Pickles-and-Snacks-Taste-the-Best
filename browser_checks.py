"""Optional Playwright exercise. Stop the local review app before running this."""
import logging, os, secrets, sys, tempfile, threading
from pathlib import Path
from werkzeug.serving import make_server
from local_db import database
from shop import build
sys.path.insert(0,str(Path(__file__).resolve().parent / "checks"))
from browser_test import exercise_all


def run():
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as tmp, database(tmp) as db:
        setup=secrets.token_urlsafe(24)
        os.environ['LOCAL_SETUP']=setup
        app=build(db.reader,db.writer,setup=setup)
        with make_server('127.0.0.1',5058,app,threaded=True) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            cwd=os.getcwd()
            os.chdir(tmp)
            try:
                exercise_all(db.writer,app)
            finally:
                server.shutdown()
                os.environ.pop('LOCAL_SETUP',None)
                os.chdir(cwd)


if __name__=='__main__':
    run()
