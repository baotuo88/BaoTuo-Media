import { createRoot } from 'react-dom/client';
import { useState, useEffect, useRef, type FormEvent } from 'react';
import './style.css';
import './workstation.css';
import Providers from './Providers';
import Workspace from './writing/Workspace';
import Images from './images/Images';
import Platform from './platform/Center';
import Desk from './operations/Desk';
import SystemSettings, {Setup} from './SystemSettings';
import Shell, {Brand} from './Shell';
import Dashboard from './Dashboard';
import NewsCenter from './news/NewsCenter';
import {ArrowRight, Feather} from 'lucide-react';

type Admin = { id: string; username: string };
const connectionError = '无法连接工作站，请稍后重试。';
const auth = (path: string, options?: RequestInit) => fetch(`/api/v1/auth/${path}`, {
  credentials: 'same-origin', cache: 'no-store', ...options,
});

function Workstation() {
  const [admin, setAdmin] = useState<Admin | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [setup, setSetup] = useState(false);
  const generation = useRef(0);

  function show(user: Admin | null) {
    setAdmin(user);
    setReady(true);
    const path = user ? (/^\/admin\/(writing|images|platform|operations|news)(?:\/|$)/.test(location.pathname) || ['/admin/providers','/admin/settings'].includes(location.pathname) ? location.pathname : '/admin') : '/login';
    if (location.pathname !== path) history.replaceState(null, '', path);
  }

  async function restore() {
    const current = ++generation.current;
    try {
      const r = await auth('me');
      const user = r.ok ? (await r.json()).data : null;
      if (current !== generation.current) return;
      if(r.status===401){
        // Only an explicit 401 invalidates the current session. Clear the UI
        // before checking setup, which can independently fail or be delayed.
        setSetup(false);
        show(null);
        const initial=await fetch('/api/v1/system/setup',{cache:'no-store'});
        if(!initial.ok)throw Error();
        const required=(await initial.json()).data.required;
        if(current!==generation.current)return;
        setSetup(required);
        if(required){setReady(true);history.replaceState(null,'','/setup');return;}
      }else if(r.ok){setSetup(false);}
      if (current !== generation.current) return;
      if (r.ok || r.status === 401) {
        show(user);
        setMessage(previous => previous === connectionError ? '' : previous);
      }
      else throw Error();
    } catch {
      // Preserve the mounted editor/forms on transient connectivity failures.
      // Protected server endpoints still enforce authentication on every call.
      if (current === generation.current) { setReady(true); setMessage(connectionError); }
    }
  }

  useEffect(() => {
    void restore();
    const refresh = () => { if (document.visibilityState === 'visible') void restore(); };
    document.addEventListener('visibilitychange', refresh);
    const timer = setInterval(refresh, 60_000);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', refresh); };
  }, []);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    setBusy(true); setMessage(''); ++generation.current;
    try {
      const r = await auth('login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-BT-Login': '1' },
        body: JSON.stringify({ username: data.get('username'), password: data.get('password') }) });
      if (r.ok) { form.reset(); ++generation.current; show((await r.json()).data); }
      else if (r.status === 429) setMessage(`尝试次数过多，请在 ${Math.max(1, Math.ceil(Number(r.headers.get('Retry-After') || 900) / 60))} 分钟后重试。`);
      else if (r.status === 401) setMessage('账号或密码不正确。');
      else setMessage('登录请求未完成，请检查工作站地址后重试。');
    } catch { setMessage('无法连接工作站，请稍后重试。'); }
    finally { setBusy(false); }
  }

  async function signOut() {
    setBusy(true); setMessage(''); ++generation.current;
    try {
      const c = await auth('csrf');
      if (c.status === 401) { show(null); return; }
      if (!c.ok) throw Error();
      const r = await auth('logout', { method: 'POST', headers: { 'X-CSRF-Token': (await c.json()).data.token } });
      if (!r.ok && r.status !== 401) throw Error();
      ++generation.current; show(null);
    } catch { setMessage('未能确认退出，请重试。'); }
    finally { setBusy(false); }
  }

  if (setup) return <Setup complete={()=>{setSetup(false);show(null);setMessage('管理员已创建，请登录。');}}/>;
  if(admin){
    const path=location.pathname;
    const content=path==='/admin/settings'?<SystemSettings/>:path.startsWith('/admin/writing')?<Workspace/>:path.startsWith('/admin/images')?<Images/>:path==='/admin/platform'?<Platform/>:path==='/admin/operations'?<Desk/>:path.startsWith('/admin/news')?<NewsCenter/>:path==='/admin/providers'?<Providers/>:<Dashboard/>;
    return <Shell username={admin.username} busy={busy} onSignOut={()=>void signOut()} message={message}>{content}</Shell>;
  }
  return <div className="auth-layout"><section className="auth-story"><Brand/><div><span className="eyebrow">A SPACE FOR YOUR NEXT STORY</span><h2>每一个好想法，<br/>都值得被认真写下。</h2><p>从灵感、写作到多平台表达，<br/>让创作回到一件简单的事。</p><Feather size={110} strokeWidth={.7} className="auth-feather"/></div><small>BaoTuo Media · 个人内容创作工作站</small></section><main className="auth-card">
    <span className="eyebrow">WELCOME BACK</span><h1>{!ready ? '正在连接' : '管理员登录'}</h1><p className="muted">回到你的工作空间，继续下一篇创作。</p>
    {ready && <form onSubmit={submit}>
      <label>管理员账号<input name="username" autoComplete="username" maxLength={80} required /></label>
      <label>密码<input name="password" type="password" autoComplete="current-password" maxLength={128} required /></label>
      <button disabled={busy}>{busy ? '登录中…' : '登录'}<ArrowRight size={17}/></button></form>}
    <p role="alert">{message}</p><small className="auth-footnote">个人工作站 · 仅限管理员访问</small></main></div>;
}

createRoot(document.getElementById('root')!).render(<Workstation />);
