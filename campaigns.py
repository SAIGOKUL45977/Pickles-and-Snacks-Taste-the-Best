"""Owner campaign editor. Values are whole percent or integer paise."""
from datetime import datetime
from decimal import Decimal
import re
from uuid import UUID
from flask import g,request,abort,flash,redirect,render_template
from psycopg.rows import dict_row
from psycopg.errors import UniqueViolation
from scheduler import IST

SELECT = """
select c.id,c.code,c.kind,c.value,c.minimum,c.enabled,c.total_limit,c.per_user,c.revision,
       lower(valid) as starts,upper(valid) as ends, u.used,u.savings,
       case when not enabled then 'Disabled'
            when upper(valid)<=clock_timestamp() then 'Expired'
            when lower(valid)>clock_timestamp() then 'Scheduled'
            when u.used>=total_limit then 'Exhausted' else 'Active' end as status
from coupons c cross join lateral (
  select count(*) as used,coalesce(sum(amount),0) as savings
  from coupon_redemptions where coupon=c.id and not reversed
) u """

def number(raw, money=False):
    if not re.fullmatch(r'[0-9]{1,8}(?:[.][0-9]{1,2})?' if money else r'[0-9]{1,8}',raw):
        raise ValueError('Use whole numbers for percentages and limits, and up to two decimals for rupees.')
    n=int(Decimal(raw)*(100 if money else 1))
    if n>2147483647:raise ValueError('Amount is too large.')
    return n

def instant(value):
    if not value:return None
    try:return datetime.strptime(value,'%Y-%m-%dT%H:%M').replace(tzinfo=IST)
    except ValueError:raise ValueError('Check the start and end dates.') from None

def validate(f):
    code=f.get('code','').strip().upper()
    if not re.fullmatch('[A-Z0-9_-]{1,32}',code):
        raise ValueError('Use 1–32 letters, digits, underscores or hyphens.')
    kind=f.get('kind')
    if kind not in ('fixed','percent'):raise ValueError('Choose a discount type.')
    value=number(f.get('value',''),kind=='fixed')
    if not value or (kind=='percent' and value>100):
        raise ValueError('Enter a positive amount or a whole percentage from 1 to 100.')
    minimum=number(f.get('minimum',''),True)
    total=number(f.get('total_limit',''))
    personal=number(f.get('per_user',''))
    if not 1<=personal<=total:raise ValueError('Each customer must have at least one use, within the overall limit.')
    start,end=map(instant,(f.get('starts'),f.get('ends')))
    if start and end and end<=start:raise ValueError('The end must be later than the start.')
    return code,(kind,value,minimum,total,personal,start,end)

def change(q,ident,f):
    if ident:
        row=q('select code,revision from coupons where id=%s for update',(ident,)).fetchone()
        if not row:abort(404)
        if str(row[1])!=f.get('revision'):abort(409,'Coupon changed. Reload the coupon list.')
        if f.get('action')=='toggle':
            q('update coupons set enabled=not enabled,revision=revision+1 where id=%s',(ident,))
            return 'Coupon status updated.'
    code,params=validate(f)
    if not ident:
        q("""insert into coupons(code,kind,value,minimum,total_limit,per_user,valid,enabled)
             values(%s,%s,%s,%s,%s,%s,tstzrange(%s,%s,'[)'),false)""",(code,*params))
        return 'Coupon created. Enable it when ready.'
    if code!=row[0]:raise ValueError('The coupon code cannot be renamed.')
    used,most=q("""select coalesce(sum(n),0),coalesce(max(n),0) from
        (select count(*) n from coupon_redemptions where coupon=%s and not reversed group by user_id) a""",(ident,)).fetchone()
    if params[3]<used or params[4]<most:raise ValueError('Limits cannot fall below existing usage.')
    q("""update coupons set kind=%s,value=%s,minimum=%s,total_limit=%s,per_user=%s,
         valid=tstzrange(%s,%s,'[)'),revision=revision+1 where id=%s""",(*params,ident))
    return 'Coupon saved.'

def manage():
    if not g.owner:abort(403)
    key=request.args.get('edit')
    ident=UUID(key) if key and key!='new' else None
    error=None
    if request.method=='POST':
        if not key:abort(400)
        try:
            with g.db.transaction():
                g.store.identity(g.key,'owner')
                message=change(g.db.execute,ident,request.form)
            flash(message)
            return redirect('/admin/coupons')
        except UniqueViolation:error='This code already exists.'
        except ValueError as exc:error=str(exc)
    with g.db.cursor(row_factory=dict_row) as cur:
        if ident:
            current=cur.execute(SELECT+' where c.id=%s',(ident,)).fetchone()
            if not current:abort(404)
        else:current={}
        rows=[] if key else cur.execute(SELECT+' order by c.created_at desc,c.code').fetchall()
    defaults=dict(minimum='0',value='',total_limit=100,per_user=1,kind='percent',code='')
    if current:
        defaults.update(current)
        for name in ('starts','ends'):
            ts=current[name]
            defaults[name]=ts.astimezone(IST).strftime('%Y-%m-%dT%H:%M') if ts else ''
        for name in ('minimum','value'):
            if name=='minimum' or current['kind']=='fixed':defaults[name]=format(Decimal(current[name])/100,'.2f')
    if error:
        for name in ('minimum','value','kind','total_limit','per_user','starts','ends','code'):
            if name!='code' or not ident:defaults[name]=request.form.get(name,'')
    return render_template('owner.html',page='coupons',rows=rows,edit=key,form=defaults,
                           error=error,ist=IST),422 if error else 200
