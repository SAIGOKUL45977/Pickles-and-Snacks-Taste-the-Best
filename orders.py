"""Demo-only transaction prototype. A connection per request, trusted host, autocommit on."""
from uuid import uuid4
from decimal import Decimal
from psycopg.types.json import Jsonb
from service import Store, require, MAX_PER_PACK

def money(paise):
    return Decimal(paise)/100

class Orders(Store):
    def add(self,token,pack,qty):
        require(type(qty) is int and qty>0)
        with self.db.transaction():
            cart=self._cart(token)
            prev=self.q('select quantity from cart_items where cart_id=%s and variant_id=%s',(cart,pack)).fetchone()
            self._put(cart,pack,qty+(prev[0] if prev else 0))
    def remove(self,token,pack):
        with self.db.transaction():
            self.q('delete from cart_items where cart_id=%s and variant_id=%s',(self._cart(token),pack))
    def _lines(self,cart):
        rows=self.q("""select v.variant_id,p.product_id,p.name,v.weight_grams,x.quantity,v.price_inr,
            p.is_active and v.is_active and i.stock>=x.quantity
            from cart_items x join product_variants v using(variant_id)
            join products p using(product_id) join inventory i using(variant_id)
            where x.cart_id=%s order by v.variant_id for share of p,v for update of i,x""",(cart,)).fetchall()
        require(rows and len(rows)==self.q('select count(*) from cart_items where cart_id=%s',(cart,)).fetchone()[0])
        require(all(row[-1] and 1 <= row[4] <= MAX_PER_PACK for row in rows))
        return tuple((*row[:5],int(row[5]*100)) for row in rows)
    def _price(self,user,lines,code):
        require(not code)
        return (0,sum(r[4]*r[5] for r in lines))
    def _redeem(self,user,oid,pricing): pass
    def _after(self,oid): pass
    def quote(self,token,code=None):
        with self.db.transaction():
            cart=self._cart(token)
            lines=self._lines(cart)
            return (cart,lines,*self._price(self.identity(token),lines,code))
    def _event(self,pid,kind,amount,event):
        self.q('insert into payment_events(payment_id,kind,amount,event_id) values(%s,%s,%s,%s)',
               (pid,kind,amount,event))
    def _move(self,v,delta,kind,user,reason,line=None,op=None):
        require(self.q('update inventory set stock=stock+%s where variant_id=%s and stock+%s>=0 returning stock',
                       (delta,v,delta)).fetchone())
        self.q("""insert into stock_movements(variant_id,delta,kind,actor,reason,line_id,operation_id)
            values(%s,%s,%s,%s,%s,%s,%s)""",(v,delta,kind,user,reason,line,op or uuid4()))
    def checkout(self,token,ref,quote,address,method='COD',result='success',code=None):
        # ref identifies a single attempt. An explicit retry after failure needs a fresh reference.
        with self.db.transaction():
            user=self.identity(token)
            require(method in ('COD','UPI','Card','NetBanking') and result in ('success','failed','cancelled'))
            return self._place(user,ref,quote,address,method,result,code)

    def _place(self,user,ref,quote,address,method,result,code,*,snapshot_contact=None):
        # Only the verified gateway path supplies a pre-validated contact snapshot.
        with self.db.transaction():
            self.q('select user_id from users where user_id=%s for no key update',(user,))
            old=self.q('select order_id,state,cart_id,method from payments where user_id=%s and attempt=%s',
                       (user,ref)).fetchone()
            if old:
                require(old[2:]==(quote[0],method))
                return old[:2]
            require(method!='COD' or result=='success')
            cart=require(self.q("select id from carts where user_id=%s and state='open' for update",(user,)).fetchone())[0]
            lines=self._lines(cart)
            total=sum(r[4]*r[5] for r in lines)
            pricing=self._price(user,lines,code)
            require(quote==(cart,lines,*pricing))
            amount=money(pricing[1])
            contact=snapshot_contact or require(self.q("""select recipient,phone,street,city,state,pin from addresses
                where id=%s and user_id=%s for share""",(address,user)).fetchone())
            oid=None
            state=result
            if result=='success':
                oid='ORD-'+uuid4().hex.upper()
                state='unpaid' if method=='COD' and amount else 'paid'
                snapshot=Jsonb(dict(zip(('recipient','phone','street','city','state','pin'),contact)))
                self.q("""insert into orders(order_id,user_id,total_inr,status,payment_method,payment_is_demo,
                    delivery_address,placed_at,checkout_ref,cart_id,subtotal_inr,delivery_inr,discount_inr,
                    delivery_contact,expected_by) values(%s,%s,%s,'Confirmed',%s,true,%s,now(),%s,%s,%s,%s,%s,%s,
                    (now() at time zone interval '+05:30')::date+5)""",
                    (oid,user,amount,method,', '.join(contact[2:]),ref,cart,money(total),money(pricing[0]),money(total+pricing[0]-pricing[1]),snapshot))
                self._redeem(user,oid,pricing)
                for v,p,name,weight,qty,price in lines:
                    line=self.q("""insert into order_items(order_id,variant_id,product_id,product_name,
                        weight_grams,quantity,unit_price_inr) values(%s,%s,%s,%s,%s,%s,%s) returning order_item_id""",
                        (oid,v,p,name,weight,qty,money(price))).fetchone()[0]
                    self._move(v,-qty,'sale',user,'Checkout',line)
                self.q("insert into order_events(order_id,status,actor,reason) values(%s,'Confirmed',%s,'Checkout')",(oid,user))
                self.q("update carts set state='ordered' where id=%s",(cart,))
                self.q('delete from cart_items where cart_id=%s',(cart,))
            pid=self.q("""insert into payments(user_id,attempt,cart_id,order_id,method,amount,state)
                values(%s,%s,%s,%s,%s,%s,%s) returning id""",(user,ref,cart,oid,method,amount,state)).fetchone()[0]
            self._event(pid,'capture' if state=='paid' else state,amount,uuid4())
            return oid,state
    def detail(self,token,oid):
        with self.db.transaction():
            u=self.identity(token)
            head=self.q("""select o.status,o.total_inr,p.state,o.delivery_contact,o.expected_by,p.method
                from orders o join payments p using(order_id) where o.order_id=%s and o.user_id=%s""",(oid,u)).fetchone()
            if not head: return None
            return head,self.q('select status,created_at from order_events where order_id=%s order by created_at',(oid,)).fetchall()
    def _lock(self,oid):
        return require(self.q("""select o.user_id,o.status,p.id,p.state,p.amount from orders o
            join payments p using(order_id) where o.order_id=%s for update of o,p""",(oid,)).fetchone())
    def transition(self,token,oid,target,reason,owner=False):
        with self.db.transaction():
            actor=self.identity(token,'owner' if owner else 'customer')
            user,status,pid,state,amount=self._lock(oid)
            require(reason.strip() and (owner or (user==actor and target=='Cancelled')))
            if status==target: return
            if target=='Cancelled':
                require(status=='Confirmed' or (owner and status=='Processing'))
                for line,v,n in self.q('select order_item_id,variant_id,quantity from order_items where order_id=%s order by variant_id',(oid,)).fetchall():
                    self._move(v,n,'restore',actor,reason,line)
                state='refund_due' if state=='paid' and amount>0 else 'void'
                self.q('update payments set state=%s where id=%s',(state,pid))
                self._event(pid,state,amount,uuid4())
            else:
                require(owner and {'Confirmed':'Processing','Processing':'Shipped','Shipped':'Delivered'}.get(status)==target)
            self.q('update orders set status=%s where order_id=%s',(target,oid))
            self.q('insert into order_events(order_id,prior,status,actor,reason) values(%s,%s,%s,%s,%s)',(oid,status,target,actor,reason))
            self._after(oid)
    def settle(self,token,oid,kind,event):
        with self.db.transaction():
            self.identity(token,'owner')
            user,status,pid,state,amount=self._lock(oid)
            old=self.q('select payment_id,kind from payment_events where event_id=%s',(event,)).fetchone()
            if old:
                require(old==(pid,kind))
                return
            require((kind=='capture' and state=='unpaid' and status=='Delivered') or
                    (kind=='refund' and state=='refund_due' and status=='Cancelled'))
            self._event(pid,kind,amount,event)
            self.q('update payments set state=%s where id=%s',('paid' if kind=='capture' else 'refunded',pid))
            self._after(oid)
    def adjust(self,token,v,version,stock,reason,op):
        require(type(stock) is int and 0<=stock<=2147483647 and reason.strip())
        with self.db.transaction():
            actor=self.identity(token,'owner')
            current=require(self.q('select stock from inventory where variant_id=%s and version=%s for update',(v,version)).fetchone())[0]
            require(stock!=current)
            self._move(v,stock-current,'adjust',actor,reason,None,op)
    def metrics(self,token):
        self.identity(token,'owner')
        return self.q("""select (select coalesce(sum(total_inr),0) from orders where checkout_ref is not null
            and status<>'Cancelled'),coalesce(sum(case kind when 'capture' then amount when 'refund' then -amount
            else 0 end),0) from payment_events""").fetchone()
