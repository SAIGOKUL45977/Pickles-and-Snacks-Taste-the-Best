"""Read-only loyalty summaries from the signed-in shopper's ledger."""
from flask import abort, g, redirect, request
from account import customer

PAGE_SIZE = 10
LEDGER = """
    select l.order_id, l.created_at, l.points, l.reason
    from loyalty_entries l join orders o using(order_id,user_id)
    where l.user_id=%s
"""
SUMMARY = """
    select coalesce(sum(points),0) as balance,
           coalesce(sum(points) filter(where points>0),0) as earned,
           coalesce(-sum(points) filter(where points<0),0) as reversed,
           count(*) as entries from ledger
"""

def balance():
    return g.db.execute('with ledger as ('+LEDGER+') '+SUMMARY,(customer(),)).fetchone()[0]

def install(app, view):
    @app.get('/account/points')
    def points():
        if not g.auth:
            return redirect('/login')
        page = request.args.get('page','1')
        if not page.isascii() or not page.isdigit() or len(page)>7 or int(page)<1:
            abort(400)
        page = int(page)
        # Totals and rows share the same snapshot even during a COD capture.
        rows = g.db.execute(f"""
            with ledger as ({LEDGER}), totals as ({SUMMARY}),
            recent as (
                select * from ledger
                order by created_at desc, order_id desc, points asc
                limit %s offset %s
            )
            select totals.*, order_id, created_at at time zone interval '+05:30', points, reason
            from totals left join recent on true
            order by created_at desc, order_id desc, points asc
        """,(customer(),PAGE_SIZE,(page-1)*PAGE_SIZE)).fetchall()
        current, earned, reversed_points, count = rows[0][:4]
        pages = max(1,(count+PAGE_SIZE-1)//PAGE_SIZE)
        if page>pages:
            abort(404)
        return view('points',balance=current,earned=earned,reversed_points=reversed_points,
                    entries=[r[4:] for r in rows if r[4]],number=page,pages=pages)
