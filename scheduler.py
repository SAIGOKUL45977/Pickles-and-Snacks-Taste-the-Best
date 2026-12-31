"""Subscription polling for the single-process, loopback-only demo."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import logging
from threading import Event, Lock, Thread
from zoneinfo import ZoneInfo

from extensions import Demo

IST = ZoneInfo('Asia/Kolkata')
log = logging.getLogger(__name__)


def today():
    return datetime.now(IST).date()


@dataclass(frozen=True)
class Report:
    ordered: int = 0
    held: int = 0
    errors: int = 0

    def summary(self):
        return (f'{self.ordered+self.held+self.errors} due cycles checked. '
                f'{self.ordered} ordered · {self.held} on hold · {self.errors} errors')


def process(store, day):
    # Recheck under a row lock. Concurrent manual and automatic runs may
    # have selected the same job. Each subscription commits independently.
    jobs = store.q("""select subscription_id,next_date from subscriptions
        where status='Active' and plan_version is not null and next_date<=%s
        order by next_date,subscription_id""",(day,)).fetchall()
    ordered = held = errors = 0
    for sid,due in jobs:
        try:
            with store.db.transaction():
                live=store.q("""select d.state from subscriptions s join subscription_deliveries d
                    on d.subscription_id=s.subscription_id and d.scheduled=s.next_date
                    where s.subscription_id=%s and s.next_date=%s and s.status='Active'
                    for update of s""",(sid,due)).fetchone()
                if not live or live[0] not in ('pending','shortage'):
                    continue
                order=store.run_due(sid,due,day)
            if order: ordered+=1
            else: held+=1
        except Exception as exc:
            errors+=1
            log.warning('Box processing failed for subscription %s (%s)',sid,type(exc).__name__)
    return Report(ordered,held,errors)


class Scheduler:
    def __init__(self,writer,interval=60,clock=today):
        self.writer=writer
        self.interval=interval
        self.clock=clock
        self.stop=Event()
        self.lock=Lock()
        self.last='No automatic check yet.'
        self.thread=Thread(target=self._loop,name='subscription-worker',daemon=True)

    def status(self):
        with self.lock:
            return self.last

    def tick(self):
        try:
            with closing(self.writer()) as db:
                db.execute("set lock_timeout='3s'")
                db.execute("set statement_timeout='15s'")
                message=process(Demo(db,'localhost'),self.clock()).summary()
        except Exception as exc:
            log.warning('Schedule check failed (%s)',type(exc).__name__)
            message='Check failed. Retrying on the next cycle.'
        with self.lock:
            self.last=datetime.now(IST).strftime('%d %b %H:%M:%S IST · ')+message
        return message

    def _loop(self):
        while not self.stop.is_set():
            self.tick()
            self.stop.wait(self.interval)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self,*args):
        self.stop.set()
        self.thread.join()
