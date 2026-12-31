"""Optional offline customer recovery for the local demo. No email delivery."""
import secrets
from flask import g, request, redirect, flash, session
from argon2.exceptions import VerificationError, InvalidHashError
from service import hasher, digest, require


def install(app, view):
    @app.post('/account/recovery-code')
    def recovery_code():
        if not g.auth:
            return redirect('/login')
        with g.db.transaction():
            uid = g.store.identity(g.token)
            current = g.db.execute("""select password_hash from users where user_id=%s
                and account_role='customer' for update""", (uid,)).fetchone()[0]
            try:
                hasher.verify(current, request.form.get('current', ''))
            except (VerificationError, InvalidHashError):
                flash('Check your current demo password. No code was changed.', 'validation')
                return redirect('/account')
            code = secrets.token_urlsafe(32)
            g.db.execute('update users set customer_recovery=%s where user_id=%s', (digest(code.encode()),uid))
        return view('offline', code=code)

    @app.route('/reset-password',methods=['GET','POST'])
    def reset_password():
        if g.auth:
            return redirect('/account')
        if request.method == 'GET':
            return view('reset')
        form = request.form
        code = form.get('code','').strip()
        password = form.get('password','')
        require(15 <= len(password) <= 256)
        with g.db.transaction():
            match = g.db.execute("""select user_id from users where account_role='customer'
                and email=lower(btrim(%s)) and customer_recovery=%s for update""",
                (form.get('email',''),digest(code.encode()))).fetchone()
            if not match:
                return view('reset',error='Check your email and unused recovery code.'), 422
            g.db.execute('update users set password_hash=%s, customer_recovery=null where user_id=%s',
                         (hasher.hash(password),match[0]))
            g.db.execute('update sessions set revoked_at=now() where user_id=%s and revoked_at is null',match)
        session.pop('csrf',None)
        flash('Password reset. Sign in again and create a fresh recovery code.')
        return redirect('/login')
