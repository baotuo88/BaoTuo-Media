"""CI-only fresh Compose smoke test. Never prints passwords or installation codes."""
import hashlib
import io
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import urllib.error
import urllib.request
from uuid import uuid4

from PIL import Image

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
    verify_frontend(origin)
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
    assert call('images/jobs',{'prompt':'must reject mock','size':'256x256'},expected=409)['error']['code']=='simulation_disabled'
    assert call('writing/jobs',{'task':'short','source':'blocked','mode':'mock'},expected=409)['error']['code']=='simulation_disabled'
    assert not any(call('system/simulation-inventory')['data']['counts'].values())
    image=io.BytesIO(); Image.new('RGB',(64,64),'navy').save(image,'PNG')
    request=urllib.request.Request(origin+'/api/v1/images/upload?name=ci-upload.png',data=image.getvalue(),
        headers={'Origin':origin,'Content-Type':'image/png','X-CSRF-Token':csrf},method='POST')
    with opener.open(request,timeout=15) as response:
        assert response.status==201
        asset=json.load(response)['data']
    blob=opener.open(origin+'/api/v1/images/assets/'+asset['id']+'/file').read()
    assert hashlib.sha256(blob).hexdigest()==asset['sha256'] and asset['source_type']=='upload'
    font_catalog=call('images/covers/fonts')['data']
    assert len(font_catalog)==2 and all(f['ready'] for f in font_catalog)
    design={'title':'封面排版验收','subtitle':'仅本地绘制，不调用模型','font':'sans'}
    preview=call('images/covers/'+asset['id']+'/preview',design)['data']
    cover_order={'request_id':str(uuid4()),'design':design,'preview_sha256':preview['sha256']}
    cover=call('images/covers/'+asset['id']+'/save',cover_order,expected=201)['data']
    assert cover['sha256']==preview['sha256'] and cover['adopted_at'] is None
    assert call('images/covers/'+asset['id']+'/save',cover_order,expected=201)['data']['id']==cover['id']
    assert call('images/assets/delete',{'ids':[asset['id']]},expected=409)['error']['code']=='asset_referenced'
    print('Fresh Compose, authentication, settings, real-only policy and image upload checks passed')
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
    cover_blob=opener.open(origin+'/api/v1/images/assets/'+cover['id']+'/file').read()
    assert hashlib.sha256(cover_blob).hexdigest()==cover['sha256']
    backup=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','backup'))
    assert backup['result']=='verified'
    check=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','verify',backup['id']))
    assert check['status']=='verified'
    compose('--profile','drill','up','-d','--wait','drill-db')
    target='bt_restore_'+secrets.token_hex(12)
    restored=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','restore',
        backup['id'],'--database',target,'--media','/data/drills/'+target,'--confirm'))
    assert restored['result']=='verified'
    # Exercise the real source override on this same disposable project and data.
    # Both versions here contain this commit: this checks configuration/image
    # switching and persistence, not an old-production-schema upgrade or rollback.
    db_id=compose('ps','-q','db').strip()
    def db_mounts(container):
        mounts=json.loads(subprocess.check_output(
            ['docker','inspect','--format','{{json .Mounts}}',container],text=True))
        return {(m['Name'],m['Destination']) for m in mounts if m['Type']=='volume'}
    previous_mounts=db_mounts(db_id)
    for part in ('app','web','maintenance'):
        subprocess.run(['docker','tag','baotuo-source-'+part,'baotuo-media-'+part+':source'],check=True)
    DC.extend(['-f',str(Path(__file__).resolve().parents[1]/'docker-compose.source.yml')])
    compose('--profile','ops','config','--quiet')
    compose('up','-d','--wait','--wait-timeout','180','--no-build','--pull','never')
    assert db_mounts(compose('ps','-q','db').strip())==previous_mounts
    for part in ('app','web'):
        container=compose('ps','-q',part).strip()
        image=subprocess.check_output(['docker','inspect','--format','{{.Config.Image}}',container],text=True).strip()
        assert image=='baotuo-media-'+part+':source'
    head=compose('exec','-T','app','python','-m','app.bootstrap','run','python','-m','alembic','current')
    assert '0010_news_intelligence' in head
    call('auth/login',credentials);csrf=call('auth/csrf')['data']['token']
    assert call('system/preferences')['data']['media_warn_percent']==73
    assert call('writing/documents/'+document['id'])['data']['title']==document['title']
    assert opener.open(origin+'/api/v1/images/assets/'+asset['id']+'/file').read()==blob
    for path in ('news/sources','news/items','news/events','news/topics','news/analyses'):
        assert call(path)['data']['total']==0
    source_backup=json.loads(compose('--profile','ops','run','--rm','--no-deps','-T','maintenance','backup'))
    assert source_backup['result']=='verified'
    print('Source override, existing data volumes, migrations, empty news APIs and paired backup checks passed')
    call('auth/logout',method='POST',expected=204);call('auth/me',expected=401)
    print('Restart persistence, file hash, paired backup, isolated recovery and logout checks passed')
    # Runner is disposable. Stop this project only; do not delete volumes.
    compose('stop')


def verify_frontend(origin):
    """Exercise the actual Nginx response, not the source file alone."""
    import re
    for path in ('/', '/index.html', '/admin/news?view=hot'):
        with urllib.request.urlopen(origin + path, timeout=15) as response:
            assert response.status == 200
            assert response.headers.get_content_type() == 'text/html'
            controls = response.headers.get_all('Cache-Control') or []
            assert len(controls) == 1 and 'no-store' in controls[0]
            html = response.read().decode('utf-8')
            scripts = re.findall(r'<script[^>]+src="(/assets/[^"]+\.js)"', html)
            assert scripts, 'Frontend HTML does not point to a hashed JS bundle'
        for script in scripts:
            with urllib.request.urlopen(origin + script, timeout=15) as response:
                assert response.status == 200
                assert response.headers.get_content_type() in ('application/javascript', 'text/javascript')
                assert response.headers.get('X-Content-Type-Options') == 'nosniff'
                # This verifies delivery of the current UI, not live collection.
                assert '新闻情报中心' in response.read().decode('utf-8')
    try:
        urllib.request.urlopen(origin + '/assets/removed-old-bundle.js', timeout=15)
    except urllib.error.HTTPError as response:
        assert response.code == 404
        assert response.headers.get('X-Content-Type-Options') == 'nosniff'
        response.close()
    else:
        raise AssertionError('Missing JS bundle was incorrectly served as SPA HTML')
    print('Nginx no-store entrypoint, news UI bundle and missing asset checks passed')


if __name__=='__main__':main()
