"""CI-only fresh Compose smoke test. Never prints passwords or installation codes."""
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from quickstart_bundle import build


PROJECT='baotuo-quick-ci'
DC=['docker','compose','-p',PROJECT,'-f','docker-compose.yml']


def compose(*args):
    result=subprocess.run([*DC,*args],capture_output=True,text=True)
    if result.returncode:
        # Show only container state; logs/config may contain generated credentials.
        states=subprocess.run([*DC,'ps','-a','--format',
            '{{.Service}}: {{.State}} {{.Health}} {{.ExitCode}}'],capture_output=True,text=True)
        if states.returncode==0:print(states.stdout,flush=True)
        raise RuntimeError('Compose operation failed: '+' '.join(args))
    return result.stdout


def main():
    if os.getenv('GITHUB_ACTIONS')!='true':
        raise RuntimeError('Only run this test on an isolated GitHub runner')
    # Test this commit's images, not the previously released version in the checkout.
    revision=os.environ['GITHUB_SHA']
    with tempfile.TemporaryDirectory(prefix='baotuo-compose-') as folder:
        destination=Path(folder)/'quickstart'
        build(revision,destination)
        DC[-1]=str(destination/'docker-compose.yml')
        verify(revision)


def verify(revision):
    os.environ.update(APP_PORT='18096',PUBLIC_BASE_URL='http://localhost:18096')
    for part in ('app','web','maintenance'):
        subprocess.run(['docker','tag','baotuo-source-'+part,'ghcr.io/baotuo88/baotuo-media-'+part+':sha-'+revision],check=True)
    # The build uses postgres:16-bookworm for client tools, not the Alpine DB image.
    # Fresh runners must pull the runtime database before up --pull never.
    compose('pull','db')
    compose('up','-d','--wait','--wait-timeout','180','--pull','never')
    origin='http://localhost:18096'
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    csrf=None

    def call(path,body=None,method=None,expected=200):
        headers={'Origin':origin,'X-BT-Setup':'1','X-BT-Login':'1'}
        if csrf:headers['X-CSRF-Token']=csrf
        data=None
        if body is not None:
            headers['Content-Type']='application/json';data=json.dumps(body).encode()
        request=urllib.request.Request(origin+'/api/v1/'+path,data=data,headers=headers,method=method)
        try:response=opener.open(request,timeout=15)
        except urllib.error.HTTPError as exc:response=exc
        assert response.status==expected,(path,response.status)
        raw=response.read()
        return json.loads(raw) if raw else {}

    assert call('system/setup')['data']['required']
    call('system/preferences',expected=401)
    code=compose('exec','-T','app','python','-c',
                 "from pathlib import Path; from app.bootstrap import read_secret; print(read_secret(Path('/run/baotuo/install_code')))" ).strip()
    credentials={'username':'ci-admin','password':secrets.token_urlsafe(24)}
    call('system/setup',{**credentials,'installation_code':code},expected=201)
    call('system/setup',{**credentials,'installation_code':code},expected=409)
    call('auth/login',credentials)
    csrf=call('auth/csrf')['data']['token']
    settings=call('system/preferences')['data'];settings['media_warn_percent']=73
    call('system/preferences',settings,'PUT')
    document=call('writing/documents',{'title':'Container persistence fixture'},expected=201)['data']
    job=call('images/jobs',{'prompt':'CI local mock','size':'256x256'},expected=202)['data']
    for _ in range(100):
        job=call('images/jobs/'+job['id'])['data']
        if job['status'] not in ('queued','running'):break
        time.sleep(.1)
    assert job['status']=='success'
    asset=call('images/assets/'+job['assets'][0])['data']
    blob=opener.open(origin+'/api/v1/images/assets/'+asset['id']+'/file').read()
    assert hashlib.sha256(blob).hexdigest()==asset['sha256']
    print('Fresh Compose, initialization, authentication, settings and Mock image checks passed')
    # Re-run the init service as well: it must validate and retain the exact secret set.
    compose('run','--rm','--no-deps','init')
    compose('restart','db','app','web')
    compose('up','-d','--wait','--wait-timeout','180','--pull','never')
    call('auth/login',credentials);csrf=call('auth/csrf')['data']['token']
    assert not call('system/setup')['data']['required']
    assert call('system/preferences')['data']['media_warn_percent']==73
    assert call('writing/documents/'+document['id'])['data']['title']==document['title']
    blob2=opener.open(origin+'/api/v1/images/assets/'+asset['id']+'/file').read()
    assert blob==blob2
    backup=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','backup'))
    assert backup['result']=='verified'
    check=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','verify',backup['id']))
    assert check['status']=='verified'
    compose('--profile','drill','up','-d','--wait','drill-db')
    target='bt_restore_'+secrets.token_hex(12)
    restored=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','restore',
        backup['id'],'--database',target,'--media','/data/drills/'+target,'--confirm'))
    assert restored['result']=='verified'
    call('auth/logout',method='POST',expected=204);call('auth/me',expected=401)
    print('Restart persistence, file hash, paired backup, isolated recovery and logout checks passed')
    # Runner is disposable. Stop this project only; do not delete volumes.
    compose('stop')


if __name__=='__main__':main()
