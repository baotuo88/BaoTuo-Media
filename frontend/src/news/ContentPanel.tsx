import {useEffect, useRef, useState} from 'react';
import {Item, Page, message, request, time, useData} from './common';

type Content = {
  extraction_status: string; body_text: string | null; char_count: number;
  engine: string | null; engine_version: string | null; extracted_at: string | null;
  safe_error_code: string | null; retention_expires_at: string | null;
};
type Job = {
  id: string; status: string; attempts: number; safe_error_code: string | null;
  created_at: string; retention_expires_at: string;
  extraction_attempts: {engine: string; version: string; attempted_at: string;
    status: string; safe_error_code: string | null; job_attempt: number}[];
};
const status: Record<string, string> = {not_requested: '未提取', pending: '等待提取',
  available: '已取得正文', queued: '排队中', running: '提取中', success: '成功', failed: '失败', cancelled: '已取消'};

export default function ContentPanel({item, close}: {item: Item; close: () => void}) {
  const [revision, refresh] = useState(0), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [confirmed, setConfirmed] = useState(false), [basis, setBasis] = useState(''), [note, setNote] = useState('');
  const [days, setDays] = useState(7);
  const operation = useRef({body: '', id: ''});
  const content = useData<Content>('/items/' + item.id + '/content', revision);
  const jobs = useData<Page<Job>>('/content-jobs?item_id=' + item.id + '&page_size=10', revision);
  const active = jobs.data?.items.some(job => ['queued', 'running'].includes(job.status));
  useEffect(() => {
    if (!active) return;
    const timer = setTimeout(() => refresh(x => x + 1), 2500);
    return () => clearTimeout(timer);
  }, [active, revision]);

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    const body = {rights_confirmed: confirmed, rights_basis_url: basis.trim(), rights_note: note.trim(), retention_days: days};
    const identity = JSON.stringify(body);
    if (operation.current.body !== identity) operation.current = {body: identity, id: crypto.randomUUID()};
    try {
      await request('/items/' + item.id + '/extract', 'POST', {...body, request_id: operation.current.id});
      operation.current = {body: '', id: ''}; setConfirmed(false); refresh(x => x + 1);
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  async function clear() {
    setBusy(true); setError('');
    try { await request('/items/' + item.id + '/content', 'DELETE'); refresh(x => x + 1); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  return <section className="news-card" aria-label="新闻正文管理">
    <div className="news-row-head"><h2>{item.title} · 正文</h2><button onClick={close}>关闭正文</button></div>
    <p>正文仅供内部阅读。请确认原站允许采集和保存，并记录授权依据；不会绕过登录、验证码或付费限制。没有授权时请使用原文链接。</p>
    {(error || content.error || jobs.error) && <p role="alert">{error || content.error || jobs.error}</p>}
    {content.loading && <p role="status">正在读取正文状态…</p>}
    {content.data && <>
      <p>正文状态：{status[content.data.extraction_status] || content.data.extraction_status}
        {content.data.safe_error_code && ' · 原因：' + content.data.safe_error_code}</p>
      {content.data.body_text && <>
        <small>引擎 {content.data.engine} {content.data.engine_version} · {content.data.char_count} 字 · 提取 {time(content.data.extracted_at)} · 保存至 {time(content.data.retention_expires_at)}</small>
        <pre className="news-body">{content.data.body_text}</pre>
      </>}
    </>}
    <form onSubmit={e => void submit(e)}><div className="fields">
      <label>正文授权依据地址<input type="url" required maxLength={2048} value={basis} onChange={e => setBasis(e.target.value)}/></label>
      <label>授权说明<input required maxLength={500} value={note} onChange={e => setNote(e.target.value)}/></label>
      <label>保存天数（1–30）<input type="number" min={1} max={30} required value={days} onChange={e => setDays(Number(e.target.value))}/></label>
    </div><label className="news-consent"><input type="checkbox" required checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>我已确认有权采集并在上述期限内保存此新闻正文，仅用于内部阅读</label>
      <div className="actions"><button disabled={busy || active || !confirmed}>提取或重新提取正文</button>
        <button type="button" disabled={busy} onClick={() => void clear()}>清除正文并撤回授权</button></div>
    </form>
    <h3>最近正文任务</h3>
    {jobs.loading ? <p role="status">正在读取任务…</p> : jobs.data && !jobs.data.items.length ? <p>暂无正文任务。</p> : null}
    {jobs.data?.items.map(job => <div className="news-row" key={job.id}>
      <span>{status[job.status] || job.status} · 已尝试 {job.attempts} 次 · {time(job.created_at)}</span>
      {job.safe_error_code && <small>{job.safe_error_code}</small>}
      {job.extraction_attempts?.map((attempt, index) => <small key={index}>
        第 {attempt.job_attempt} 次任务 · {attempt.engine} {attempt.version} · {status[attempt.status] || attempt.status}
        {' · ' + time(attempt.attempted_at)}{attempt.safe_error_code && ' · ' + attempt.safe_error_code}
      </small>)}
    </div>)}
    <small>到期正文会停止显示并由后台清理。历史备份按备份保留策略管理。</small>
  </section>;
}
