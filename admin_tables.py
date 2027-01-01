"""Owner-only lists for the local store. Filter before paging, including status counts."""
from flask import request, g, render_template, url_for, flash, redirect, abort
from psycopg.rows import dict_row
from uuid import UUID
import re

ACTION = """(o.status in ('Confirmed','Processing','Shipped')
    or (o.status='Delivered' and p.state='unpaid') or p.state='refund_due')"""
NEXT = {'Confirmed':'Processing', 'Processing':'Shipped', 'Shipped':'Delivered'}
QUERIES = {
    'products': """select p.product_id as id,p.name,p.category,p.food_type,p.is_active as live,
        count(*) as packs, sum(i.stock) as units,min(v.price_inr) as price,
        (select image_id from product_images a where a.product_id=p.product_id
         order by is_cover desc,sort_order,image_id limit 1) as photo,
        (select round(avg(rating),1) from reviews r
         where r.product_id=p.product_id and r.state='published') as rating
        from products p join product_variants v using(product_id) join inventory i using(variant_id)
        group by p.product_id order by p.is_active desc,p.name,p.product_id""",
    'stock': """select p.name,p.category,p.product_id as id,v.sku,v.variant_id,v.weight_grams as grams,
        i.stock,i.version,gen_random_uuid() as event
        from inventory i join product_variants v using(variant_id) join products p using(product_id)
        order by i.stock,v.sku""",
    'orders': f"""select o.order_id as id,o.status,o.total_inr as total,p.state,o.payment_method as method,
        gen_random_uuid() as event,u.name,o.placed_at at time zone 'Asia/Kolkata' as placed,
        o.delivery_address as address,o.delivery_contact as contact,o.subtotal_inr as subtotal,
        o.delivery_inr as delivery,o.discount_inr as discount,{ACTION} as attention,
        (select string_agg(product_name,' ' order by order_item_id) from order_items
         where order_id=o.order_id) as names
        from orders o join payments p using(order_id) join users u on u.user_id=o.user_id
        order by o.placed_at desc,o.order_id""",
    'customers': """select u.name,u.email,u.phone,u.created_at at time zone 'Asia/Kolkata' as joined,
        (select count(*) from orders o where o.user_id=u.user_id) as purchases,
        exists(select from subscriptions s where s.user_id=u.user_id and s.status='Active') as subscribed
        from users u where account_role='customer' order by u.created_at desc,u.user_id"""
}
SEARCH = {'products':('id','name','category','food_type'), 'stock':('id','name','sku','grams'),
          'orders':('id','name','names'), 'customers':('name','email','phone')}

def filters(page):
    if page=='orders':
        return [('focus','Needs action',lambda r:r['attention'])]+[
            (s,s,lambda r,key=s:r['status']==key) for s in ('Confirmed','Processing','Shipped','Delivered','Cancelled')]
    if page=='stock':
        return [('ok','In stock',lambda r:r['stock']>5),('low','Low stock',lambda r:0<r['stock']<=5),
                ('empty','Out of stock',lambda r:r['stock']==0),('focus','5 or fewer',lambda r:r['stock']<=5)]
    if page=='products':
        return [('veg','Veg pickles',lambda r:r['category']=='Pickles' and r['food_type']=='Veg'),
                ('meat','Non-veg pickles',lambda r:r['category']=='Pickles' and r['food_type']=='Non-Veg'),
                ('snacks','Snacks',lambda r:r['category']=='Snacks'),('archive','Archived',lambda r:not r['live'])]
    return [('active','Active plan',lambda r:r['subscribed']),('buyers','With orders',lambda r:r['purchases']),
            ('new','No orders',lambda r:not r['purchases'])]

def listing(page):
    if not g.owner: abort(403)
    term=request.args.get('q','').strip()[:100]
    tabs=[('all','All '+page,lambda r:True)]+filters(page)
    by_key={k:fn for k,_,fn in tabs}
    key='focus' if request.args.get('focus')=='1' else request.args.get('filter','all')
    if key not in by_key: key='all'
    number=max(1,request.args.get('p',1,type=int))
    def link(tab=key,pg=1,query=term):
        args={}
        if tab=='focus': args['focus']=1
        elif tab!='all': args['filter']=tab
        if pg>1: args['p']=pg
        if query: args['q']=query
        return url_for('products_admin',**args) if page=='products' else url_for('admin',page=page,**args)
    if request.method=='POST':
        f=request.form
        try:
            if page=='stock':
                stock=int(f['stock'])
                g.store.adjust(g.key,UUID(f['variant']),int(f['version']),stock,
                               f'Owner set stock to {stock} in Stock',UUID(f['event']))
                flash('Stock updated.')
            elif page=='orders':
                target=f['target']
                if target in ('capture','refund'):
                    from gateway import admin_refund
                    if target=='refund' and admin_refund(f['oid']):return redirect(link(pg=number))
                    g.store.settle(g.key,f['oid'],target,UUID(f['event']))
                elif target in (*NEXT.values(),'Cancelled'):
                    g.store.transition(g.key,f['oid'],target,'Owner changed status to '+target,True)
                else:
                    abort(400)
                flash('Order updated.')
            else: abort(405)
        except (PermissionError,ValueError):
            flash('No change saved. Check the current stock or order status and try again.','validation')
        return redirect(link(pg=number))
    with g.db.cursor(row_factory=dict_row) as cursor:
        records=cursor.execute(QUERIES[page]).fetchall()
    if term:
        # Accept the customer-facing receipt label, the short table ID or a full ID.
        ref=re.fullmatch(r'(?:(order|pantry box)\s*)?#\s*([0-9a-f]{8})',term,re.I) if page=='orders' else None
        if ref:
            prefix={'order':'ORD-', 'pantry box':'BOX-'}.get((ref[1] or '').casefold())
            records=[r for r in records if (not prefix or r['id'].startswith(prefix))
                     and r['id'].split('-')[-1].startswith(ref[2].upper())]
        else:
            records=[r for r in records if term.casefold() in ' '.join(str(r[k] or '') for k in SEARCH[page]).casefold()]
    pills=[(k,label,sum(bool(fn(r)) for r in records)) for k,label,fn in tabs]
    matched=[r for r in records if by_key[key](r)]
    size=25
    pages=max(1,(len(matched)+size-1)//size)
    number=min(number,pages)
    start=(number-1)*size
    rows=matched[start:start+size]
    if rows and page=='orders':
        lookup={r['id']:r for r in rows}
        for row in rows: row['packs']=[]
        for oid,name,grams,n,total in g.db.execute("""select order_id,product_name,weight_grams,quantity,line_total_inr
                from order_items where order_id=any(%s::text[]) order by order_item_id""",(list(lookup),)):
            lookup[oid]['packs'].append((name,grams,n,total))
    return render_template('owner.html',page=page,table=True,rows=rows,term=term,tabs=pills,
        selected=key,link=link,number=number,pages=pages,start=start,total=len(matched),next_state=NEXT)
