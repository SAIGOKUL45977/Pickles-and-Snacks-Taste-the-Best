"""Loopback-only demo storefront. No production connection fallback."""
import secrets
from decimal import Decimal
from uuid import UUID,uuid4
import psycopg
from account import delivery, delivery_options, install_accounts
from flask import url_for,Flask,g,session,request,redirect,render_template,flash,abort,jsonify
from db_portfolio import PortfolioCatalog
from extensions import Demo
from service import MAX_PER_PACK

def build(reader,writer,*,setup=None,gateway=None,hosted_domain=None,signing_key=None):
    app=Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_bytes(32),OWNER_SETUP=setup or secrets.token_urlsafe(24),SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_NAME='jaadi_review_04',TRUSTED_HOSTS=['localhost','127.0.0.1'],MAX_CONTENT_LENGTH=16384)
    if hosted_domain:
        if not signing_key:
            raise ValueError('Missing server session key')
        app.config.update(HOSTED_DOMAIN=hosted_domain,TRUSTED_HOSTS=[hosted_domain],
                          SECRET_KEY=signing_key,OWNER_SETUP=setup,SESSION_COOKIE_NAME='__Host-jaadi',
                          SESSION_COOKIE_SECURE=True,SESSION_COOKIE_HTTPONLY=True,
                          SESSION_COOKIE_PATH='/',PREFERRED_URL_SCHEME='https')
    app.jinja_env.globals['cart_limit'] = MAX_PER_PACK
    app.extensions['razorpay']=gateway
    app.jinja_env.globals['online_enabled']=gateway is not None
    catalog=PortfolioCatalog(reader)
    def gallery(pid,variant=None):
        if 'photos' not in g:
            g.photos={}
            for product,pack,image,alt in g.db.execute(
                    'select product_id,variant_id,image_id,alt_text from product_images order by is_cover desc,sort_order,image_id'):
                g.photos.setdefault((product,str(pack)),[]).append((image,alt))
        shared=g.photos.get((pid,'None'),[])
        return g.photos.get((pid,str(variant)),[])+shared if variant else shared

    @app.template_global()
    def pack_photo(variant):
        if 'photo_products' not in g:
            g.photo_products={str(v):pid for v,pid in g.db.execute(
                'select variant_id,product_id from product_variants where is_active')}
        pid=g.photo_products.get(str(variant))
        if pid:
            images=gallery(pid,variant)
            if images:return images[0]
        return None

    @app.template_filter()
    def per100(v):
        return format(Decimal(v['Price'])*100/v['WeightGrams'], '.2f').removesuffix('.00')

    def listing(p):
        live=[v for v in p['Variants'] if v['Stock']]
        p['best']=min(live,key=lambda v:(Decimal(v['Price']),v['WeightGrams']),default=None)
        p['gallery']=gallery(p['ProductID'])
        return p
    def view(page,**context):
        held = g.auth and page not in ('plans','error') and g.db.execute(
            '''select 1 from subscriptions s join subscription_deliveries d using(subscription_id)
               where user_id=%s and status='Active' and scheduled=next_date and state='shortage' ''',
            (g.store.identity(g.token),)).fetchone()
        return render_template('shop.html',page=page,held=held,**context)
    @app.before_request
    def begin():
        if hosted_domain:
            if not request.is_secure or request.host != hosted_domain:
                abort(400)
            if request.endpoint=='static' and request.view_args.get('filename','').lower().endswith(('.htm','.html')):
                abort(404)
            if setup and request.endpoint not in ('owner_login','static','tab_state','health'):
                return 'Private enrollment in progress.',503
        if request.endpoint in ('static','health'):
            # Let Flask reject unsupported methods before opening a shopper session.
            return
        if request.endpoint=='edit_product':
            request.max_content_length=11*1024*1024
        if request.endpoint=='razorpay_hook':
            # A machine endpoint. It checks the raw body signature and ignores cookies.
            request.max_content_length=65536
            return
        if request.endpoint=='tab_state':
            return
        g.tab_id=session.setdefault('tab_id',secrets.token_urlsafe(12))
        g.csrf=session.setdefault('csrf',secrets.token_urlsafe())
        if request.method=='POST' and request.form.get('csrf')!=g.csrf: abort(403)
        g.db=writer()
        g.store=Demo(g.db,request.host.split(':')[0])
        g.auth='auth' in session
        g.token=bytes.fromhex(session.get('auth') or session.get('guest',''))
        g.count=0
        g.owner=False
        if 'owner' in session:
            try:
                g.key=bytes.fromhex(session['owner'])
                g.store.identity(g.key,'owner')
            except PermissionError:
                session.clear()
                return redirect('/admin/login')
            g.owner=True
            if not request.path.startswith('/admin/') and request.path!='/logout':
                if request.method!='GET' or request.endpoint not in ('home','story','shop','product','media'):abort(403)
        if g.token:
            try:
                g.count=sum(g.store.items(g.token,not g.auth).values())
            except PermissionError:
                session.clear()
                return redirect('/login')
    @app.teardown_request
    def close(exc):
        if 'db' in g:g.db.close()
    @app.after_request
    def headers(r):
        if request.endpoint!='static':r.headers['Cache-Control']='no-store'
        return r
    @app.errorhandler(PermissionError)
    @app.errorhandler(ValueError)
    @app.errorhandler(psycopg.IntegrityError)
    def invalid(exc):
        return view('error'),409
    @app.get('/tab-state')
    def tab_state():
        # A display marker only. Never expose an authentication or form token.
        return jsonify(tab=session.get('tab_id'))

    @app.errorhandler(403)
    def forbidden(error):
        if request.endpoint in ('orders','detail','repeat','account','cart','checkout','plans','wishlist','payment_page','logout','admin'):
            return render_template('access_notice.html',owner='owner' in session),403
        return error

    @app.get('/')
    def home():
        featured=[listing(p) for p in catalog.list_products(limit=100) if 'bestseller' in p['Tags'] and p['TotalStock']]
        return view('home',items=sorted(featured,key=lambda p:int(p['Tags'][1]))[:6])
    @app.get('/our-story')
    def story():
        return view('story')
    @app.get('/products')
    def shop():
        filters={k:request.args.get(k,'').strip() or None for k in ('category','food_type','search')}
        if filters['search']:
            filters['search']=filters['search'][:120]
        items=catalog.list_products(**filters,limit=100)
        alternatives=[]
        if not items:
            for key,label in [('category','All categories'),('search','Clear product name'),
                              ('food_type','Include all diets')]:
                if not filters[key]:continue
                remaining={k:v for k,v in filters.items() if k!=key and v}
                if remaining and catalog.list_products(**remaining,limit=1):
                    alternatives.append((label,remaining))
        items=list(map(listing,items))
        items.sort(key=lambda p:int(p['Tags'][1]) if 'bestseller' in p['Tags'] else 999)
        stats={pid:(score,count) for pid,score,count in g.db.execute(
            """select product_id,round(avg(rating),1),count(*) from reviews
               where state='published' and product_id=any(%s::text[]) group by product_id""",
            ([p['ProductID'] for p in items],))}
        for item in items:
            item['score'],item['votes']=stats.get(item['ProductID'],(None,0))
            for pack in item['Variants']:
                photos=gallery(item['ProductID'],pack['VariantID'])
                pack['cover']=photos[0] if photos else None
        return view('shop',items=items,filters=filters,alternatives=alternatives)
    @app.get('/product/<pid>')
    @app.get('/api/inventory/<pid>')
    def product(pid):
        p=listing(catalog.get_product(pid) or abort(404))
        key=request.args.get('variant_id')
        v=next((v for v in p['Variants'] if v['VariantID']==key),None) if key else p['best'] or next(iter(p['Variants']),None)
        if not v:abort(404)
        if request.path.startswith('/api/'):return jsonify(catalog.get_inventory(pid,v['VariantID']))
        p['gallery']=gallery(pid,v['VariantID'])
        p['ingredients'],p['allergens']=g.db.execute('select ingredients,allergens from products where product_id=%s',(pid,)).fetchone()
        current=g.store.items(g.token,not g.auth).get(UUID(v['VariantID']),0) if g.token else 0
        return view('product',p=p,v=v,remaining=max(0,min(v['Stock'], MAX_PER_PACK)-current),saved=g.auth and pid in g.store.wishlist(g.token),
            reviews=g.db.execute("select rating,comment from reviews where product_id=%s and state='published' order by created_at desc",(pid,)).fetchall(),rating=g.store.rating(pid))
    @app.route('/<any(login,register):action>',methods=['GET','POST'])
    def login(action):
        if g.auth:return redirect('/my-orders')
        box=request.args.get('box','')
        if box:
            try:box=str(UUID(box))
            except ValueError:box=''
        if request.method=='GET':return view(action,box=box)
        f=request.form
        try:
            with g.db.transaction():
                if action=='register':g.store.register(f['name'],f['email'],f['password'])
                token=g.store.login(f['email'],f['password'])
        except (psycopg.IntegrityError,PermissionError):
            flash('Check your email and password.' if action=='login' else
                  'Check your details or sign in if you already have an account.','validation')
            return view(action,box=box),422
        guest=session.get('guest')
        session.clear()
        session['auth']=token.hex()
        if guest and g.count:session['pending']=guest
        if box:
            if guest and g.count:flash('Your guest items are waiting in Cart.')
            return redirect(url_for('plans',box=box))
        return redirect('/cart')
    @app.post('/logout')
    def logout():
        if g.owner:g.store.logout(g.key)
        if g.auth:g.store.logout(g.token)
        session.clear()
        return redirect('/')
    @app.post('/merge')
    def merge():
        if not g.auth or 'pending' not in session:abort(403)
        choice=request.form.getlist('answer')
        guest=bytes.fromhex(session['pending'])
        confirm=session.pop('discard_check',None)
        try:
            if choice==['yes']:
                g.store.merge(g.token,guest)
                flash('Guest items added to your account cart.')
            elif choice==['no']:
                return redirect('/cart?review=discard')
            elif choice==['cancel']:
                return redirect('/cart')
            elif choice==['discard'] and confirm and request.form.getlist('check')==[confirm['key']]:
                g.store.discard_guest(guest,confirm['items'])
                flash('Guest items discarded. Your account cart is unchanged.')
            else:
                abort(400)
        except (PermissionError,ValueError):
            flash('The cart or available stock changed. Review your items again.','validation')
            return redirect('/cart')
        session.pop('pending')
        return redirect('/cart')
    from cart_review import review_cart
    app.post('/cart/review')(review_cart)
    @app.route('/cart',methods=['GET','POST'])
    def cart():
        if request.method=='POST':
            f=request.form
            v=UUID(f['variant'])
            if not g.token:
                g.token=g.store.guest()
                session['guest']=g.token.hex()
            with g.db.transaction():
                key=g.store._cart(g.token,not g.auth)
                mode=f['mode']
                if mode=='remove':
                    g.db.execute('delete from cart_items where cart_id=%s and variant_id=%s',(key,v))
                else:
                    n=int(f['qty'])
                    if not 1<=n<=MAX_PER_PACK or mode not in ('add','update'):abort(400)
                    if mode=='add':
                        n+=(g.db.execute('select quantity from cart_items where cart_id=%s and variant_id=%s',(key,v)).fetchone() or (0,))[0]
                    g.store._put(key,v,n)
            if request.headers.get('X-Jaadi-Cart')=='count':
                items=g.store.items(g.token,not g.auth)
                return jsonify(count=sum(items.values()),quantity=items.get(v,0))
            return redirect('/cart')
        rows=[]
        icons={}
        if g.token:
            items=g.store.items(g.token,not g.auth)
            for p in catalog.list_products(limit=100):
                for v in p['Variants']:
                    n=items.pop(UUID(v['VariantID']),0)
                    if n:
                        icons[v['VariantID']]=p['ProductID']
                        rows.append((p['Name'],v['VariantID'],v['WeightLabel'],n,Decimal(v['Price'])*n,v['Stock']))
            rows.extend(('Unavailable',k,'',n,0,0) for k,n in items.items())
        from delivery_rules import estimate
        total=sum(r[4] for r in rows)
        fee,gap=estimate(g.db.execute,int(total*100)) if rows else (0,None)
        pending=[]
        check=None
        if g.auth and 'pending' in session:
            session.pop('discard_check',None)
            try:
                pending=g.store.guest_preview(bytes.fromhex(session['pending']))
            except PermissionError:
                flash('This guest cart is no longer available.','validation')
            if not pending:
                session.pop('pending')
            elif request.args.get('review')=='discard':
                check=secrets.token_urlsafe()
                session['discard_check']={'key':check,'items':{str(r[0]):r[3] for r in pending}}
        counts={str(r[1]):r[3] for r in rows}
        blocked=any(n+counts.get(str(k),0)>min(stock, MAX_PER_PACK) for k,_,_,n,_,stock in pending)
        return view('cart',rows=rows,total=total,fee=fee,gap=gap,pending=pending,icons=icons,
                    check=check,counts=counts,blocked=blocked)
    @app.route('/checkout',methods=['GET','POST'])
    def checkout():
        if not g.auth:return redirect('/login')
        if request.method=='GET':
            if len(request.args.getlist('coupon'))>1:
                flash('Use one coupon per order.','validation')
                return redirect('/checkout')
            code=request.args.get('coupon','').strip().upper()
            try:quote=g.store.quote(g.token,code)
            except PermissionError:
                if code:
                    flash('Coupon unavailable. Check the code, minimum spend, dates and usage limits.','validation')
                    return redirect('/checkout')
                flash('Check quantities and pack availability.','validation')
                return redirect('/cart')
            session['coupon']=code
            ref=uuid4()
            session['review']=(ref,quote)
            return view('checkout',ref=ref,quote=quote,**delivery_options())
        f=request.form
        ref=UUID(f['ref'])
        if 'review' not in session or session['review'][0]!=ref:abort(409)
        if 'coupon_action' in f:
            from checkout_coupon import refresh
            return refresh(view)
        if request.headers.get('X-Checkout-Quote'):
            abort(400)
        from gateway import start, outstanding
        if f.getlist('method')==['Razorpay']:
            return start(ref)
        if f.getlist('method')!=['COD'] or f.getlist('result') not in ([],['success']):
            abort(400)
        with g.db.transaction():
            g.db.execute('select user_id from users where user_id=%s for no key update',(g.store.identity(g.token),))
            prior=g.db.execute('select order_id from payments where user_id=%s and attempt=%s',(g.store.identity(g.token),ref)).fetchone()
            if prior:
                if prior[0]:return redirect('/order/'+prior[0])
                return redirect('/cart')
            active=outstanding(g.store.identity(g.token))
            if active:return redirect('/pay/'+str(active))
            if g.db.execute('select 1 from razorpay_attempts where ref=%s',(ref,)).fetchone():abort(409)
            with delivery(f) as address:
                oid,state=g.store.checkout(g.token,ref,session['review'][1],address,code=session.get('coupon'))
        return redirect('/order/'+oid)
    @app.get('/my-orders')
    def orders():
        if not g.auth:return redirect('/login')
        user=g.store.identity(g.token)
        groups={'all':None,'active':['Confirmed','Processing','Shipped'],
                'delivered':['Delivered'],'cancelled':['Cancelled']}
        group=request.args.get('show','all')
        number=request.args.get('page',1,type=int)
        if group not in groups or not 1<=number<=100000:abort(404)
        # Select orders first so an order with several sizes never spans pages.
        limit=8
        records=g.db.execute("""
            with page as (
                select o.order_id,o.status,o.total_inr,o.placed_at,o.expected_by,p.state,p.method
                from orders o join payments p using(order_id)
                where o.user_id=%s and (%s::text[] is null or o.status=any(%s::text[]))
                order by o.placed_at desc,o.order_id desc limit %s offset %s
            )
            select page.*,i.product_id,i.variant_id,i.product_name,i.weight_grams,i.quantity
            from page join order_items i using(order_id)
            order by placed_at desc,order_id desc,i.order_item_id
        """,(user,groups[group],groups[group],limit+1,(number-1)*limit)).fetchall()
        from zoneinfo import ZoneInfo
        local=ZoneInfo('Asia/Kolkata')
        orders_by_id={}
        for oid,status,total,placed,eta,state,method,pid,variant,name,weight,qty in records:
            if oid not in orders_by_id:
                orders_by_id[oid]=dict(oid=oid,status=status,total=total,date=placed.astimezone(local),
                                       eta=eta,state=state,method=method,packs=[],count=0)
            order=orders_by_id[oid]
            order['packs'].append((pid,variant,name,weight,qty))
            order['count']+=qty
        if number>1 and not orders_by_id:abort(404)
        from gateway import pending
        return view('orders',attempts=pending(user),history=list(orders_by_id.values())[:limit],group=group,
                    number=number,more=len(orders_by_id)>limit)
    @app.route('/order/<oid>/again',methods=['GET','POST'])
    def repeat(oid):
        from repeat_order import repeat_order
        return repeat_order(oid,view)

    @app.route('/order/<oid>',methods=['GET','POST'])
    def detail(oid):
        if not g.auth:abort(404)
        head,events=g.store.detail(g.token,oid) or abort(404)
        challenge=None
        if request.method=='POST':
            action=request.form.getlist('action')
            previous=session.pop('cancel_review',None)
            if head[0]!='Confirmed':
                return render_template('access_notice.html',changed=oid),409
            if action==['review']:
                challenge=secrets.token_urlsafe()
                session['cancel_review']=[oid,challenge]
            elif action==['keep']:
                return redirect('/order/'+oid)
            elif (action==['confirm'] and previous and previous[0]==oid
                  and request.form.getlist('check')==[previous[1]]):
                g.store.transition(g.token,oid,'Cancelled','Customer request')
                return redirect('/order/'+oid)
            else:
                abort(400)
        from zoneinfo import ZoneInfo
        local=ZoneInfo('Asia/Kolkata')
        events=[(status,time.astimezone(local).strftime('%d %b %Y · %I:%M %p IST')) for status,time in events]
        rows=g.db.execute('select product_id,variant_id,product_name,weight_grams,quantity,line_total_inr from order_items where order_id=%s order by order_item_id',(oid,)).fetchall()
        lines=g.db.execute("""select distinct on (i.product_id)
            i.order_item_id,i.product_name,r.rating,r.comment,r.state
            from order_items i left join reviews r on r.product_id=i.product_id and r.user_id=%s
            where i.order_id=%s order by i.product_id,i.order_item_id""",(g.store.identity(g.token),oid)).fetchall()
        costs=g.db.execute('select subtotal_inr,discount_inr,delivery_inr,placed_at from orders where order_id=%s',(oid,)).fetchone()
        return view('detail',challenge=challenge,placed=costs[3].astimezone(local),costs=costs,lines=lines,head=head,oid=oid,rows=rows,events=events)
    from extra import connect
    connect(app,catalog,view,listing)
    from editor import install
    install(app)
    install_accounts(app,view)
    import recovery
    recovery.install(app,view)
    import loyalty
    loyalty.install(app,view)
    from gateway import install as payments
    payments(app,writer,view)
    return app
