import {useRef, useState, type FormEvent} from 'react';
import {Log, Page, Pager, Platform, Source, State, message, request, root, time, useData} from './common';

export default function Sources({revision}: {revision: number}) {
  const query = new URLSearchParams(location.search);
  const [page, setPage] = useState(1), [kind, setKind] = useState(query.get('kind') || '');
  const [changed, setChanged] = useState(0), [busy, setBusy] = useState(''), [error, setError] = useState('');
  const [editing, setEditing] = useState<Source | null>(null), [creating, setCreating] = useState(false);
  const [logSource, setLogSource] = useState(query.get('source_id') || '');
  const [logPage, setLogPage] = useState(1), [level, setLevel] = useState('');
  const requests = useRef(new Map<string, string>());
  const params = new URLSearchParams({page: String(page), page_size: '20'});
  if (kind) params.set('kind', kind);
  const sources = useData<Page<Source>>('/sources?' + params, revision + changed);
  const catalog = useData<Platform[]>('/hotlists/platforms', revision + changed);
  async function act(key: string, operation: () => Promise<unknown>) {
    if (busy) return;
    setBusy(key); setError('');
    try { await operation(); setChanged(x => x + 1); }
    catch (e) { setError(message(e)); setChanged(x => x + 1); }
    finally { setBusy(''); }
  }
  async function crawl(source: Source) {
    const id = requests.current.get(source.id) || crypto.randomUUID();
    requests.current.set(source.id, id);
    await act(source.id, async () => {
      await request('/sources/' + source.id + '/crawl', 'POST', {request_id: id});
      requests.current.delete(source.id);
    });
  }
  return <><h2>新闻来源与 RSS 管理</h2>
    <p>新增来源默认停用。先审核条款，再验证接口，最后显式启用。验证只检查响应和协议，不会导入新闻。</p>
    <div className="actions"><label>来源类型<select value={kind} onChange={e => {setKind(e.target.value); setPage(1);}}>
      <option value="">所有类型</option><option value="rss">RSS / Atom</option><option value="hotlist">热榜接口</option><option value="manual">手工来源</option>
    </select></label><button disabled={!!busy} onClick={() => {setCreating(true); setEditing(null);}}>添加来源</button></div>
    {(creating || editing) && <SourceForm key={editing?.id || 'new'} source={editing} platforms={catalog.data || []}
      cancel={() => {setCreating(false); setEditing(null);}} saved={() => {setCreating(false); setEditing(null); setPage(1); setChanged(x => x + 1);}}/>}
    {error && <p role="alert">{error}</p>}<State {...sources} empty={!sources.data?.items.length}/>
    {sources.data?.items.map(source => <article className="news-source" key={source.id}>
      <div className="model-row"><div><h3>{source.name}</h3><small>{source.kind === 'rss' ? 'RSS / Atom' : source.kind === 'hotlist' ?
        '热榜 · ' + (catalog.data?.find(p => p.platform_key === source.platform_key)?.platform_name || source.platform_key) : '手工来源'} · 每 {source.poll_interval_seconds} 秒 · {source.category}</small></div>
        <span>{source.enabled ? '启用' : '停用'} · {source.verification_status === 'verified' ? '已验证' : '未验证'}</span></div>
      <small>{source.feed_url || source.hotlist_api_url || '未配置网络接口'}</small>
      <small>关键词：{source.keywords.join('、') || '不限'} · 验证 {time(source.verified_at)} · {source.verification_type || '未验证'}</small>
      <small>最近尝试 {time(source.last_attempt_at)} · 成功 {time(source.last_success_at)} · 下次采集 {time(source.next_crawl_at)}</small>
      {source.safe_error_code && <p role="status">最近错误：{source.safe_error_code}</p>}
      {source.verification_note && <small>{source.verification_note}</small>}
      <div className="actions">
        <button disabled={!!busy} onClick={() => {setEditing(source); setCreating(false);}}>编辑来源</button>
        <button disabled={!!busy || source.kind === 'manual'} onClick={() => void act(source.id,
          () => request('/sources/' + source.id + '/verify', 'POST'))}>{busy === source.id ? '处理中…' : '验证接口'}</button>
        <button disabled={!!busy || source.verification_status !== 'verified'} onClick={() => void act(source.id,
          () => request('/sources/' + source.id, 'PATCH', {enabled: !source.enabled}))}>{source.enabled ? '停用' : '启用'}</button>
        <button disabled={!!busy || !source.enabled} onClick={() => void crawl(source)}>立即采集</button>
        <button onClick={() => {setLogSource(source.id); setLogPage(1);}}>查看来源日志</button>
        <a href={root + '?view=news&source_id=' + source.id}>查看新闻</a>
        <button disabled={!!busy} onClick={() => {
          if (confirm('归档此来源并停止后续采集？已有新闻和历史任务会保留。')) void act(source.id,
            () => request('/sources/' + source.id, 'DELETE'));
        }}>归档来源</button>
      </div>
    </article>)}
    {sources.data && <Pager page={page} total={sources.data.total} set={setPage}/>}
    {logSource && <section className="news-card"><h2>来源采集与验证日志</h2>
      <label>日志级别<select value={level} onChange={e => {setLevel(e.target.value); setLogPage(1);}}><option value="">全部级别</option>
        <option value="info">信息</option><option value="warning">警告</option><option value="error">错误</option></select></label>
      <SourceLogs sourceId={logSource} page={logPage} level={level} setPage={setLogPage} revision={revision + changed}/>
    </section>}
  </>;
}

function SourceLogs({sourceId, page, level, setPage, revision}: {
  sourceId: string; page: number; level: string; setPage: (n: number) => void; revision: number;
}) {
  const rows = useData<Page<Log>>('/sources/' + sourceId + '/logs?page=' + page + '&page_size=20' +
    (level ? '&level=' + level : ''), revision);
  return <><State {...rows} empty={!rows.data?.items.length}/>{rows.data?.items.map(log => <div className="news-log" key={log.id}>
    <strong>{log.level} · {log.phase} · {log.safe_error_code || '—'}</strong><span>{log.safe_message}</span>
    <small>{time(log.occurred_at)} · HTTP {log.http_status ?? '未知'} · {log.elapsed_ms ?? '未知'} ms ·
      <a href={root + '?view=tasks&task=' + log.task_id}>查看任务</a></small></div>)}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}</>;
}

function SourceForm({source, platforms, cancel, saved}: {
  source: Source | null; platforms: Platform[]; cancel: () => void; saved: () => void;
}) {
  const [kind, setKind] = useState(source?.kind || 'rss');
  const [name, setName] = useState(source?.name || ''), [url, setUrl] = useState(source?.feed_url || source?.hotlist_api_url || '');
  const [platform, setPlatform] = useState(source?.platform_key || 'weibo');
  const [terms, setTerms] = useState(source?.terms_url || ''), [reviewed, setReviewed] = useState(!!source?.terms_reviewed_at);
  const [interval, setInterval] = useState(source?.poll_interval_seconds || 1800);
  const [category, setCategory] = useState(source?.category || 'general'), [keywords, setKeywords] = useState(source?.keywords.join('\n') || '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const changedEndpoint = source && url !== (source.feed_url || source.hotlist_api_url || '');
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    const body: Record<string, unknown> = {name, poll_interval_seconds: interval, category,
      keywords: keywords.split(/[\n,，]/).map(x => x.trim()).filter(Boolean), terms_url: terms || null};
    if (!source) {body.kind = kind; body.platform_key = kind === 'hotlist' ? platform : null;}
    if (kind === 'rss') body.feed_url = url;
    if (kind === 'hotlist') body.hotlist_api_url = url;
    if (!source || reviewed !== !!source.terms_reviewed_at || changedEndpoint || terms !== source.terms_url) body.terms_reviewed = reviewed;
    try {await request(source ? '/sources/' + source.id : '/sources', source ? 'PATCH' : 'POST', body); saved();}
    catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  return <section className="news-card" aria-label={source ? '编辑新闻来源' : '添加新闻来源'}><h2>{source ? '编辑来源' : '添加来源'}</h2>
    <form onSubmit={e => void submit(e)}><fieldset disabled={busy}><div className="fields">
      <label>来源名称<input required maxLength={160} value={name} onChange={e => setName(e.target.value)}/></label>
      <label>来源类型<select disabled={!!source} value={kind} onChange={e => {setKind(e.target.value); setUrl(''); setReviewed(false);}}>
        <option value="rss">RSS / Atom</option><option value="hotlist">热榜 JSON API</option>{kind === 'manual' && <option value="manual">手工来源</option>}</select></label>
      {kind === 'hotlist' && <label>平台<select disabled={!!source} value={platform} onChange={e => setPlatform(e.target.value)}>
        {platforms.map(p => <option value={p.platform_key} key={p.platform_key}>{p.platform_name}</option>)}</select></label>}
      {kind !== 'manual' && <label>{kind === 'rss' ? 'RSS / Atom 地址' : '热榜 HTTPS API 地址'}<input required type="url" maxLength={2048} value={url}
        onChange={e => {setUrl(e.target.value); setReviewed(false);}} placeholder="https://…"/></label>}
      <label>来源条款地址<input type="url" maxLength={2048} value={terms} onChange={e => {setTerms(e.target.value); setReviewed(false);}} placeholder="https://…"/></label>
      <label>采集间隔（秒）<input required type="number" min={60} max={86400} step={1} value={interval} onChange={e => setInterval(Number(e.target.value))}/></label>
      <label>新闻分类<input required maxLength={80} value={category} onChange={e => setCategory(e.target.value)}/></label>
      <label>关键词过滤<textarea rows={3} value={keywords} onChange={e => setKeywords(e.target.value)} placeholder="每行一个，最多 30 个；任一匹配标题或摘要，留空不过滤"/></label>
    </div>
      {kind === 'hotlist' && <p>接口必须返回 BaoTuo 的 baotuo.hotlist.v1 规范协议。当前没有内置地址，不保证兼容 daily-hot-api 原始响应。配置接口不代表已接入平台。</p>}
      <label className="news-check"><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)}/>
        我已审核来源及平台条款，确认本次处理范围得到允许</label>
      {(changedEndpoint || source && terms !== source.terms_url) && <p>修改地址或条款会清除验证并停用来源，需要重新审核、验证与启用。</p>}
      <div className="actions"><button>{busy ? '保存中…' : source ? '保存来源' : '创建停用来源'}</button><button type="button" onClick={cancel}>取消</button></div>
    </fieldset></form>{error && <p role="alert">{error}</p>}
  </section>;
}
