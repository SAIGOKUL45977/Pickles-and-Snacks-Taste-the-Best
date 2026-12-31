"""Isolated service prototype. Use a trusted configured host and a dedicated connection."""
from hashlib import sha256
from secrets import token_bytes
from argon2 import PasswordHasher
import re
from argon2.exceptions import VerificationError, InvalidHashError
from webauthn import verify_authentication_response
from webauthn.helpers.exceptions import WebAuthnException

MAX_PER_PACK = 50
hasher=PasswordHasher()
def digest(token): return sha256(token).digest()
def require(value):
    if not value: raise PermissionError('Request rejected')
    return value

class Store:
    def __init__(self,conn,host):
        self.db=conn
        self.host=host
        self.q=conn.execute
    def register(self,name,email,password):
        name=name.strip()
        require(1<=len(name)<=90 and 15<=len(password)<=256 and len(email)<=254 and
                re.fullmatch(r"[^@\s]+@[^@\s]+",email.strip()))
        return self.q("""insert into users(user_id,name,email,password_hash,created_at)
            values(gen_random_uuid(),%s,lower(btrim(%s)),%s,now()) returning user_id""",
            (name,email,hasher.hash(password))).fetchone()[0]
    def _issue(self,user,role,key=None):
        raw=token_bytes(32)
        self.q("""insert into sessions(user_id,account_role,token_digest,host,passkey_id,expires_at)
            values(%s,%s,%s,%s,%s,now()+interval '8 hours')""",
            (user,role,digest(raw),self.host,key))
        return raw
    def login(self,email,password):
        with self.db.transaction():
            user,encoded=require(self.q("""select user_id,password_hash from users
                where account_role='customer' and email=lower(btrim(%s)) for share""",(email,)).fetchone())
            try: hasher.verify(encoded,password)
            except (InvalidHashError,VerificationError): raise PermissionError from None
            return self._issue(user,'customer')
    def challenge(self,user):
        return self.q("""insert into challenges(user_id,host,challenge)
            select user_id,%s,%s from users where user_id=%s and account_role='owner'
            returning id,challenge""",(self.host,token_bytes(32),user)).fetchone()
    def owner_login(self,cid,credential):
        with self.db.transaction():
            user,challenge=require(self.q("""delete from challenges where id=%s and host=%s
                and expires_at>clock_timestamp() returning user_id,challenge""",(cid,self.host)).fetchone())
            key,pub,count=require(self.q("""select id,public_key,sign_count from passkeys
                where user_id=%s and credential_id=%s and rp_id=%s and revoked_at is null for update""",
                (user,credential.raw_id,self.host)).fetchone())
            try:
                result=verify_authentication_response(credential=credential,expected_challenge=challenge,
                    expected_rp_id=self.host,expected_origin='http://localhost:5058' if self.host=='localhost' else 'https://'+self.host,
                    credential_public_key=pub,credential_current_sign_count=count,require_user_verification=True)
            except WebAuthnException: raise PermissionError from None
            self.q('update passkeys set sign_count=%s,last_used_at=now() where id=%s',(result.new_sign_count,key))
            return self._issue(user,'owner',key)
    def identity(self,token,role='customer'):
        return require(self.q("""update sessions s set last_seen=clock_timestamp()
            where token_digest=%s and account_role=%s and host=%s and revoked_at is null
            and expires_at>clock_timestamp() and (account_role<>'owner' or
            (last_seen>clock_timestamp()-interval '15 minutes' and exists
            (select from passkeys k where k.id=s.passkey_id and k.rp_id=s.host and k.revoked_at is null)))
            returning user_id""",(digest(token),role,self.host)).fetchone())[0]
    def logout(self,token):
        self.q('update sessions set revoked_at=now() where token_digest=%s and host=%s',(digest(token),self.host))
    def guest(self):
        raw=token_bytes(32)
        self.q("insert into carts(guest_digest,expires_at) values(%s,now()+interval '7 days')",(digest(raw),))
        return raw
    def _cart(self,token,guest=False):
        if guest:
            return require(self.q("""select id from carts where guest_digest=%s and state='open'
                and expires_at>clock_timestamp() for update""",(digest(token),)).fetchone())[0]
        user=self.identity(token)
        self.q("insert into carts(user_id) values(%s) on conflict do nothing",(user,))
        return require(self.q("select id from carts where user_id=%s and state='open' for update",(user,)).fetchone())[0]
    def _put(self,cart,variant,n):
        require(type(n) is int and 1 <= n <= MAX_PER_PACK)
        require(self.q("""select 1 from inventory join product_variants v using(variant_id)
            join products p using(product_id) where variant_id=%s and stock>=%s
            and p.is_active and v.is_active for share""",(variant,n)).fetchone())
        self.q("""insert into cart_items(cart_id,variant_id,quantity) values(%s,%s,%s)
            on conflict(cart_id,variant_id) do update set quantity=excluded.quantity""",(cart,variant,n))
    def put(self,token,variant,n,guest=False):
        with self.db.transaction(): self._put(self._cart(token,guest),variant,n)
    def items(self,token,guest=False):
        with self.db.transaction():
            return dict(self.q('select variant_id,quantity from cart_items where cart_id=%s',(self._cart(token,guest),)))
    def guest_preview(self,guest):
        with self.db.transaction():
            key=self._cart(guest,True)
            return self.q("""select v.variant_id,p.name,v.weight_grams,i.quantity,
                v.price_inr*i.quantity,case when p.is_active and v.is_active
                then coalesce(stock,0) else 0 end
                from cart_items i join product_variants v using(variant_id)
                join products p using(product_id) left join inventory using(variant_id)
                where cart_id=%s order by v.variant_id""",(key,)).fetchall()

    def discard_guest(self,guest,expected):
        with self.db.transaction():
            key=self._cart(guest,True)
            actual={str(k):n for k,n in self.items(guest,True).items()}
            if actual!=expected:
                raise ValueError('Guest cart changed')
            self.q("update carts set state='expired',expires_at=now() where id=%s",(key,))
            self.q("delete from cart_items where cart_id=%s",(key,))

    def merge(self,customer,guest):
        # Called only after explicit consent. Recheck both baskets, then consume guest once.
        with self.db.transaction():
            target=self._cart(customer)
            source=self._cart(guest,True)
            rows=self.q("""select variant_id,sum(quantity) from cart_items where cart_id in (%s,%s)
                group by variant_id order by variant_id""",(target,source)).fetchall()
            for v,n in rows: self._put(target,v,n)
            self.q("update carts set state='merged' where id=%s",(source,))
            self.q("delete from cart_items where cart_id=%s",(source,))
    def save(self,token,product):
        with self.db.transaction():
            self.q("""insert into wishlist_items(user_id,product_id)
                select %s,product_id from products where product_id=%s and is_active on conflict do nothing""",
                (self.identity(token),product))
    def wishlist(self,token):
        return [r[0] for r in self.q("""select product_id from wishlist_items join products using(product_id)
            where user_id=%s and is_active""",(self.identity(token),))]
    def address(self,token,details,default=False):
        with self.db.transaction():
            u=self.identity(token)
            if default: self.q('update addresses set is_default=false where user_id=%s',(u,))
            return self.q("""insert into addresses(user_id,recipient,phone,street,city,state,pin,is_default)
                values(%s,%s,%s,%s,%s,%s,%s,%s) returning id""",(u,*details,default)).fetchone()[0]
    def lookup(self,token,address):
        return self.q('select street,is_default from addresses where user_id=%s and id=%s',
                      (self.identity(token),address)).fetchone()
