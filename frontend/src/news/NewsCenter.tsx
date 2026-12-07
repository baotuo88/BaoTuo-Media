import {useState} from 'react';
import {Bookmark, ExternalLink, RefreshCw} from 'lucide-react';
import {Item, Page, Platform, Snapshot, State, Pager, dateWindow, request, root, statusName, time, useData} from './common';
import Sources from './Sources';
import Tasks from './Tasks';
import ContentPanel from './ContentPanel';
import {Analyses, Events, RelatedPanel, SelectionTools, Topics} from './Intelligence';
import './news.css';

type Dashboard = {
  local_date: string; timezone: string; today_news_count: number; today_hot_snapshot_count: number;
  source_count: number; enabled_source_count: number; task_counts: Record<string, number>;
  latest_items: Item[]; latest_tasks: {id: string; status: string; created_at: string}[];
  source_counts: {source_id: string; name: string; enabled: boolean; archived: boolean; item_count: number}[];
  activity_series: {local_date: string; news_count: number; snapshot_count: number}[];
};
const navigation = [['overview', '新闻总览'], ['hot', '全网热榜'], ['news', '新闻资讯'],
  ['sources', '来源管理'], ['tasks', '采集任务'], ['events', '事件追踪'], ['ai', 'AI 分析'],
  ['reports', '每日简报'], ['topics', '智能选题']] as const;

export default function NewsCenter() {
  const view = new URLSearchParams(location.search).get('view') || 'overview';
  const [revision, refresh] = useState(0);
  return <section className="catalog writing news-center">
    <header className="news-heading"><div><span className="eyebrow">NEWS INTELLIGENCE</span>
      <h1>新闻情报中心</h1><p className="muted">仅展示实际配置与采集的数据 · 时间为 Asia/Shanghai</p></div>
      <button onClick={() => refresh(x => x + 1)}><RefreshCw size={16}/>刷新数据</button></header>
    <nav className="news-tabs" aria-label="新闻中心导航">{navigation.map(([key, label]) =>
      <a href={root + '?view=' + key} key={key} aria-current={view === key ? 'page' : undefined}>{label}</a>)}</nav>
    {view === 'sources' ? <Sources revision={revision}/> : view === 'tasks' ? <Tasks revision={revision}/> :
      view === 'events' ? <Events revision={revision}/> : view === 'ai' ? <Analyses revision={revision}/> :
      view === 'reports' ? <Analyses revision={revision} daily/> : view === 'topics' ? <Topics revision={revision}/> :
      view === 'news' ? <NewsList revision={revision}/> : view === 'hot' ? <HotLists revision={revision}/> :
      <Overview revision={revision}/>}
  </section>;
}

function Overview({revision}: {revision: number}) {
  const overview = useData<Dashboard>('/dashboard', revision);
  const platforms = useData<Platform[]>('/hotlists/platforms', revision);
  const events = useData<Page<{id: string; title: string; summary: string; last_seen_at: string}>>('/events?status=active&page_size=5', revision);
  const briefs = useData<Page<{id: string; title: string; summary: string; report_date: string; created_at: string}>>('/reports?page_size=1', revision);
  const data = overview.data;
  return <>
    <State {...overview} empty={false}/>
    {data && <><p>统计日期：{data.local_date}（上海）；今日新闻按首次采集时间计数，热榜按观察快照计数。</p>
      <div className="news-metrics">{[
        ['今日新闻', data.today_news_count], ['今日热榜快照', data.today_hot_snapshot_count],
        ['启用来源', data.enabled_source_count + ' / ' + data.source_count],
        ['待执行任务', (data.task_counts.queued || 0) + (data.task_counts.running || 0)],
      ].map(([label, value]) => <article key={label}><small>{label}</small><strong>{value}</strong></article>)}</div>
      <div className="news-columns"><section><h2>最新采集新闻</h2>
        {data.latest_items.length ? data.latest_items.map(item => <article className="news-row" key={item.id}>
          <strong>{item.title}</strong><small>{item.source_name_snapshot} · {time(item.first_seen_at)}</small>
          {item.canonical_url && <External url={item.canonical_url}/>}</article>) : <p className="news-empty">暂无新闻记录。</p>}
      </section><section><h2>最近任务</h2>
        {data.latest_tasks.length ? data.latest_tasks.map(task => <div className="news-row" key={task.id}>
          <a href={root + '?view=tasks&task=' + task.id}>{statusName[task.status] || task.status}</a>
          <small>{time(task.created_at)}</small></div>) : <p className="news-empty">暂无采集任务。</p>}
      </section></div>
      <section className="news-card"><h2>近七日采集量</h2><p>同一新闻重复出现不增加新闻数；快照数按每次榜单观察累计，不是跨平台热度总分。</p>
        <div className="news-table-wrap"><table><thead><tr><th scope="col">上海日期</th><th scope="col">新增新闻</th><th scope="col">热榜快照</th></tr></thead>
          <tbody>{data.activity_series.map(row => <tr key={row.local_date}><th scope="row">{row.local_date}</th><td>{row.news_count}</td><td>{row.snapshot_count}</td></tr>)}</tbody></table></div></section>
      <section className="news-card"><h2>新闻来源统计</h2><small>按累计新闻量列出前 50 个来源，包含已归档来源的历史记录。</small>
        {data.source_counts.length ? data.source_counts.map(source => <div className="model-row" key={source.source_id}>
          <span>{source.name} · {source.archived ? '已归档' : source.enabled ? '启用' : '停用'}</span><strong>{source.item_count} 条</strong></div>) : <p className="news-empty">尚未配置新闻来源。</p>}</section>
      <section className="news-card"><h2>任务状态</h2><div className="actions">{Object.entries(statusName).map(([key, label]) => <span key={key}>{label} {data.task_counts[key] || 0}　</span>)}</div></section>
    </>}
    <section className="news-card"><h2>平台接入状态</h2><State {...platforms} empty={!platforms.data?.length}/>
      {platforms.data && <PlatformCatalog platforms={platforms.data}/>}</section>
    <section className="news-card"><h2>近期重点事件</h2><p>按最近更新时间展示人工确认的活跃事件。</p>
      <State {...events} empty={!events.data?.items.length}/>{events.data?.items.map(event => <article className="news-row" key={event.id}><strong>{event.title}</strong><p>{event.summary}</p><small>最近观察 {time(event.last_seen_at)}</small></article>)}
      <a href={root + '?view=events'}>查看事件时间线</a></section>
    <section className="news-card"><h2>最新 AI 新闻简报</h2><State {...briefs} empty={!briefs.data?.items.length}/>
      {briefs.data?.items.map(brief => <article className="news-row" key={brief.id}><strong>{brief.title}</strong><p>{brief.summary}</p><small>上海日期 {brief.report_date} · 生成 {time(brief.created_at)}</small></article>)}
      <p><a href={root + '?view=reports'}>查看简报来源与模型记录</a> · <a href={root + '?view=topics'}>管理选题</a></p><p>模型分析需人工选择新闻、确认数据发送和费用；没有新闻或可用模型时不会生成结果。</p></section>
  </>;
}

function NewsList({revision}: {revision: number}) {
  const [selected, setSelected] = useState<Item | null>(null);
  const [selection, setSelection] = useState<Item[]>([]);
  const [related, setRelated] = useState<Item | null>(null);
  const initialSource = new URLSearchParams(location.search).get('source_id') || '';
  const [page, setPage] = useState(1), [filters, setFilters] = useState({q: '', category: '', tag: '', day: '', source_id: initialSource, favorite: ''});
  const [draft, setDraft] = useState(filters), [changed, setChanged] = useState(0);
  const [busy, setBusy] = useState(''), [error, setError] = useState('');
  const params = new URLSearchParams({page: String(page), page_size: '20'});
  for (const [key, value] of Object.entries(filters)) if (value && key !== 'day') params.set(key, value);
  for (const [key, value] of Object.entries(dateWindow(filters.day, 'seen'))) params.set(key, value);
  const rows = useData<Page<Item>>('/items?' + params, revision + changed);
  async function chooseRelated(ids: string[]) {
    setError('');
    try {setSelection(await Promise.all(ids.map(id => request<Item>('/items/' + id)))); setRelated(null);}
    catch (e) {setError(e instanceof Error ? e.message : '无法读取关联新闻。');}
  }
  async function favorite(item: Item) {
    setBusy(item.id); setError('');
    try { await request('/items/' + item.id, 'PATCH', {favorite: !item.favorite}); setChanged(x => x + 1); }
    catch (e) { setError(e instanceof Error ? e.message : '收藏操作未完成。'); }
    finally { setBusy(''); }
  }
  return <><h2>新闻资讯</h2><form onSubmit={e => {e.preventDefault(); setFilters(draft); setPage(1); setChanged(x => x + 1);}}>
    <div className="fields"><label>标题或摘要<input maxLength={300} value={draft.q} onChange={e => setDraft({...draft, q: e.target.value})}/></label>
      <label>新闻分类<input maxLength={80} value={draft.category} onChange={e => setDraft({...draft, category: e.target.value})}/></label>
      <label>新闻标签<input maxLength={80} value={draft.tag} onChange={e => setDraft({...draft, tag: e.target.value})}/></label>
      <label>首次采集日期（上海）<input type="date" value={draft.day} onChange={e => setDraft({...draft, day: e.target.value})}/></label>
      <label>收藏状态<select value={draft.favorite} onChange={e => setDraft({...draft, favorite: e.target.value})}><option value="">全部新闻</option><option value="true">仅看收藏</option></select></label>
    </div><div className="actions"><button>查询新闻</button><button type="button" onClick={() => {const cleared = {q: '', category: '', tag: '', day: '', source_id: '', favorite: ''}; setDraft(cleared); setFilters(cleared); setPage(1);}}>清除筛选</button></div></form>
    {selected && <ContentPanel key={selected.id} item={selected} close={() => setSelected(null)}/>}
    {related && <RelatedPanel key={related.id} item={related} close={() => setRelated(null)} onSelect={ids => void chooseRelated(ids)}/>}
    {!!selection.length && <SelectionTools items={selection} clear={() => setSelection([])} onChange={() => setChanged(x => x + 1)}/>}
    {error && <p role="alert">{error}</p>}<State {...rows} empty={!rows.data?.items.length}/>
    {rows.data?.items.map(item => <article className="news-row" key={item.id}>
      <label className="check"><input type="checkbox" aria-label={'选择新闻：' + item.title} checked={selection.some(i => i.id === item.id)}
        disabled={selection.length >= 20 && !selection.some(i => i.id === item.id)}
        onChange={e => setSelection(e.target.checked ? [...selection, item] : selection.filter(i => i.id !== item.id))}/>选择用于事件、分析或选题</label>
      <div className="news-row-head"><h3>{item.title}</h3><button disabled={!!busy} aria-pressed={item.favorite} onClick={() => void favorite(item)}><Bookmark size={15}/>{item.favorite ? '已收藏' : '收藏'}</button></div>
      <p>{item.summary || '暂无摘要'}</p><small>{item.source_name_snapshot} · {item.author || '作者未知'} · 分类 {item.category}</small>
      <small>发布 {time(item.published_at)} · 首次采集 {time(item.first_seen_at)} · 最近发现 {time(item.last_seen_at)}</small>
      <button onClick={() => setSelected(item)}>正文与提取</button>
      <button onClick={() => setRelated(item)}>相似新闻与标签</button>
      {item.canonical_url && <External url={item.canonical_url}/>}</article>)}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}
  </>;
}

function HotLists({revision}: {revision: number}) {
  const [page, setPage] = useState(1), [filters, setFilters] = useState({platform_key: '', q: '', day: '', list_key: ''});
  const [draft, setDraft] = useState(filters), [changed, setChanged] = useState(0);
  const platforms = useData<Platform[]>('/hotlists/platforms', revision);
  const params = new URLSearchParams({page: String(page), page_size: '30'});
  for (const [key, value] of Object.entries(filters)) if (value && key !== 'day') params.set(key, value);
  for (const [key, value] of Object.entries(dateWindow(filters.day, 'captured'))) params.set(key, value);
  const rows = useData<Page<Snapshot>>('/hot-snapshots?' + params, revision + changed);
  return <><h2>全网热榜</h2><State {...platforms} empty={!platforms.data?.length}/>{platforms.data && <PlatformCatalog platforms={platforms.data}/>}
    <form onSubmit={e => {e.preventDefault(); setFilters(draft); setPage(1); setChanged(x => x + 1);}}><div className="fields">
      <label>热榜平台<select value={draft.platform_key} onChange={e => setDraft({...draft, platform_key: e.target.value})}><option value="">全部平台</option>
        {platforms.data?.map(p => <option key={p.platform_key} value={p.platform_key}>{p.platform_name}</option>)}</select></label>
      <label>热榜关键词<input maxLength={300} value={draft.q} onChange={e => setDraft({...draft, q: e.target.value})}/></label>
      <label>采集日期（上海）<input type="date" value={draft.day} onChange={e => setDraft({...draft, day: e.target.value})}/></label>
      <label>榜单标识<input maxLength={100} value={draft.list_key} onChange={e => setDraft({...draft, list_key: e.target.value})}/></label>
    </div><button>查询热榜历史</button></form>
    <p>采集及重试请使用<a href={root + '?view=sources&kind=hotlist'}>来源管理</a>；不同平台的原生热度不合并评分。</p>
    <State {...rows} empty={!rows.data?.items.length}/>
    {rows.data?.items.map(row => <article className="news-row" key={row.id}>
      <div className="news-row-head"><h3>#{row.rank}　{row.title_snapshot}</h3><span>{row.heat_value ?? '热度未知'} {row.heat_unit || ''}</span></div>
      <small>来源 <a href={root + '?view=sources&source_id=' + row.source_id}>查看来源</a> · 榜单 {row.list_key} · {time(row.captured_at)}</small>
      <small>{row.is_new ? '较上一成功榜单新上榜' : row.previous_rank === null ? '无可比较的前期快照' : '上期排名 ' + row.previous_rank + ' · 排名变化 ' + (row.rank_change ?? '未知')}
        {' · 热度变化 ' + (row.heat_change ?? '不可比较')} · 基准时间 {time(row.comparison_captured_at)}</small>
      {row.url_snapshot && <External url={row.url_snapshot}/>}</article>)}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage} size={30}/>}
  </>;
}
function PlatformCatalog({platforms}: {platforms: Platform[]}) {
  return <div className="news-platforms">{platforms.map(p => <article key={p.platform_key}>
    <strong>{p.platform_name}</strong><span>{p.integration_status === 'integrated' ? p.available ? '已验证，可用' : '有验证记录，当前不可用' : '未接入'}</span>
  </article>)}</div>;
}
function External({url}: {url: string}) {
  return /^https?:\/\//i.test(url) ? <a href={url} target="_blank" rel="noopener noreferrer">打开原文 <ExternalLink size={14}/></a> : null;
}
