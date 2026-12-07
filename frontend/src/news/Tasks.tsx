import {useRef, useState} from 'react';
import {Log, Page, Pager, State, Task, message, request, root, statusName, time, useData} from './common';

export default function Tasks({revision}: {revision: number}) {
  const [page, setPage] = useState(1), [status, setStatus] = useState(''), [changed, setChanged] = useState(0);
  const [selected, select] = useState(new URLSearchParams(location.search).get('task') || '');
  const [logPage, setLogPage] = useState(1), [busy, setBusy] = useState(''), [error, setError] = useState('');
  const requests = useRef(new Map<string, string>());
  const rows = useData<Page<Task>>('/tasks?page=' + page + '&page_size=20' + (status ? '&status=' + status : ''), revision + changed);
  async function retry(task: Task) {
    if (busy) return;
    setBusy(task.id); setError('');
    const id = requests.current.get(task.id) || crypto.randomUUID();
    requests.current.set(task.id, id);
    try {await request('/tasks/' + task.id + '/retry', 'POST', {request_id: id}); requests.current.delete(task.id); setChanged(x => x + 1);}
    catch (e) {setError(message(e));} finally {setBusy('');}
  }
  return <><h2>采集任务</h2><label>任务状态<select value={status} onChange={e => {setStatus(e.target.value); setPage(1);}}>
    <option value="">全部状态</option>{Object.entries(statusName).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></label>
    <p>验证任务只验证来源，不写入新闻；中断的验证请返回来源管理重新验证。</p>
    {error && <p role="alert">{error}</p>}<State {...rows} empty={!rows.data?.items.length}/>
    {rows.data?.items.map(task => <article className="news-source" key={task.id}>
      <div className="model-row"><h3>{task.trigger === 'system' ? '来源验证' : '新闻采集'} · {statusName[task.status] || task.status}</h3>
        <a href={root + '?view=sources&source_id=' + task.source_id}>查看来源及日志</a></div>
      <small>任务编号 {task.id} · 触发方式 {task.trigger} · 尝试 {task.attempt}</small>
      <small>开始 {time(task.started_at)} · 完成 {time(task.finished_at)} · 下次重试 {time(task.next_retry_at)}</small>
      <small>观察 {task.items_seen} 条 · 新增 {task.items_created} 条 · {task.safe_error_code || '无错误码'}</small>
      <div className="actions"><button onClick={() => {select(task.id); setLogPage(1);}}>查看任务详情</button>
        {task.trigger !== 'system' && ['failed', 'partial', 'unknown'].includes(task.status) &&
          <button disabled={!!busy} onClick={() => void retry(task)}>{busy === task.id ? '提交中…' : '重试采集'}</button>}</div>
    </article>)}
    {rows.data && <Pager page={page} total={rows.data.total} set={setPage}/>}
    {selected && <Details id={selected} page={logPage} setPage={setLogPage} revision={revision + changed}/>}
  </>;
}

function Details({id, page, setPage, revision}: {id: string; page: number; setPage: (n: number) => void; revision: number}) {
  const task = useData<Task>('/tasks/' + id, revision);
  const logs = useData<Page<Log>>('/tasks/' + id + '/logs?page=' + page + '&page_size=20', revision);
  return <section className="news-card" aria-label="新闻任务详情"><h2>任务详情</h2><State {...task} empty={false}/>
    {task.data && <><p>{id} · {statusName[task.data.status]} · {task.data.safe_error_code || '无错误码'}</p>
      <p>观察 {task.data.items_seen} · 新增 {task.data.items_created} · 完成 {time(task.data.finished_at)}</p></>}
    <State {...logs} empty={!logs.data?.items.length}/>{logs.data?.items.map(log => <div key={log.id} className="news-log">
      <strong>{log.level} · {log.phase} · {log.safe_error_code || '—'}</strong><span>{log.safe_message}</span>
      <small>{time(log.occurred_at)} · HTTP {log.http_status ?? '未知'} · {log.elapsed_ms ?? '未知'} ms</small></div>)}
    {logs.data && <Pager page={page} total={logs.data.total} set={setPage}/>}</section>;
}
