from uuid import UUID
from datetime import datetime,timedelta
from scheduler import process,today
import secrets,os
from account import delivery, delivery_options
from flask import request,g,redirect,session,flash,abort,jsonify,render_template
from owner_access import install_access
from service import require

def connect(app,catalog,view,listing):
    setup=app.config["OWNER_SETUP"]

    @app.route('/wishlist',methods=['GET','POST'])
    def wishlist():
        if not g.auth:return redirect('/login')
        if request.method=='POST':
            pid=request.form['product']
            if request.form.get('remove'):
                g.db.execute("delete from wishlist_items where user_id=%s and product_id=%s",(g.store.identity(g.token),pid))
            else:g.store.save(g.token,pid)
            return redirect('/wishlist')
        ids=set(g.store.wishlist(g.token))
        return view('wishlist',items=[listing(p) for p in catalog.list_products(limit=100) if p['ProductID'] in ids])

    @app.post('/reviews')
    def review():
        if not g.auth:abort(403)
        f=request.form
        g.store.review(g.token,int(f['line']),int(f['rating']),f['comment'].strip()[:600])
        flash('Review submitted for moderation.')
        return redirect('/my-orders')

    @app.route('/subscriptions',methods=['GET','POST'])
    def plans():
        q=g.db.execute
        day=today()
        user=g.store.identity(g.token) if g.auth else None
        if request.method=='POST':
            if not user:abort(403)
            f=request.form
            action=f['action']
            with g.db.transaction():
                if action=='start':
                    start=datetime.strptime(f['date'],'%Y-%m-%d').date()
                    require(day<=start<=day+timedelta(days=90))
                    plan,price=f['plan'].split(':')
                    with delivery(f) as aid:
                        g.store.subscribe(g.token,UUID(plan),int(price),aid,start,day)
                else:
                    sid=int(f['sid'])
                    if action=='swap':
                        slot,pack=f['option'].split(':')
                        g.store.swap(g.token,sid,datetime.strptime(f['date'],'%Y-%m-%d').date(),UUID(slot),UUID(pack))
                    elif action=='skip':g.store.skip_shortage(g.token,sid,datetime.strptime(f['date'],'%Y-%m-%d').date(),day)
                    else:g.store.change(g.token,sid,action,day)
            return redirect('/subscriptions')
        current=q("""select s.subscription_id,s.status,s.next_date,p.name,p.diet,p.price,p.id,d.state,d.slot,r.name
            from subscriptions s join plans p on s.plan_version=p.id
            join subscription_deliveries d on d.subscription_id=s.subscription_id and d.scheduled=s.next_date
            left join product_variants v on d.variant=v.variant_id left join products r using(product_id)
            where s.user_id=%s and s.status<>'Cancelled'""",(user,)).fetchone()
        options=[]
        if current:
            options=q("""select o.slot,o.variant,p.name,r.name from slot_options o join plan_slots s on s.id=o.slot
            join product_variants v on v.variant_id=s.variant join products p on p.product_id=v.product_id
            join product_variants a on a.variant_id=o.variant join products r on r.product_id=a.product_id
            join inventory i on i.variant_id=a.variant_id
            where a.is_active and r.is_active and i.stock>=s.qty and s.plan=%s""",(current[6],)).fetchall()
        plans=[]
        contents=[]
        if current:
            contents=q("""select r.name,v.weight_grams,s.qty from plan_slots s
                join subscription_deliveries d on d.subscription_id=%s and d.scheduled=%s
                join product_variants v on v.variant_id=case when s.id=d.slot then d.variant else s.variant end
                join products r using(product_id) where s.plan=%s order by r.name""",
                (current[0],current[2],current[6])).fetchall()
        else:
            plans=q("""select p.id,p.name,p.diet,p.price,p.code,
                json_agg(json_build_array(r.name,v.weight_grams,s.qty) order by r.name)
                from plans p join plan_slots s on s.plan=p.id
                join product_variants v on v.variant_id=s.variant join products r using(product_id)
                where not exists (select 1 from plans newer where newer.code=p.code
                    and newer.diet=p.diet and newer.version>p.version)
                group by p.id order by p.diet desc, p.price""").fetchall()
        chosen=next((p for p in plans if str(p[0])==request.args.get('box')),plans[0] if plans else None)
        if chosen and request.args.get('box') and str(chosen[0])!=request.args['box']:
            old=q("select code,diet from plans where id::text=%s",(request.args['box'],)).fetchone()
            chosen=next((p for p in plans if (p[4],p[2])==old),None)
            flash('That offer changed. Review the current box and price before starting.')
        if 'diet' in request.args or 'frequency' in request.args:
            chosen=next((p for p in plans if p[2]==request.args.get('diet')
                         and p[4]==request.args.get('frequency')),None)
        history=q("""select scheduled,state,order_id from subscription_deliveries d
            join subscriptions s using(subscription_id) where s.user_id=%s
            and state in ('skipped','ordered') order by scheduled desc limit 8""",(user,)).fetchall() if user else []
        return view('plans',chosen=chosen,contents=contents,latest=day+timedelta(days=90),history=history,plans=plans,current=current,options=options,today=day,**(delivery_options() if user and not current else {}))

    install_access(app,setup)

    @app.route('/admin/<any(dashboard,orders,stock,reviews,plans,coupons,delivery,customers,"view-store"):page>',methods=['GET','POST'])
    def admin(page):
        if not g.owner:
            if request.method=='POST':abort(403)
            return redirect('/admin/login')
        if page=='delivery':
            from delivery_rules import manage
            return manage()
        if page=='coupons':
            from campaigns import manage
            return manage()
        q=g.db.execute
        focus = page in ('orders','stock','reviews') and request.args.get('focus') == '1'
        if request.method=='POST':
            f=request.form
            if page=='view-store':return redirect('/')
            if page=='orders':
                if f['target'] in ('capture','refund'):g.store.settle(g.key,f['oid'],f['target'],UUID(f['event']))
                else:g.store.transition(g.key,f['oid'],f['target'],f['reason'],True)
            elif page=='stock':g.store.adjust(g.key,UUID(f['variant']),int(f['version']),int(f['stock']),f['reason'],UUID(f['event']))
            elif page=='reviews':g.store.moderate(g.key,UUID(f['id']),f['state'])
            elif page=='plans':
                flash(process(g.store,today()).summary())
            if page in ('orders','stock','reviews'):
                flash({'orders':'Order updated.', 'stock':'Stock updated.', 'reviews':'Review updated.'}[page])
            return redirect('/admin/'+page+('?focus=1' if focus else ''))
        if page=='view-store':abort(405)
        rows=[]
        # Keep the queue count and the filtered list on the same action rules.
        needs_action = """(o.status in ('Confirmed','Processing','Shipped')
            or (o.status='Delivered' and p.state='unpaid') or p.state='refund_due')"""
        if page in ('dashboard','orders'):
            rows=q(f"""select o.order_id,o.status,o.total_inr,p.state,o.payment_method,gen_random_uuid(),
                (select string_agg(product_name||' '||weight_grams||' g × '||quantity,', ') from order_items where order_id=o.order_id)
                from orders o join payments p using(order_id)
                where not %s or {needs_action}
                order by placed_at desc,o.order_id limit %s""",(focus,5 if page=='dashboard' else 500)).fetchall()
        elif page=='customers':
            rows=q("""select u.name, u.email, u.created_at, (select count(*) from orders o where o.user_id=u.user_id),
                         exists(select from subscriptions s where s.user_id=u.user_id and s.status='Active')
                       from users u where account_role='customer' order by created_at desc""").fetchall()
        elif page=='stock':
            rows=q("""select p.name,v.sku,v.variant_id,i.stock,i.version,gen_random_uuid()
                from inventory i join product_variants v using(variant_id) join products p using(product_id) where not %s or stock<=5 order by stock,sku""",(focus,)).fetchall()
        elif page=='reviews':
            rows=q("select r.id,p.name,r.rating,r.comment,r.state from reviews r join products p using(product_id) where not %s or r.state='pending' order by r.created_at desc",(focus,)).fetchall()
        elif page=='plans':
            rows=q("""select p.name,p.diet,s.status,s.next_date,d.state from subscriptions s join plans p on s.plan_version=p.id
              join subscription_deliveries d on d.subscription_id=s.subscription_id and d.scheduled=s.next_date order by s.next_date""").fetchall()
        summary=metrics=None
        if page=='dashboard':
            metrics=g.store.metrics(g.key)
            summary=q(f"""select (select count(*) from orders),(select count(*) from inventory where stock<=5),
                     (select count(*) from reviews where state='pending'),(select count(*) from subscriptions where status='Active'),
                     (select count(*) from orders o join payments p using(order_id) where {needs_action})""").fetchone()
        worker=app.extensions.get('box_worker')
        return render_template('owner.html',page=page,rows=rows,worker=worker,summary=summary,metrics=metrics,focus=focus)
