"""Private, loopback-only database for the downloadable review build."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
from types import SimpleNamespace
import fasteners
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from catalogue import initialize

BIN = Path(importlib.util.find_spec("pgserver").origin).parent / "pginstall" / "bin"
HOST = "127.0.0.1"
OWNER = "fixture_owner"
READ = "pickles_catalog_reader"
WRITE = "demo_writer"


def prepare():
    for key in list(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    os.environ["PATH"] = str(BIN) + os.pathsep + os.environ["PATH"]
    os.environ["TZ"] = "UTC"
    if os.name == "nt":
        target = BIN.parent / "share" / "postgresql" / "timezone"
        if not (target / "UTC").is_file():
            import tzdata
            shutil.copytree(Path(tzdata.__file__).parent / "zoneinfo", target, dirs_exist_ok=True)


def run(tool, *args):
    exe = BIN / (tool + (".exe" if os.name == "nt" else ""))
    subprocess.run([str(exe), *map(str, args)], check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL)


@contextlib.contextmanager
def database(folder):
    prepare()
    folder = Path(folder).resolve()
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    lock = fasteners.InterProcessLock(str(folder / "running.lock"))
    if not lock.acquire(blocking=False):
        raise RuntimeError("This copy is already open. Use the original window.")
    try:
        with cluster(folder) as state:
            yield state
    finally:
        lock.release()


@contextlib.contextmanager
def cluster(folder):
    data, config = folder / "db", folder / "settings.json"
    fresh = not config.exists()
    if fresh:
        if data.exists():
            raise RuntimeError("Unrecognized database directory. Use a new extraction.")
        keys = {role: secrets.token_hex(32) for role in (OWNER, READ, WRITE)}
        pw = folder / "init.pw"
        try:
            pw.write_text(keys[OWNER]+"\n", encoding="ascii")
            run("initdb","--pwfile="+str(pw),"-D",data,"-U",OWNER,"--no-locale","-E","UTF8",
                "--auth-local=scram-sha-256","--auth-host=scram-sha-256")
        finally:
            pw.unlink(missing_ok=True)
        with (data / "postgresql.conf").open("a", encoding="ascii") as out:
            out.write("\nlisten_addresses = '127.0.0.1'\nunix_socket_directories = ''\ntimezone = 'UTC'\n")
    else:
        keys = json.loads(config.read_text(encoding="ascii"))
        if not (data / "PG_VERSION").is_file():
            raise RuntimeError("Local database missing. Extract the original archive into a new folder.")
    # A console closed without Ctrl+C may have left our own server alive.
    if (data / "postmaster.pid").exists():
        ctl = BIN / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")
        if subprocess.run([str(ctl),"-D",str(data),"status"],stdout=subprocess.DEVNULL).returncode == 0:
            run("pg_ctl","-D",data,"-m","fast","-w","stop")
    with socket.socket() as sock:
        sock.bind((HOST,0))
        port = sock.getsockname()[1]
    run("pg_ctl","-D",data,"-l",folder/"postgres.log","-o",f"-p {port} -h {HOST}","-w","start")
    try:
        def connect(role, **kwargs):
            return psycopg.connect(host=HOST,port=port,user=role,password=keys[role],
                    dbname="postgres",autocommit=True,connect_timeout=5,
                    options="-c search_path=pg_catalog,pickles_demo", **kwargs)
        with connect(OWNER) as c:
            c.execute("set search_path=pickles_demo,pg_catalog")
            if fresh:
                initialize(c)
                for name in (READ,WRITE):
                    c.execute(sql.SQL("alter role {} login password {}").format(
                        sql.Identifier(name),sql.Literal(keys[name])))
                with config.open("x",encoding="ascii") as f:
                    json.dump(keys,f)
            if not c.execute("select to_regclass('pickles_demo.razorpay_attempts')").fetchone()[0]:
                with c.transaction():
                    c.execute((Path(__file__).parent/'sql'/'05_razorpay.sql').read_text(encoding='utf8'))
            enrolled=c.execute("select exists(select from passkeys where revoked_at is null)").fetchone()[0]
        yield SimpleNamespace(writer=lambda:connect(WRITE),reader=lambda:connect(READ,row_factory=dict_row),
            admin=lambda:connect(OWNER),check_reader=lambda:connect(READ),
            enrolled=enrolled,port=port,password=keys[OWNER])
    finally:
        run("pg_ctl","-D",data,"-m","fast","-w","stop")
