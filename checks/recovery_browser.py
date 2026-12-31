"""Local-only lost device rehearsal with two Chromium virtual authenticators."""
import os

BASE='http://localhost:5058'
LOGIN=BASE+'/admin/login'
RESET=BASE+'/admin/recover'
DASH=BASE+'/admin/dashboard'

def lost_device(browser,original,offline):
    assert len(offline)==43
    original.goto(LOGIN)
    original.get_by_text('Sign in with passkey').click()
    original.wait_for_url(DASH)
    assert offline not in original.content()
    print('PASS setup code display cleared after enrollment')

    def device():
        page=browser.new_context(viewport={'width':390,'height':850}).new_page()
        page.set_default_timeout(5500)
        page.goto(RESET)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        return page

    def send(page,action,code=''):
        csrf=page.locator('[name=csrf]').first.input_value()
        return page.context.request.post(RESET,form=dict(csrf=csrf,code=code,action=action,credential='{}'))

    new=device()
    assert new.context.request.post(RESET,form={'action':'start'}).status==403
    print('PASS recovery requires CSRF')
    assert send(new,'start',os.environ['LOCAL_SETUP']).status==403
    print('PASS original setup code cannot recover')
    assert send(new,'start',offline).ok
    assert send(new,'finish').status==403
    original.reload()
    assert original.url==DASH
    print('PASS failed replacement preserves owner access')
    waiting=device()
    assert send(waiting,'start',offline).ok
    auth=new.context.new_cdp_session(new)
    auth.send('WebAuthn.enable')
    auth.send('WebAuthn.addVirtualAuthenticator',{'options':{'protocol':'ctap2','transport':'internal',
        'hasResidentKey':True,'hasUserVerification':True,'isUserVerified':True,'automaticPresenceSimulation':True}})
    new.locator('[name=code]').fill(offline)
    new.get_by_text('Register replacement passkey').click()
    new.wait_for_selector('#offline')
    fresh=new.locator('#offline').inner_text()
    assert fresh!=offline and len(fresh)==43
    assert new.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('PASS mobile replacement issues fresh code')
    assert send(waiting,'finish').status==403
    assert send(waiting,'start',offline).status==403
    print('PASS old recovery code rejected')
    original.goto(DASH)
    assert original.url==LOGIN
    print('PASS prior owner session revoked')
    def allowed(page):
        response=page.context.request.post(LOGIN,form=dict(csrf=page.locator('[name=csrf]').first.input_value(),action='start'))
        return [obj['id'] for obj in response.json()['allowCredentials']]
    new.get_by_text('I saved the code').click()
    new.wait_for_url(LOGIN)
    assert new.context.request.get(DASH,max_redirects=0).status==302
    assert len(allowed(new))==1
    print('PASS recovery requires fresh passkey login')
    new.get_by_text('Sign in with passkey').click()
    new.wait_for_url(DASH)
    print('PASS replacement authenticator signs in')
    assert send(waiting,'start',fresh).status==429
    print('PASS recovery throttled separately')
    waiting.context.close()
    new.context.close()
