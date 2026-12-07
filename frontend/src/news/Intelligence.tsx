import {useEffect, useRef, useState} from 'react';
import {useRows} from '../writing/shared';
import {Item, Page, Pager, RequestError, State, message, request, root, time, useData} from './common';

type Reference = {id: string; title: string; url: string | null; source_name: string; fingerprint: string; first_seen_at: string};
type Analysis = {id: string; kind: string; status: string; model: string; provider_name: string; prompt_version: number;
  created_at: string; generated_at: string | null; applied_at: string | null; safe_error_code: string | null;
  references: Reference[]; result: Record<string, unknown> | null; input_tokens: number | null; output_tokens: number | null;
  input_count: number; available_count: number | null; report_date: string | null; adopted_event_groups: Record<string, string>};
type Pending = {body: Record<string, unknown>; id?: string};
type Event = {id: string; title: string; summary: string; status: string; version: number; first_seen_at: string; last_seen_at: string; items?: Reference[]};
type Topic = {id: string; analysis_id: string | null; title: string; rationale: string; scores: Record<string, {value: number | null; reason: string}>;
  status: string; favorite: boolean; version: number; document_id: string | null; references: {item_id: string; title: string; url: string | null; source_name: string}[]};
const names: Record<string, string> = {queued: '排队中', running: '分析中', success: '已生成，须核查', failed: '失败',
  unknown: '结果未知，请核对供应商账单；系统不会自动重试', cancelled: '已取消'};

export function SourceLinks({refs}: {refs: {title: string; url: string | null; source_name: string}[]}) {
  return <ul>{refs.map((ref, index) => <li key={index}>{ref.source_name} · {ref.url && /^https?:\/\//i.test(ref.url)
    ? <a href={ref.url} target="_blank" rel="noopener noreferrer">{ref.title}</a> : ref.title}</li>)}</ul>;
}

function Structured({value}: {value: unknown}) {
  if (value === null) return <span>未知</span>;
  if (Array.isArray(value)) return <ul>{value.map((v, i) => <li key={i}><Structured value={v}/></li>)}</ul>;
  if (typeof value === 'object') {
    const labels: Record<string, string> = {summary: '摘要', category: '分类', keywords: '关键词', entities: '实体',
      event_analysis: '事件分析', heat_analysis: '热度分析', value_analysis: '新闻价值', trend_analysis: '趋势建议',
      fact_checks: '人工核查', references: '依据新闻编号', title: '标题', topics: '选题建议', rationale: '选题理由', scores: '编辑评分',
      timeliness: '时效性', attention: '关注度', value: 'reason' in value ? '分值' : '内容价值', difficulty: '创作难度', reason: '依据', highlights: '重点新闻', caveats: '限制与遗漏', event_groups: '待核查事件分组'};
    return <dl>{Object.entries(value as Record<string, unknown>).map(([k, v]) => <div key={k}><dt><strong>{labels[k] || k}</strong></dt><dd><Structured value={v}/></dd></div>)}</dl>;
  }
  return <span className="news-analysis-text">{String(value)}</span>;
}

export function AnalysisComposer({itemIds = [], eventId, daily = false, onDone}: {
  itemIds?: string[]; eventId?: string; daily?: boolean; onDone?: () => void;
}) {
  const storageKey = 'bt-news-analysis-pending';
  const [pending, setPending] = useState<Pending | null>(() => {try {return JSON.parse(sessionStorage.getItem(storageKey) || 'null');} catch {return null;}});
  const [kind, setKind] = useState(daily ? 'daily' : 'analysis'), [model, setModel] = useState('');
  const [day, setDay] = useState(() => new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date()));
  const [confirmed, confirmCharge] = useState(false), [sharing, confirmSharing] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [job, setJob] = useState<Analysis | null>(null);
  const gate = useRef(false);
  const models = useRows<{id: string; name: string; provider_id: string; is_enabled: boolean; is_default: boolean}>('models?model_type=text', true);
  const providers = useRows<{id: string; name: string; is_enabled: boolean}>('providers', true);
  const available = models.rows.filter(m => m.is_enabled && providers.rows.some(p => p.id === m.provider_id && p.is_enabled));
  const chosen = available.find(m => m.id === model) || available.find(m => m.is_default);
  const active = !!job && ['queued', 'running'].includes(job.status);
  function remember(value: Pending | null) {
    if (value) sessionStorage.setItem(storageKey, JSON.stringify(value)); else sessionStorage.removeItem(storageKey);
    setPending(value);
  }
  useEffect(() => {
    if (!pending?.id) return;
    let live = true, timer: ReturnType<typeof setTimeout>;
    const id = pending.id;
    async function poll() {
      try {const next = await request<Analysis>('/analyses/' + id); if (!live) return; setJob(next);
        if (['queued', 'running'].includes(next.status)) timer = setTimeout(poll, 1000);
        else {remember(null); onDone?.();}
      } catch (e) {if (live) {setError(message(e)); timer = setTimeout(poll, 3000);}}
    }
    void poll(); return () => {live = false; clearTimeout(timer);};
  }, [pending?.id]);
  async function send(value: Pending) {
    if (gate.current) return; gate.current = true; setBusy(true); setError('');
    try {remember(value); const next = await request<Analysis>('/analyses', 'POST', value.body);
      setJob(next); remember({...value, id: next.id}); confirmCharge(false); confirmSharing(false);
    } catch (e) {
      if (e instanceof RequestError && e.status >= 400 && e.status < 500 && e.status !== 408) remember(null);
      setError(message(e));
    } finally {setBusy(false); gate.current = false;}
  }
  return <section className="news-card" aria-label="新闻 AI 分析"><h3>{daily ? '每日新闻简报' : '分析选中新闻'}</h3>
    <p>仅发送标题、最多 1200 字摘要和最近三次原生榜单观察；不发送采集正文。输出是待核查的模型建议。</p>
    <fieldset disabled={busy || active || !!pending}>
      {!daily && <label>分析用途<select value={kind} onChange={e => setKind(e.target.value)}><option value="analysis">摘要、分类与事件分析</option><option value="topics">智能选题建议</option></select></label>}
      {daily ? <label>简报日期（上海）<input type="date" value={day} onChange={e => setDay(e.target.value)}/></label> : <p>已选择 {eventId ? '一个事件' : itemIds.length + ' 条新闻'}，单次最多 20 条。</p>}
      <label>文本模型<select value={chosen?.id || ''} onChange={e => {setModel(e.target.value); confirmCharge(false); confirmSharing(false);}}><option value="">请选择模型</option>
        {available.map(m => <option key={m.id} value={m.id}>{providers.rows.find(p => p.id === m.provider_id)?.name} / {m.name}</option>)}</select></label>
      <label className="check"><input type="checkbox" checked={sharing} onChange={e => confirmSharing(e.target.checked)}/>确认有权将这些标题、摘要和观察数据发送给所选供应商</label>
      <label className="check"><input type="checkbox" checked={confirmed} onChange={e => confirmCharge(e.target.checked)}/>确认真实调用，可能产生费用</label>
      <button disabled={!chosen || !sharing || !confirmed || (!daily && !eventId && !itemIds.length)} onClick={() => void send({body: {
        request_id: crypto.randomUUID(), kind, model_id: chosen?.id, sharing_confirmed: true, charge_confirmed: true,
        ...(daily ? {report_date: day} : eventId ? {event_id: eventId} : {item_ids: itemIds}),
      }})}>提交分析</button>
    </fieldset>
    {pending && !pending.id && <p><button disabled={busy} onClick={() => void send(pending)}>查询或重试原请求</button> 保留同一请求编号，避免重复计费。</p>}
    <p role="alert">{error || models.error || providers.error}</p>
    {job && <AnalysisResult job={job} onChange={setJob}/>}
  </section>;
}

function AnalysisResult({job, onChange}: {job: Analysis; onChange?: (job: Analysis) => void}) {
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  async function adopt() {
    if (busy || !confirm('已核查来源、事实和评分，保存为待选选题？')) return;
    setBusy(true); setError('');
    try {await request('/analyses/' + job.id + '/topics', 'POST', {base_version: 1, review_confirmed: true});
      onChange?.(await request<Analysis>('/analyses/' + job.id));
    } catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  async function adoptLabels() {
    if (busy || job.references.length !== 1 || !job.result || !confirm('已核查分类和关键词，更新该新闻分类与标签？')) return;
    setBusy(true); setError('');
    try {await request('/items/' + job.references[0].id + '/labels', 'PUT', {input_hash: job.references[0].fingerprint,
      category: job.result.category, tags: job.result.keywords});} catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  async function adoptEvent(index: number) {
    if (busy || !confirm('已核对实体、时间和事实，确认该分组属于同一具体事件？')) return;
    setBusy(true); setError('');
    try {await request('/analyses/' + job.id + '/events', 'POST', {group_index: index, review_confirmed: true});
      onChange?.(await request<Analysis>('/analyses/' + job.id));
    } catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  return <article className="news-row" aria-label="新闻分析结果"><p role="status">{names[job.status] || job.status} · {job.safe_error_code}</p>
    <small>{job.provider_name} / {job.model} · 提示词 v{job.prompt_version} · {time(job.generated_at || job.created_at)} · 输入 {job.input_tokens ?? '未知'} / 输出 {job.output_tokens ?? '未知'} Token</small>
    <p>本次依据 {job.input_count} 条新闻{job.kind === 'daily' ? ' / 当日已有 ' + job.available_count + ' 条（上海 ' + job.report_date + '，按首次采集时间取最近 20 条）' : ''}。</p>
    <SourceLinks refs={job.references}/>{job.result && <Structured value={job.result}/>}
    {job.kind === 'analysis' && Array.isArray(job.result?.event_groups) && job.result.event_groups.map((_, index) =>
      <button key={index} disabled={busy || !!job.adopted_event_groups[String(index)]} onClick={() => void adoptEvent(index)}>{job.adopted_event_groups[String(index)] ? '事件分组 ' + (index + 1) + ' 已采纳' : '核查并采纳事件分组 ' + (index + 1)}</button>)}
    {job.kind === 'topics' && job.result && <button disabled={busy || !!job.applied_at} onClick={() => void adopt()}>{job.applied_at ? '已保存为选题' : '核查并保存选题'}</button>}
    {job.kind === 'analysis' && job.references.length === 1 && job.result && <button disabled={busy} onClick={() => void adoptLabels()}>核查并采用分类与关键词</button>}
    <p role="alert">{error}</p>
  </article>;
}

export function Analyses({revision, daily = false}: {revision: number; daily?: boolean}) {
  const [page, setPage] = useState(1), [changed, refresh] = useState(0), [selected, select] = useState<Analysis | null>(null);
  const rows = useData<Page<Analysis>>('/analyses?page=' + page + (daily ? '&kind=daily' : ''), revision + changed);
  return <><h2>{daily ? '每日简报' : 'AI 分析历史'}</h2>{daily && <AnalysisComposer daily onDone={() => refresh(x => x + 1)}/>}
    {!daily && <p>在<a href={root + '?view=news'}>新闻资讯</a>选择新闻，或在事件详情中发起分析。</p>}
    <State {...rows} empty={!rows.data?.items.length}/>{rows.data?.items.map(j => <div className="news-row" key={j.id}>
      <button onClick={() => select(j)}>{j.kind === 'daily' ? '新闻简报' : j.kind === 'topics' ? '智能选题' : '新闻分析'} · {names[j.status]} · {time(j.created_at)}</button>
    </div>)}{selected && <AnalysisResult key={selected.id} job={selected} onChange={j => {select(j); refresh(x => x + 1);}}/>}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}</>;
}

export function SelectionTools({items, clear, onChange}: {items: Item[]; clear: () => void; onChange: () => void}) {
  const [title, setTitle] = useState(''), [rationale, setRationale] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const events = useData<Page<Event>>('/events?status=active&page_size=100', 0);
  const [eventId, chooseEvent] = useState('');
  async function create(kind: 'events' | 'topics') {
    setBusy(true); setError('');
    try {await request('/' + kind, 'POST', {title, item_ids: items.map(i => i.id), ...(kind === 'topics' ? {rationale} : {summary: rationale})});
      clear(); onChange();} catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  async function addToEvent() {
    if (!eventId || busy) return;
    setBusy(true); setError('');
    try {const latest = await request<Event>('/events/' + eventId);
      await request('/events/' + eventId + '/items', 'POST', {base_version: latest.version, action: 'add', item_ids: items.map(i => i.id)});
      clear(); onChange();
    } catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  return <section className="news-card"><h3>已选 {items.length} 条新闻</h3><SourceLinks refs={items.map(i => ({title: i.title, url: i.canonical_url, source_name: i.source_name_snapshot}))}/>
    <button onClick={clear}>清除选择</button><AnalysisComposer itemIds={items.map(i => i.id)}/>
    <h3>人工建立事件或选题</h3><fieldset disabled={busy}><label>标题<input maxLength={300} value={title} onChange={e => setTitle(e.target.value)}/></label>
      <label>摘要 / 选题理由<textarea maxLength={2000} value={rationale} onChange={e => setRationale(e.target.value)}/></label>
      <button disabled={!title.trim()} onClick={() => void create('events')}>确认属于同一事件</button>
      <button disabled={!title.trim() || !rationale.trim()} onClick={() => void create('topics')}>建立人工选题</button>
      <label>加入已有事件<select value={eventId} onChange={e => chooseEvent(e.target.value)}><option value="">选择最近 100 个活跃事件</option>{events.data?.items.map(e => <option key={e.id} value={e.id}>{e.title}</option>)}</select></label>
      <button disabled={!eventId} onClick={() => void addToEvent()}>核查并加入事件</button></fieldset><p role="alert">{error || events.error}</p></section>;
}

export function RelatedPanel({item, onSelect, close}: {item: Item; onSelect: (ids: string[]) => void; close: () => void}) {
  const rows = useData<{method: string; items: {item: Reference; title_similarity: number; summary_similarity: number; reason: string}[]}>('/items/' + item.id + '/related', 0);
  const [revision, refresh] = useState(0), [category, setCategory] = useState<string | null>(null), [tags, setTags] = useState<string | null>(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const labels = useData<{category: string; tags: string[]; input_hash: string}>('/items/' + item.id + '/labels', revision);
  const [selected, setSelected] = useState<string[]>([]);
  async function saveLabels() {
    if (!labels.data || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {await request('/items/' + item.id + '/labels', 'PUT', {input_hash: labels.data.input_hash,
      category: category ?? labels.data.category, tags: (tags ?? labels.data.tags.join(',')).split(/[,，]/).map(t => t.trim()).filter(Boolean)});
      setCategory(null); setTags(null); setNotice('分类与标签已保存。'); refresh(x => x + 1);
    } catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  return <section className="news-card" aria-label="相似新闻候选"><h3>{item.title}</h3><button onClick={close}>关闭相似新闻</button>
    <p>三日观察窗口内最多比较最近 300 条新闻，使用标题与摘要字面相似度。须人工核对实体、时间和事实后关联。</p>
    {labels.data && <p>分类：{labels.data.category} · 标签：{labels.data.tags.join('、') || '暂无'}</p>}
    {labels.data && <fieldset disabled={busy}><label>调整新闻分类<input maxLength={80} value={category ?? labels.data.category} onChange={e => setCategory(e.target.value)}/></label>
      <label>新闻标签（逗号分隔）<input maxLength={1600} value={tags ?? labels.data.tags.join(', ')} onChange={e => setTags(e.target.value)}/></label>
      <button onClick={() => void saveLabels()}>保存分类与标签</button></fieldset>}
    <p role="alert">{error || labels.error}</p><p role="status">{notice}</p>
    <State {...rows} empty={!rows.data?.items.length}/>{rows.data?.items.map(r => <div className="news-row" key={r.item.id}>
      <label className="check"><input type="checkbox" checked={selected.includes(r.item.id)} disabled={selected.length >= 19 && !selected.includes(r.item.id)}
        onChange={e => setSelected(e.target.checked ? [...selected, r.item.id] : selected.filter(id => id !== r.item.id))}/>{r.item.title}</label>
      <small>标题字面相似度 {Math.round(r.title_similarity * 100)}% · {r.reason}</small><SourceLinks refs={[r.item]}/></div>)}
    <button disabled={!selected.length} onClick={() => onSelect([item.id, ...selected])}>选择这些新闻以核查、分析或关联事件</button></section>;
}

export function Events({revision}: {revision: number}) {
  const [page, setPage] = useState(1), [changed, refresh] = useState(0), [selected, select] = useState<Event | null>(null);
  const [error, setError] = useState('');
  const rows = useData<Page<Event>>('/events?page=' + page, revision + changed);
  async function open(id: string) {try {select(await request<Event>('/events/' + id));} catch (e) {setError(message(e));}}
  return <><h2>事件追踪</h2><p>相似新闻先由人工核对后关联。原始来源独立保留，时间线使用采集观察时间。</p>
    <State {...rows} empty={!rows.data?.items.length}/>{rows.data?.items.map(e => <article className="news-row" key={e.id}>
      <button onClick={() => void open(e.id)}>{e.title}</button><small>{e.status} · v{e.version} · {time(e.first_seen_at)} — {time(e.last_seen_at)}</small></article>)}
    <p role="alert">{error}</p>{selected && <EventDetail key={selected.id + ':' + selected.version} event={selected} all={rows.data?.items || []} onChange={e => {select(e); refresh(x => x + 1);}}/>}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}</>;
}

function EventDetail({event, all, onChange}: {event: Event; all: Event[]; onChange: (e: Event) => void}) {
  const [title, setTitle] = useState(event.title), [summary, setSummary] = useState(event.summary), [ids, setIds] = useState<string[]>([]);
  const [otherId, setOtherId] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const changes = useData<Page<{id: string; action: string; created_at: string}>>('/events/' + event.id + '/changes', event.version);
  async function mutate(suffix: string, body: object, method = 'POST') {
    if (busy) return; setBusy(true); setError('');
    try {const next = await request<Event>('/events/' + event.id + suffix, method, {base_version: event.version, ...body}); onChange(next);} catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  const other = all.find(e => e.id === otherId);
  return <section className="news-card"><h3>{event.title}</h3><fieldset disabled={busy || event.status === 'merged'}>
    <label>事件标题<input maxLength={300} value={title} onChange={e => setTitle(e.target.value)}/></label>
    <label>事件摘要<textarea maxLength={4000} value={summary} onChange={e => setSummary(e.target.value)}/></label>
    <button onClick={() => void mutate('', {title, summary, status: event.status === 'archived' ? 'archived' : 'active'}, 'PUT')}>保存事件</button>
    <button onClick={() => void mutate('', {title, summary, status: event.status === 'archived' ? 'active' : 'archived'}, 'PUT')}>{event.status === 'archived' ? '恢复事件' : '归档事件'}</button>
    <h4>新闻观察时间线</h4>{event.items?.map(i => <div className="news-row" key={i.id}><label className="check"><input type="checkbox" checked={ids.includes(i.id)} onChange={e => setIds(e.target.checked ? [...ids, i.id] : ids.filter(id => id !== i.id))}/>{i.title}</label><small>{time(i.first_seen_at)}</small><SourceLinks refs={[i]}/></div>)}
    <button disabled={!ids.length} onClick={() => void mutate('/items', {action: 'remove', item_ids: ids})}>从事件移除选中新闻</button>
    <button disabled={!ids.length || !title.trim()} onClick={() => void mutate('/split', {title, item_ids: ids})}>选中新闻拆分为新事件</button>
    <label>合并另一个事件<select value={otherId} onChange={e => setOtherId(e.target.value)}><option value="">选择当前页事件</option>{all.filter(e => e.id !== event.id && e.status !== 'merged').map(e => <option key={e.id} value={e.id}>{e.title}</option>)}</select></label>
    <button disabled={!other} onClick={() => {if (other && confirm('核查后将所选事件合并到当前事件？')) void mutate('/merge', {other_id: other.id, other_version: other.version});}}>确认合并到当前事件</button>
  </fieldset><p role="alert">{error}</p>{event.status !== 'merged' && <AnalysisComposer eventId={event.id}/>}
    <details><summary>事件操作记录</summary><State {...changes} empty={!changes.data?.items.length}/>{changes.data?.items.map(c => <p key={c.id}>{time(c.created_at)} · {c.action}</p>)}</details></section>;
}

export function Topics({revision}: {revision: number}) {
  const [page, setPage] = useState(1), [changed, refresh] = useState(0), [status, setStatus] = useState(''), [favorite, setFavorite] = useState(false);
  const rows = useData<Page<Topic>>('/topics?page=' + page + (status ? '&status=' + status : '') + (favorite ? '&favorite=true' : ''), revision + changed);
  return <><h2>智能选题</h2><p>AI 评分仅供编辑参考。先核查来源、编辑并设为入选，再进入现有文章编辑器。</p>
    <div className="fields"><label>选题状态<select value={status} onChange={e => {setStatus(e.target.value); setPage(1);}}><option value="">全部</option><option value="inbox">待选</option><option value="selected">入选</option><option value="rejected">淘汰</option><option value="drafted">已建稿</option></select></label>
      <label className="check"><input type="checkbox" checked={favorite} onChange={e => {setFavorite(e.target.checked); setPage(1);}}/>仅收藏</label></div>
    <State {...rows} empty={!rows.data?.items.length}/>{rows.data?.items.map(t => <TopicCard key={t.id + ':' + t.version} topic={t} onChange={() => refresh(x => x + 1)}/>)}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}</>;
}

function TopicCard({topic, onChange}: {topic: Topic; onChange: () => void}) {
  const [title, setTitle] = useState(topic.title), [rationale, setRationale] = useState(topic.rationale);
  const [status, setStatus] = useState(topic.status), [favorite, setFavorite] = useState(topic.favorite), [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function save() {setBusy(true); setError(''); try {await request('/topics/' + topic.id, 'PUT', {base_version: topic.version, title, rationale, status, favorite}); onChange();} catch (e) {setError(message(e));} finally {setBusy(false);}}
  async function draft() {
    if (!confirm('已核查选题与来源，创建文章草稿并打开原编辑器？')) return;
    setBusy(true); setError(''); try {const next = await request<Topic>('/topics/' + topic.id + '/draft', 'POST', {base_version: topic.version, review_confirmed: true});
      location.assign('/admin/writing/editor?id=' + next.document_id);
    } catch (e) {setError(message(e));} finally {setBusy(false);}
  }
  return <article className="news-card"><h3>{topic.title}</h3><SourceLinks refs={topic.references}/>{topic.analysis_id && <small>AI 分析编号：{topic.analysis_id}</small>}
    {!!Object.keys(topic.scores).length && <Structured value={{scores: topic.scores}}/>}
    <fieldset disabled={busy || !!topic.document_id}><label>选题标题<input maxLength={300} value={title} onChange={e => setTitle(e.target.value)}/></label>
      <label>选题理由<textarea maxLength={2000} value={rationale} onChange={e => setRationale(e.target.value)}/></label>
      <label>处理状态<select aria-label="处理状态" value={status} onChange={e => setStatus(e.target.value)}><option value="inbox">待选</option><option value="selected">入选</option><option value="rejected">淘汰</option>{topic.document_id && <option value="drafted">已建稿</option>}</select></label>
      <label className="check"><input type="checkbox" checked={favorite} onChange={e => setFavorite(e.target.checked)}/>收藏选题</label><button onClick={() => void save()}>保存选题</button>
      <button disabled={topic.status !== 'selected' || title !== topic.title || rationale !== topic.rationale || status !== topic.status || favorite !== topic.favorite} onClick={() => void draft()}>进入内容创作</button></fieldset>
    {topic.document_id && <a href={'/admin/writing/editor?id=' + topic.document_id}>打开已关联文章</a>}<p role="alert">{error}</p></article>;
}

export function DocumentSources({documentId}: {documentId: string}) {
  const rows = useData<Topic[]>('/documents/' + documentId + '/references', 0);
  if (rows.loading || (!rows.error && !rows.data?.length)) return null;
  return <aside aria-label="新闻来源关联"><h2>新闻选题来源</h2>{rows.error && <p role="alert">{rows.error}</p>}{rows.data?.map(t => <div key={t.id}>
    <a href={root + '?view=topics'}>{t.title}</a><p>{t.rationale}</p><SourceLinks refs={t.references}/></div>)}</aside>;
}
