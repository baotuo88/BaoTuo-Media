import asyncio
import io
import json
import os
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path
from uuid import UUID,uuid4

import pytest

pytestmark = pytest.mark.usefixtures("legacy_simulation")
from sqlalchemy import select

from app.maintenance.audit import inspect,HEAD
from app.maintenance.recovery import backup,restore,connection,snapshot
from app.maintenance.retention import retention,policy
from app.maintenance.vault import Fault,verify,unpack,private,exclusive
from app.models import AIProvider, NewsContent, NewsCrawlLog, NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource
from app.models import (BackgroundJob, NewsAIAnalysis, NewsDailyReport, NewsEvent, NewsEventItem,
                        NewsEventChange, NewsTag, NewsItemTag, NewsTopic, NewsTopicReference)
from app.services.writing_jobs import now
from app.services.provider_keys import AIError,seal
from conftest import BACKEND
from test_images import start,done,lab
from test_operations import approve,published
from test_platform import source,draft,data
from test_providers import studio


async def test_paired_drill(lab,migrated_url,tmp_path,monkeypatch):
    c,state,media=lab; vault=tmp_path/'repository'; drill=tmp_path/'drill'; media=tmp_path/'live'; media.mkdir(); state.images.store.root=media
    monkeypatch.setenv('MEDIA_ROOT',str(media)); monkeypatch.setenv('BACKUP_ROOT',str(vault)); monkeypatch.setenv('BT_BACKUP_KEY',secrets.token_hex(32))
    asset=(await done(c,await start(c)))['assets'][0]; await data(c.patch('images/assets/'+asset,json={'adopt':True})); doc,_=await source(c)
    await data(c.put('images/documents/'+doc,json={'base_version':2,'images':[{'asset_id':asset,'purpose':'cover'}]}))
    d=await draft(c,doc,version=3); path='platform/drafts/'+d['id']; await data(c.post(path+'/crop',json={'position':0,'width':96,'height':64,'base_version':1})); await approve(c,path,2)
    rec=await data(c.post(path+'/publications',json=published(d,2))); await data(c.post('platform/publications/'+rec['id']+'/metrics',json={'kind':'reads','value':7,'observed_at':'2021-02-03T00:00:00Z'}))
    pid=uuid4(); cipher=seal(pid,'synthetic-backup-fixture'); master=os.environ['APP_SECRET_KEY']
    async with state.db.sessions.begin() as db: db.add(AIProvider(id=pid,name='offline',provider_type='llm',protocol='openai-compatible',api_key_ciphertext=cipher))
    # Synthetic fixtures only: no platform registration or external collection.
    async with state.db.sessions.begin() as db:
        news_source=NewsSource(source_key='backup-news-fixture',name='Backup test source',kind='hotlist',platform_key='weibo',hotlist_api_url='https://hotlists.example.org/weibo')
        db.add(news_source); await db.flush()
        news_item=NewsItem(source_id=news_source.id,source_native_id='backup-fixture-1',title='Synthetic recovery fixture',source_name_snapshot=news_source.name,favorite=True)
        news_task=NewsCrawlTask(source_id=news_source.id,trigger='system',status='succeeded',items_seen=1,items_created=1)
        db.add_all([news_item,news_task]); await db.flush()
        db.add_all([
            NewsContent(news_item_id=news_item.id,extraction_status='failed',safe_error_code='test_fixture_no_content'),
            NewsCrawlLog(task_id=news_task.id,source_id=news_source.id,phase='persist',safe_message='Synthetic backup fixture'),
            NewsHotSnapshot(source_id=news_source.id,crawl_task_id=news_task.id,news_item_id=news_item.id,rank=1,title_snapshot=news_item.title),
        ])
        news_job = BackgroundJob(job_type='news.ai', status='success', max_attempts=1, payload={'fixture':'backup-only'})
        db.add(news_job); await db.flush()
        news_analysis = NewsAIAnalysis(id=news_job.id, kind='daily', status='success', provider_id=pid,
            provider_name='offline', model='controlled-backup-fixture', prompt_version=1, schema_hash='a'*64,
            input_hash='b'*64, references=[{'id':str(news_item.id)}], result={'summary':'controlled fixture'}, generated_at=now())
        news_event = NewsEvent(title='Recovery fixture event', first_seen_at=now(), last_seen_at=now())
        news_tag = NewsTag(name='recovery-fixture')
        db.add_all([news_analysis, news_event, news_tag]); await db.flush()
        news_topic = NewsTopic(analysis_id=news_analysis.id, position=0, title='Recovery fixture topic',
            rationale='Controlled source provenance', scores={}, status='drafted', document_id=UUID(doc))
        db.add(news_topic); await db.flush()
        db.add_all([
            NewsDailyReport(analysis_id=news_analysis.id, report_date=now().date(), title='Controlled brief',
                            summary='One fixture', highlights=[], caveats=['Test only']),
            NewsEventItem(event_id=news_event.id, news_item_id=news_item.id),
            NewsEventChange(event_id=news_event.id, action='create', details={'fixture':True}),
            NewsItemTag(news_item_id=news_item.id, tag_id=news_tag.id),
            NewsTopicReference(topic_id=news_topic.id, news_item_id=news_item.id,
                title_snapshot=news_item.title, source_name_snapshot=news_source.name),
        ])
    m=await backup(migrated_url,media,vault); id=m['id']; folder=vault/id
    assert m['file_count']==4 and m['records']['platform_derivatives']==1 and m['records']['publishing_records']==1 and m['records']['manual_metrics']==1
    assert m['migration']==HEAD
    assert all(m['records'][table]==1 for table in ('news_sources','news_items','news_contents','news_crawl_tasks','news_crawl_logs','news_hot_snapshots'))
    assert all(m['records'][table]==1 for table in ('news_ai_analyses','news_daily_reports','news_events',
        'news_event_items','news_event_changes','news_tags','news_item_tags','news_topics','news_topic_references'))
    assert set(p.name for p in folder.iterdir())=={'manifest.json','manifest.hmac','checksums.sha256','application-version.txt','migration-version.txt','database.dump.enc','media.tar.enc'}
    assert 'synthetic-backup-fixture' not in (folder/'manifest.json').read_text() and verify(folder,id)==m
    with pytest.raises(Fault,match='backup_exists'): await backup(migrated_url,media,vault,id)
    with pytest.raises(Fault,match='invalid_backup_id'): await backup(migrated_url,media,vault,'../unsafe')
    admin=migrated_url.rsplit('/',1)[0]+'/postgres'; name='bt_restore_'+uuid4().hex
    args=(admin,name,drill/name,vault,id,drill); assert (await restore(*args))['action']=='plan_only'; assert not (drill/name).exists()
    report=await restore(*args,True); assert report['records_before_session_invalidation']==m['records'] and report['media']['files']==4 and not any(report['media']['relations'].values())
    with pytest.raises(Fault,match='media_target_exists'): await restore(*args,True)
    with pytest.raises(Fault,match='database_target_exists'): await restore(admin,name,tmp_path/'other'/name,vault,id,tmp_path/'other',True)
    with pytest.raises(Fault): await restore(admin,name,media,vault,id,drill,True)
    async with connection(admin,name) as db:
        assert await db.fetchval('SELECT count(*) FROM admin_sessions')==0 and await db.fetchval('SELECT value FROM manual_metrics')==7
        assert await db.fetchval('SELECT revision_number FROM publishing_records')==2
        assert await db.fetchval('SELECT favorite FROM news_items WHERE id=$1',news_item.id) is True
        assert await db.fetchval('SELECT news_item_id FROM news_hot_snapshots')==news_item.id
        assert await db.fetchval('SELECT safe_error_code FROM news_contents')=='test_fixture_no_content'
        assert await db.fetchval('SELECT enabled FROM news_sources') is False
        assert await db.fetchval('SELECT hotlist_api_url FROM news_sources')=='https://hotlists.example.org/weibo'
        assert await db.fetchval('SELECT document_id FROM news_topics')==UUID(doc)
        assert await db.fetchval('SELECT news_item_id FROM news_topic_references')==news_item.id
        assert await db.fetchval('SELECT analysis_id FROM news_daily_reports')==news_analysis.id
    for k,v in [('APP_SECRET_KEY',''),('APP_SECRET_KEY',secrets.token_hex(32))]:
        monkeypatch.setenv(k,v); failed='bt_restore_'+uuid4().hex
        with pytest.raises(AIError): await restore(admin,failed,drill/failed,vault,id,drill,True)
        assert json.loads((drill/failed/'recovery-report.json').read_text())['result']=='failed'
    monkeypatch.setenv('APP_SECRET_KEY',master)
    interrupted='bt_restore_'+uuid4().hex
    def interrupt(*args,**kwargs): raise InterruptedError('fixture')
    with monkeypatch.context() as mock:
        mock.setattr('app.maintenance.recovery.tool',interrupt)
        with pytest.raises(InterruptedError): await restore(admin,interrupted,drill/interrupted,vault,id,drill,True)
    assert json.loads((drill/interrupted/'recovery-report.json').read_text())=={'result':'failed','code':'restore_failed'}
    diagnostic=await data(c.get('maintenance/status')); assert diagnostic['last_backup']['status']=='verified' and diagnostic['migration']==HEAD and str(vault) not in str(diagnostic)
    assert subprocess.run([sys.executable,'-m','app.maintenance','diagnose'],cwd=BACKEND,capture_output=True,check=True).returncode==0
    assert retention(vault,[0,0,0])['preview']==[]
    with pytest.raises(Fault,match='not_a_retention_candidate'): retention(vault,[0,0,0],id)
    second=await backup(migrated_url,media,vault); newest=await backup(migrated_url,media,vault)
    candidates=retention(vault,[0,0,0])['preview']; assert candidates==[second['id']]
    assert retention(vault,[0,0,0],second['id'])['deleted']==second['id']
    assert not (vault/second['id']).exists() and (vault/newest['id']).exists() and folder.exists()
    (folder/'unexpected').touch()
    with pytest.raises(Fault,match='unexpected_backup_contents'): verify(folder,id)
    (folder/'unexpected').unlink()
    raw=(folder/'manifest.json').read_bytes(); (folder/'manifest.json').write_bytes(raw+b' ')
    with pytest.raises(Fault,match='manifest_auth_failed'): verify(folder,id)
    (folder/'manifest.json').write_bytes(raw)
    with monkeypatch.context() as mock:
        mock.setenv('BT_BACKUP_KEY',secrets.token_hex(32))
        with pytest.raises(Fault,match='manifest_auth_failed'): verify(folder,id)
    with (folder/'media.tar.enc').open('ab') as file: file.write(b'x')
    with pytest.raises(Fault,match='checksum_mismatch'): verify(folder,id)
    c.cookies.clear(); assert (await c.get('maintenance/status')).status_code==401


async def test_inspection_and_interruption(lab,migrated_url,tmp_path,monkeypatch):
    c,state,_=lab; media=tmp_path/'source'; media.mkdir(); state.images.store.root=media; vault=tmp_path/'vault'; monkeypatch.setenv('BT_BACKUP_KEY',secrets.token_hex(32))
    assets=(await done(c,await start(c,count=2)))['assets']; png=media/'generated'/(UUID(assets[0]).hex+'.png'); thumb=media/'thumb'/(UUID(assets[0]).hex+'.jpeg')
    png.write_bytes(thumb.read_bytes()); thumb.unlink(); (media/'generated'/(UUID(assets[1]).hex+'.png')).write_bytes(b'broken')
    orphan=media/'generated'/(uuid4().hex+'.png'); orphan.write_bytes(b'unreferenced')
    async with snapshot(migrated_url) as db: _,report=await inspect(db,media)
    problems={p for i in report['issues'] for p in i['problems']}; assert problems>={'mime','size','hash','missing','orphan','decode_or_unsafe_file'} and orphan.exists()
    id='bt-'+uuid4().hex
    with pytest.raises(Fault,match='inventory_failed'): await backup(migrated_url,media,vault,id)
    assert not (vault/id).exists() and (vault/(id+'.partial')).exists() and 'failed' in (vault/'audit.jsonl').read_text()
    with pytest.raises(Fault,match='partial_exists'): await backup(migrated_url,media,vault,id)


async def test_snapshot_waits_for_committed_writer(migrated_url):
    async def read():
        async with snapshot(migrated_url) as reader:
            return await reader.fetchval('SELECT count(*) FROM background_jobs')

    async with connection(migrated_url) as writer:
        async with writer.transaction():
            await writer.execute('SELECT pg_advisory_xact_lock(50005002)')
            initial=await writer.fetchval('SELECT count(*) FROM background_jobs')
            task=asyncio.create_task(read())
            async with asyncio.timeout(5):
                while not await writer.fetchval("SELECT EXISTS(SELECT FROM pg_locks WHERE locktype='advisory' AND objid=50005002 AND NOT granted)"):
                    await asyncio.sleep(.02)
            await writer.execute("INSERT INTO background_jobs(job_type,payload) VALUES('snapshot.fixture','{}')")
        assert await asyncio.wait_for(task,5)==initial+1


async def test_new_backup_rejects_reused_master_key(tmp_path,monkeypatch):
    secret=secrets.token_hex(32)
    monkeypatch.setenv('APP_SECRET_KEY',secret)
    monkeypatch.setenv('BT_BACKUP_KEY',secret.upper())
    with pytest.raises(Fault,match='independent_backup_key_required'):
        await backup(None,tmp_path/'media',tmp_path/'vault')
    assert not (tmp_path/'vault').exists()


def test_archive_and_policy(tmp_path):
    for i,name in enumerate(('../x','/outside','generated/../original/a.png','C:/x')):
        archive=tmp_path/f'{i}.tar'
        with tarfile.open(archive,'w') as t: t.addfile(tarfile.TarInfo(name),io.BytesIO())
        with pytest.raises(Fault,match='unsafe_member'): unpack(archive,{},tmp_path)
    rows=[{'id':str(i),'valid':True,'time':f'2026-01-0{i}T12:00:00+00:00'} for i in (1,2,3)]
    assert policy(rows,[0,0,0],{'1'})==['2'] and not policy(rows,[0,0,0],set())
    with exclusive(tmp_path),pytest.raises(Fault,match='backup_in_use'),exclusive(tmp_path): pass
    if os.name=='posix':
        folder=tmp_path/'public'; folder.mkdir(); folder.chmod(0o755)
        with pytest.raises(Fault,match='private_directory_required'): private(folder)
