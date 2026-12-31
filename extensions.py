from calendar import monthrange
from datetime import date,timedelta
from uuid import uuid4
from psycopg.types.json import Jsonb
from orders import Orders,money
from service import require

def next_date(start,code,anchor):
    if code=='weekly': return start+timedelta(days=7)
    year,m=divmod(start.year*12+start.month-1+{'monthly':1,'seasonal':3}[code],12)
    return date(year,m+1,min(anchor,monthrange(year,m+1)[1]))

class Demo(Orders):
    def _price(self,user,lines,code):
        subtotal=sum(x[4]*x[5] for x in lines)
        from delivery_rules import estimate
        fee,_=estimate(self.q,subtotal)
        if not code: return fee,subtotal+fee
        cid,kind,value,minimum,limit,personal=require(self.q("""select id,kind,value,minimum,total_limit,per_user from coupons
            where enabled and code=%s and valid @> clock_timestamp() for update""",(code.strip().upper(),)).fetchone())
        used,mine=self.q("""select count(*),count(*) filter(where user_id=%s)
            from coupon_redemptions where coupon=%s and not reversed""",(user,cid)).fetchone()
        require(used<limit and mine<personal and subtotal>=minimum)
        discount=min(subtotal,value if kind=='fixed' else (subtotal*value+50)//100)
        require(discount>0)
        return fee,subtotal+fee-discount,cid,discount
    def _redeem(self,user,oid,pricing):
        if len(pricing)>2:
            self.q('insert into coupon_redemptions(coupon,user_id,order_id,amount) values(%s,%s,%s,%s)',(pricing[2],user,oid,pricing[3]))
    def _after(self,oid):
        user,status,pid,state,amount=self._lock(oid)
        if status=='Cancelled':
            self.q('update coupon_redemptions set reversed=true where order_id=%s and not reversed',(oid,))
        # Sandbox only. No spending or public membership benefits.
        if status=='Delivered' and state=='paid' and amount>=100:
            self.q("""insert into loyalty_entries(user_id,order_id,points,reason)
                values(%s,%s,%s,'award') on conflict do nothing""",(user,oid,int(amount//100)))
        if state=='refunded':
            self.q("""insert into loyalty_entries(user_id,order_id,points,reason)
                select user_id,order_id,-points,'reversal' from loyalty_entries where order_id=%s and reason='award'
                on conflict do nothing""",(oid,))
    def review(self,token,line,rating,comment):
        with self.db.transaction():
            user=self.identity(token)
            require(type(rating) is int and 1<=rating<=5)
            product=require(self.q("""select product_id from order_items join orders using(order_id)
                where order_item_id=%s and user_id=%s and status='Delivered'""",(line,user)).fetchone())[0]
            return self.q("""insert into reviews(user_id,product_id,line,rating,comment) values(%s,%s,%s,%s,%s)
                on conflict(user_id,product_id) do update set rating=excluded.rating,comment=excluded.comment,state='pending'
                returning id""",(user,product,line,rating,comment)).fetchone()[0]
    def moderate(self,token,review,state):
        with self.db.transaction():
            self.identity(token,'owner')
            require(state in ('published','hidden'))
            require(self.q('update reviews set state=%s where id=%s returning id',(state,review)).fetchone())
    def rating(self,product):
        return self.q("select avg(rating) from reviews where product_id=%s and state='published'",(product,)).fetchone()[0]
    def _pack(self,v):
        return require(self.q("""select category,weight_grams,food_type,product_id,name,price_inr
          from product_variants join products using(product_id) where variant_id=%s and
          products.is_active and product_variants.is_active for share""",(v,)).fetchone())
    def publish(self,token,code,name,diet,price,slots):
        # Slots are (pack, quantity, price group, choices). Groups are owner-curated.
        with self.db.transaction():
            self.identity(token,'owner')
            require(slots and type(price) is int and price>0)
            version=self.q("select coalesce(max(version),0)+1 from plans where code=%s and diet=%s",(code,diet)).fetchone()[0]
            plan=self.q("insert into plans(code,version,name,diet,price) values(%s,%s,%s,%s,%s) returning id",(code,version,name,diet,price)).fetchone()[0]
            groups={}
            for pack,n,group,options in slots:
                info=self._pack(pack)
                require(type(n) is int and n>0 and (info[2]==diet or (diet=='Non-Veg' and info[2]=='Veg' and info[0]=='Snacks')) and groups.setdefault(pack,group)==group)
                slot=self.q("insert into plan_slots(plan,variant,qty,price_group) values(%s,%s,%s,%s) returning id",(plan,pack,n,group)).fetchone()[0]
                for alt in options:
                    require(alt!=pack and self._pack(alt)[:3]==info[:3] and groups.setdefault(alt,group)==group)
                    self.q('insert into slot_options(slot,variant) values(%s,%s)',(slot,alt))
            return plan
    def subscribe(self,token,plan,price,address,first,today):
        with self.db.transaction():
            user=self.identity(token)
            require(first>=today)
            contact=require(self.q('select recipient,phone,street,city,state,pin from addresses where user_id=%s and id=%s',(user,address)).fetchone())
            code=require(self.q("""select code from plans p where id=%s and price=%s and not exists
                (select from plans n where n.code=p.code and n.diet=p.diet and n.version>p.version)""",(plan,price)).fetchone())[0]
            sid=self.q("""insert into subscriptions(user_id,plan_id,status,delivery_address,is_demo,started_at,plan_version,next_date,anchor_day,contact)
                values(%s,%s,'Active',%s,true,now(),%s,%s,%s,%s) returning subscription_id""",
                (user,code,', '.join(contact[2:]),plan,first,first.day,Jsonb(dict(zip(('recipient','phone','street','city','state','pin'),contact))))).fetchone()[0]
            self._schedule(sid,plan,first)
            return sid
    def _schedule(self,sid,plan,day):
        self.q('insert into subscription_deliveries(subscription_id,plan,scheduled) values(%s,%s,%s)',(sid,plan,day))
    def _sub(self,sid,user=None):
        row=require(self.q("""select s.user_id,s.status,s.next_date,s.plan_version,s.plan_id,anchor_day,contact,p.diet,p.price
            from subscriptions s join plans p on p.id=s.plan_version where subscription_id=%s for update of s""",(sid,)).fetchone())
        require(user is None or user==row[0])
        return row
    def change(self,token,sid,target,today):
        with self.db.transaction():
            user=self.identity(token)
            _,state,day,plan,code,anchor,*_=self._sub(sid,user)
            require((state,target) in [('Active','Paused'),('Paused','Active'),('Active','Cancelled'),('Paused','Cancelled')])
            if target=='Cancelled' or (target=='Active' and day<today):
                self.q("""update subscription_deliveries set state=%s where subscription_id=%s and scheduled=%s""",
                    ('cancelled' if target=='Cancelled' else 'skipped',sid,day))
                if target=='Active':
                    while day<today: day=next_date(day,code,anchor)
                    self._schedule(sid,plan,day)
            self.q('update subscriptions set status=%s,next_date=%s where subscription_id=%s',(target,day,sid))
    def swap(self,token,sid,day,slot,variant):
        with self.db.transaction():
            user=self.identity(token)
            _,state,due,plan,*_=self._sub(sid,user)
            require(state=='Active' and day==due)
            original,qty=require(self.q("""select s.variant,s.qty from slot_options o join plan_slots s on s.id=o.slot
             where s.plan=%s and o.slot=%s and o.variant=%s""",(plan,slot,variant)).fetchone())
            require(self._pack(original)[:3]==self._pack(variant)[:3])
            require(self.q("select stock from inventory where variant_id=%s and stock>=%s for share",
                           (variant,qty)).fetchone())
            require(self.q("""update subscription_deliveries set slot=%s,variant=%s where subscription_id=%s and scheduled=%s
                 and slot is null and state in ('pending','shortage') returning id""",(slot,variant,sid,day)).fetchone())
    def notices(self,token):
        return self.q("""select subscription_id,scheduled from subscription_deliveries join subscriptions using(subscription_id)
            where user_id=%s and state='shortage'""",(self.identity(token),)).fetchall()
    def run_due(self,sid,day,today):
        # Private worker only. Dates are supplied by the trusted test clock.
        with self.db.transaction():
            user,status,due,plan,code,anchor,contact,diet,price=self._sub(sid)
            row=self.q("select id,slot,variant,order_id from subscription_deliveries where subscription_id=%s and scheduled=%s",(sid,day)).fetchone()
            if not row or day>today: return None
            ref,slot,alt,prior=row
            if prior: return prior
            if status!='Active' or day!=due: return None
            amounts={}
            try:
                for k,v,n in self.q('select id,variant,qty from plan_slots where plan=%s',(plan,)).fetchall():
                    if k==slot:
                        require(self._pack(v)[:3]==self._pack(alt)[:3])
                        v=alt
                    amounts[v]=amounts.get(v,0)+n
                lines=[]
                for v,n in sorted(amounts.items()):
                    cat,weight,food,p,name,unit=self._pack(v)
                    require((food==diet or (diet=='Non-Veg' and food=='Veg' and cat=='Snacks')) and self.q("select stock from inventory where variant_id=%s and stock>=%s for update",(v,n)).fetchone())
                    lines.append((v,p,name,weight,n,unit))
                subtotal=sum(x[4]*int(x[5]*100) for x in lines)
                require(subtotal>=price)
            except PermissionError:
                self.q("update subscription_deliveries set state='shortage' where id=%s",(ref,))
                return None
            # Dedicated closed basket, leaving the customer's live cart untouched.
            cart=self.q("insert into carts(user_id,state) values(%s,'ordered') returning id",(user,)).fetchone()[0]
            oid='BOX-'+uuid4().hex.upper()
            self.q("""insert into orders(order_id,user_id,total_inr,status,payment_method,payment_is_demo,delivery_address,
                placed_at,checkout_ref,cart_id,subtotal_inr,delivery_inr,discount_inr,delivery_contact,expected_by)
                values(%s,%s,%s,'Confirmed','COD',true,%s,now(),%s,%s,%s,0,%s,%s,%s)""",
                (oid,user,money(price),', '.join(contact[x] for x in ('street','city','state','pin')),ref,cart,money(subtotal),money(subtotal-price),Jsonb(contact),today+timedelta(days=5)))
            for v,p,name,weight,n,unit in lines:
                line=self.q("""insert into order_items(order_id,variant_id,product_id,product_name,weight_grams,quantity,unit_price_inr)
                 values(%s,%s,%s,%s,%s,%s,%s) returning order_item_id""",(oid,v,p,name,weight,n,unit)).fetchone()[0]
                self._move(v,-n,'sale',user,'Scheduled box',line)
            self.q("insert into order_events(order_id,status,actor,reason) values(%s,'Confirmed',%s,'Scheduled box')",(oid,user))
            pid=self.q("""insert into payments(user_id,attempt,cart_id,order_id,method,amount,state)
                values(%s,%s,%s,%s,'COD',%s,'unpaid') returning id""",(user,ref,cart,oid,money(price))).fetchone()[0]
            self._event(pid,'unpaid',money(price),uuid4())
            self.q("update subscription_deliveries set state='ordered',order_id=%s where id=%s",(oid,ref))
            self._advance(sid,plan,day,code,anchor,today)
            return oid
    def skip_shortage(self,token,sid,day,today):
        with self.db.transaction():
            user=self.identity(token)
            _,status,due,plan,code,anchor,*_=self._sub(sid,user)
            require(status=='Active' and due==day)
            require(self.q("""update subscription_deliveries set state='skipped' where subscription_id=%s
                 and scheduled=%s and state='shortage' returning id""",(sid,day)).fetchone())
            self._advance(sid,plan,day,code,anchor,today)

    def _advance(self,sid,plan,day,code,anchor,today):
        nxt=next_date(day,code,anchor)
        # Never create a backlog of orders when the preview resumes.
        while nxt<=today:
            self.q("""insert into subscription_deliveries(subscription_id,plan,scheduled,state)
                values(%s,%s,%s,'skipped')""",(sid,plan,nxt))
            nxt=next_date(nxt,code,anchor)
        self.q('update subscriptions set next_date=%s where subscription_id=%s',(nxt,sid))
        self._schedule(sid,plan,nxt)
