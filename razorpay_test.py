"""Razorpay Standard Checkout transport. No live configuration or alternate hosts."""
import base64
import hashlib
import hmac
import http.client
import json
import re
import ssl

class GatewayError(Exception):
    """A remote result was unavailable or inconsistent. Never expose the response."""

def ensure(condition):
    if not condition:
        raise GatewayError()

def matches(key, data, signature):
    if not key or not isinstance(signature,str) or not re.fullmatch('[a-f0-9]{64}',signature):
        return False
    return hmac.compare_digest(hmac.new(key.encode(),data,hashlib.sha256).hexdigest(),signature)

def valid_id(value,prefix):
    return isinstance(value,str) and re.fullmatch(prefix+'_[a-zA-Z0-9]{1,64}',value) is not None

class RazorpayTest:
    def __init__(self,key,secret,hook=''):
        if not re.fullmatch(r'rzp_test_[a-zA-Z0-9]+',key) or not re.fullmatch(r'[!-~]{8,256}',secret):
            raise ValueError('Use a Test Mode key pair only.')
        if hook and (hook==secret or len(hook)<16):
            raise ValueError('Use a separate webhook secret of at least 16 characters.')
        self.key=key
        self._secret=secret
        self._hook=hook

    def signed(self,order,payment,sig):
        return valid_id(payment,'pay') and matches(self._secret,(order+'|'+payment).encode(),sig)

    def webhook(self,raw,sig):
        return matches(self._hook,raw,sig)

    def request(self,path,data=None):
        auth=base64.b64encode((self.key+':'+self._secret).encode()).decode()
        conn=http.client.HTTPSConnection('api.razorpay.com',timeout=9,context=ssl.create_default_context())
        try:
            conn.request('GET' if data is None else 'POST','/v1/'+path,
                         None if data is None else json.dumps(data),
                         {'Authorization':'Basic '+auth,'Content-Type':'application/json'})
            response=conn.getresponse()
            ensure(response.status in (200,201))
            result=json.loads(response.read(524288))
            ensure(isinstance(result,dict))
            return result
        except (OSError,http.client.HTTPException,ValueError):
            raise GatewayError() from None
        finally:
            conn.close()

    def create(self,ref,amount):
        data=dict(amount=amount,currency='INR',receipt=ref.hex,partial_payment=False)
        r=self.request('orders',data)
        ensure(valid_id(r.get('id'),'order') and r.get('amount')==amount and
               r.get('currency')=='INR' and r.get('receipt')==ref.hex and r.get('status')=='created')
        return r['id']

    def find(self,a):
        ensure(valid_id(a['remote_id'],'order'))
        items=self.request('orders/'+a['remote_id']+'/payments').get('items')
        ensure(isinstance(items,list))
        for p in items:
            ensure(isinstance(p,dict))
            if p.get('status') in ('captured','refunded'):
                return p.get('id')
        if any(p.get('status') not in ('failed',) for p in items):
            raise GatewayError()
        return None

    def payment(self,a,pid):
        ensure(valid_id(pid,'pay') and a['key_id']==self.key)
        p=self.request('payments/'+pid)
        ensure(p.get('id')==pid and p.get('order_id')==a['remote_id'] and
               p.get('currency')=='INR' and p.get('amount')==a['amount'])
        return p

    def refund(self,a):
        pid=a['payment_id']
        p=self.payment(a,pid)
        if p.get('status')=='refunded' and p.get('amount_refunded')==a['amount']:
            return True
        ensure(p.get('status')=='captured' and p.get('captured') is True)
        # Only full refunds. Reconcile a pending or ambiguous request before retrying.
        url='payments/'+pid
        prior=self.request(url+'/refunds').get('items')
        ensure(isinstance(prior,list) and all(isinstance(x,dict) for x in prior))
        current=next((x for x in prior if x.get('status')!='failed'),None)
        if current is None:
            ensure(p.get('amount_refunded')==0)
            current=self.request(url+'/refund',dict(amount=a['amount'],speed='normal',receipt=a['ref'].hex))
        ensure(current.get('payment_id')==pid and current.get('amount')==a['amount']
               and current.get('currency')=='INR' and current.get('status') in ('processed','pending'))
        return current['status']=='processed'
