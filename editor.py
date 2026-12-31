"""Owner-only product changes for the disposable local store."""
import io
import re
from decimal import Decimal
from uuid import uuid4
import psycopg
from PIL import Image, ImageOps
from flask import request, g, abort, render_template, redirect, flash, Response

def check(ok, message):
    if not ok:
        raise ValueError(message)

def photo_bytes(upload):
    raw = upload.read(2_097_153)
    check(len(raw) <= 2_097_152, 'Each photo must be at most 2 MB.')
    try:
        with Image.open(io.BytesIO(raw), formats=['PNG','JPEG','WEBP']) as im:
            if im.width * im.height > 12000000 or im.is_animated:
                raise OSError()
            clean = ImageOps.exif_transpose(im).convert('RGB')
            clean.thumbnail((1400,1400))
            out = io.BytesIO()
            clean.save(out,'WEBP',quality=86,exif=b'',icc_profile=b'')
            return out.getvalue()
    except (OSError, Image.DecompressionBombError, ValueError, SyntaxError, EOFError) as exc:
        raise ValueError('Use a valid still JPEG, PNG or WebP up to 12 megapixels.') from exc

def state(q,pid,lock=False):
    p=q("""select product_id,name,category,food_type,description,ingredients,allergens,is_active,revision
        from products where product_id=%s""" + (' for update' if lock else ''),(pid,)).fetchone()
    if not p: abort(404)
    packs=q("""select variant_id,weight_grams,price_inr,stock,version from product_variants
        join inventory using(variant_id) where product_id=%s order by weight_grams""" +
        (' for update' if lock else ''),(pid,)).fetchall()
    photos=q('select image_id,is_cover,variant_id,alt_text,source from product_images where product_id=%s order by sort_order,image_id',(pid,)).fetchall()
    return p,packs,photos

def save(pid):
    f=request.form
    q=g.db.execute
    new=pid=='new'
    name,cat,diet,desc,ingredients,allergens=[f.get(k,'').strip() for k in
        ('name','category','diet','description','ingredients','allergens')]
    check(0<len(name)<=90 and 0<len(desc)<=900 and max(len(ingredients),len(allergens))<=500,
          'Check the product name and description lengths.')
    check(cat in ('Pickles','Snacks') and diet in ('Veg','Non-Veg'),'Choose a category and diet.')
    fields=[f.getlist(k) for k in ('grams','price','stock','version')]
    check(1<=len(fields[0])<=24 and len(set(map(len,fields)))==1,'Provide 1 to 24 complete packs.')
    packs={}
    for grams,price,stock,ver in zip(*fields):
        check(re.fullmatch('[1-9][0-9]{0,5}',grams) and re.fullmatch('[0-9]{1,7}',stock)
              and re.fullmatch('[0-9]{1,7}([.][0-9]{1,2})?',price) and Decimal(price)>0,
              'Use positive whole grams, a positive price with up to two decimals and whole nonnegative stock.')
        check(int(grams) not in packs,'Each weight must be unique.')
        packs[int(grams)]=(Decimal(price),int(stock),ver)
    uploads=[u for u in request.files.getlist('photos') if u.filename]
    check(len(uploads)<=5,'Choose at most five photos.')
    images=[photo_bytes(u) for u in uploads]
    values=(name,cat,diet,desc,ingredients,allergens)
    with g.db.transaction():
        actor=g.store.identity(g.key,'owner')
        if new:
            pid="P%03d"%q("select nextval('editor_id')").fetchone()[0]
            q("""insert into products(name,category,food_type,description,ingredients,allergens,product_id,
                tags,is_active,created_at) values(%s,%s,%s,%s,%s,%s,%s,'{}',true,now())""",values+(pid,))
        p,old,photos=state(q,pid,True)
        check(new or f.get('revision')==str(p[8]),'Product changed. Reload to see the latest version.')
        active=f.get('visibility','live')=='live'
        if not active or (cat,diet)!=p[2:4]:
            used=q("""select 1 from product_variants where product_id=%s and variant_id in
                (select variant from plan_slots union select variant from slot_options) limit 1""",(pid,)).fetchone()
            check(not used,'This product belongs to a subscription box. Replace it there before archiving or reclassifying.')
        q("""update products set name=%s,category=%s,food_type=%s,description=%s,ingredients=%s,
             allergens=%s,is_active=%s,archived_at=case when %s then null else now() end,
             revision=revision+1 where product_id=%s""",values+(active,active,pid))
        for vid,w,cost,count,version in old:
            check(w in packs and packs[w][2]==str(version),'Pack or stock changed. Reload before saving.')
            price,stock,_=packs.pop(w)
            if price!=cost:
                q('update product_variants set price_inr=%s where variant_id=%s',(price,vid))
            if stock!=count:
                reason=f.get('reason','').strip()
                check(0<len(reason)<=180,'Explain the stock change before saving.')
                g.store.adjust(g.key,vid,version,stock,reason,uuid4())
        for w,(price,stock,ver) in packs.items():
            check(ver=='','Reload before adding this pack.')
            vid=uuid4()
            q("""insert into product_variants(variant_id,product_id,weight_grams,sku,price_inr,is_active,created_at)
              values(%s,%s,%s,%s,%s,true,now())""",(vid,pid,w,f'JC-{pid}-{w}',price))
            q('insert into inventory(variant_id,stock,updated_at) values(%s,0,now())',(vid,))
            if stock:g.store._move(vid,stock,'adjust',actor,'Opening stock')
        keep=[]
        shared=[]
        linked=set()
        valid={str(row[0]) for row in old}
        q('update product_images set is_cover=false where product_id=%s',(pid,))
        for iid,cover,vid,alt,source in photos:
            if str(iid) in f.getlist('remove'):
                q('delete from product_images where image_id=%s',(iid,))
                continue
            key=str(iid)
            pack=f.get('pack_'+key,str(vid or ''))
            alt=f.get('alt_'+key,alt).strip()
            source=f.get('source_'+key,source).strip()
            check(0<len(alt)<=160 and 0<len(source)<=180,'Enter photo descriptions and credits.')
            check(not pack or pack in valid,'Choose a weight from this product.')
            if pack:
                check(pack not in linked,'Choose only one photo per weight.')
                linked.add(pack)
            else:shared.append(key)
            q('update product_images set variant_id=%s,alt_text=%s,source=%s where image_id=%s',
              (pack or None,alt,source,iid))
            keep.append(key)
        check(len(keep)+len(images)<=5,'Keep up to five photos per product.')
        check(int(pid[1:])<=15 or keep or images,'Upload at least one product photo.')
        for i,data in enumerate(images):
            iid=uuid4()
            q("""insert into product_images(image_id,product_id,object_path,alt_text,source,sort_order,preview_bytes)
                values(%s,%s,%s,%s,'demo upload',%s,%s)""",(iid,pid,f'{iid}.webp',name,len(photos)+i,data))
            keep.append(str(iid))
            shared.append(str(iid))
        if keep:
            chosen=f.get('cover')
            if chosen=='upload' and images:chosen=keep[-len(images)]
            check(shared,'Keep a shared cover for all weights.')
            check(chosen not in keep or chosen in shared,'The cover must be shared across weights.')
            if chosen not in shared:chosen=next((str(k) for k,c,*_ in photos if c and str(k) in shared),shared[0])
            q('update product_images set is_cover=true where product_id=%s and image_id=%s',(pid,chosen))
    return pid

def install(app):
    @app.get('/media/<uuid:iid>')
    def media(iid):
        row=g.db.execute("""select preview_bytes from product_images join products using(product_id)
            where image_id=%s and (is_active or %s)""",(iid,g.owner)).fetchone()
        if not row:abort(404)
        return Response(row[0],mimetype='image/webp',headers={'X-Content-Type-Options':'nosniff'})

    @app.get('/admin/products')
    def products_admin():
        if not g.owner:return redirect('/admin/login')
        rows=g.db.execute("""select product_id,name,products.is_active,count(*),sum(stock),min(price_inr)
            from products join product_variants using(product_id) join inventory using(variant_id)
            group by products.product_id order by products.is_active desc, name""").fetchall()
        return render_template('owner.html',page='products',catalogue=rows)

    @app.route('/admin/products/<pid>',methods=['GET','POST'])
    def edit_product(pid):
        if not g.owner:abort(403)
        error=None
        if request.method=='POST':
            try:
                pid=save(pid)
                flash('Product saved.')
                return redirect('/admin/products/'+pid)
            except ValueError as exc:error=str(exc)
            except psycopg.IntegrityError:error='Product conflict. Check pack details.'
        p,packs,photos=state(g.db.execute,pid) if pid!='new' else (None,[],[])
        return render_template('owner.html',page='products',editing=True,p=p,packs=packs,photos=photos,error=error),409 if error else 200
