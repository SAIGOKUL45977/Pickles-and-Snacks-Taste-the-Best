"""Local WebAuthn owner setup, login and lost-device recovery."""
from collections import deque
from threading import Lock
from time import monotonic
import secrets
import psycopg
from flask import request, session, g, abort, jsonify, redirect, render_template
from webauthn import (generate_registration_options, generate_authentication_options,
                      verify_registration_response, options_to_json)
from webauthn.helpers import parse_authentication_credential_json
from webauthn.helpers.structs import (PublicKeyCredentialDescriptor,
    UserVerificationRequirement, AuthenticatorSelectionCriteria)
from webauthn.helpers.exceptions import WebAuthnException
from service import digest

def install_access(app, setup):
    domain=app.config.get('HOSTED_DOMAIN')
    HOST=domain or 'localhost'
    ORIGIN='https://'+domain if domain else 'http://localhost:5058'
    # Single-process fixture only. Bound independent budgets so bad recovery
    # attempts do not prevent the original owner from signing in.
    windows = {'setup': deque(), 'recover': deque(), 'login': deque()}
    lock = Lock()

    def throttle(mode):
        with lock:
            queue = windows[mode]
            now = monotonic()
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= (20 if mode=='login' else 5):
                abort(429)
            queue.append(now)

    @app.route('/admin/login', methods=['GET','POST'])
    @app.route('/admin/recover', methods=['GET','POST'])
    def owner_login():
        if request.host != (domain or 'localhost:5058'):
            if request.method=='POST': abort(403)
            return redirect(ORIGIN+request.path)
        if g.owner: return redirect('/admin/dashboard')
        recovery = request.path=='/admin/recover'
        q = g.db.execute
        f = request.form
        if request.method=='POST' and f.get('action') not in ('start','finish'):
            abort(400)
        try:
            with g.db.transaction():
                uid, stored = q("""select user_id,recovery_digest from users
                    where account_role='owner' for update""").fetchone()
                keys = q("""select credential_id from passkeys where user_id=%s
                    and revoked_at is null and rp_id=%s""",(uid,HOST)).fetchall()
                if recovery and not (keys and stored):
                    if request.method=='GET':return redirect('/admin/login')
                    abort(403)
                mode = 'recover' if recovery else ('login' if keys else 'setup')
                if mode=='setup' and (not setup or stored):
                    abort(403)
                if request.method=='GET':
                    return render_template('owner.html',page='login',enroll=mode=='setup',recover=recovery)
                if f['action']=='start':
                    session.pop('ceremony',None)
                    throttle(mode)
                    if mode=='setup':
                        if stored or not secrets.compare_digest(f.get('setup','').encode(),setup.encode()):
                            abort(403)
                    elif recovery:
                        supplied = digest(f.get('code','').strip().encode())
                        if not secrets.compare_digest(supplied,stored):abort(403)
                    q('delete from challenges where user_id=%s and expires_at<=clock_timestamp()',(uid,))
                    cid, challenge = g.store.challenge(uid)
                    session['ceremony'] = (mode,cid)
                    descriptors=[PublicKeyCredentialDescriptor(id=k[0]) for k in keys]
                    if mode=='login':
                        opts=generate_authentication_options(rp_id=HOST,challenge=challenge,
                            allow_credentials=descriptors,user_verification=UserVerificationRequirement.REQUIRED)
                    else:
                        opts=generate_registration_options(rp_id=HOST,rp_name='Jaadi & Crunch' if domain else 'Jaadi local demo',
                            user_id=uid.bytes,user_name='Owner',challenge=challenge,
                            exclude_credentials=descriptors,authenticator_selection=AuthenticatorSelectionCriteria(
                                user_verification=UserVerificationRequirement.REQUIRED))
                    return app.response_class(options_to_json(opts),mimetype='application/json')

                pending=session.pop('ceremony',None)
                if not pending or pending[0]!=mode:abort(403)
                cid=pending[1]
                if mode=='login':
                    token=g.store.owner_login(cid,parse_authentication_credential_json(f['credential']))
                    if g.auth:g.store.logout(g.token)
                else:
                    row=q("""delete from challenges where id=%s and user_id=%s and host=%s
                        and expires_at>clock_timestamp() returning challenge""",(cid,uid,HOST)).fetchone()
                    if not row:abort(403)
                    key=verify_registration_response(credential=f['credential'],expected_challenge=row[0],
                        expected_origin=ORIGIN,expected_rp_id=HOST,require_user_verification=True)
                    if recovery:
                        q('update passkeys set revoked_at=now() where user_id=%s and revoked_at is null',(uid,))
                        q('update sessions set revoked_at=now() where user_id=%s and revoked_at is null',(uid,))
                    q("""insert into passkeys(user_id,credential_id,public_key,rp_id,label,sign_count)
                        values(%s,%s,%s,%s,'Owner',%s)""",
                        (uid,key.credential_id,key.credential_public_key,HOST,key.sign_count))
                    # Retire all pending attempts, including other recovery tabs.
                    q('delete from challenges where user_id=%s',(uid,))
                    code=secrets.token_urlsafe(32)
                    q('update users set recovery_digest=%s where user_id=%s',(digest(code.encode()),uid))
        except (WebAuthnException, ValueError, TypeError, KeyError, psycopg.IntegrityError):
            abort(403)
        if mode!='login':
            return jsonify(recovery_code=code)
        session.clear()
        session['owner']=token.hex()
        return jsonify(next='/admin/dashboard')
