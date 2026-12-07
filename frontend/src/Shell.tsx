import {type ReactNode} from 'react';
import {ArrowUpRight, Boxes, ChevronRight, Feather, Image, LayoutDashboard, LogOut, PanelsTopLeft, Settings2, ShieldCheck, Newspaper} from 'lucide-react';

const navigation = [
  ['/admin', '管理首页', LayoutDashboard],
  ['/admin/writing', '创作工作台', Feather],
  ['/admin/images', '图片与素材中心', Image],
  ['/admin/platform', '多平台内容中心', PanelsTopLeft],
  ['/admin/operations', '审核与发布管理中心', ShieldCheck],
  ['/admin/news', '新闻情报中心', Newspaper],
  ['/admin/providers', 'AI 供应商管理', Boxes],
  ['/admin/settings', '系统设置', Settings2],
] as const;

export function Brand(){return <span className="brand"><span className="brand-mark" aria-hidden="true"><Feather size={21}/></span><span>BaoTuo <em>Media</em></span></span>;}

export default function Shell({children,username,busy,onSignOut,message}:{children:ReactNode;username:string;busy:boolean;onSignOut:()=>void;message:string}){
  const active=navigation.find(([href])=>href==='/admin'?location.pathname===href:location.pathname.startsWith(href));
  return <div className="app-shell">
    <a className="skip-link" href="#workspace-content">跳到主要内容</a>
    <aside className="app-sidebar" aria-label="工作站侧栏">
      <div className="sidebar-brand"><Brand/><span className="brand-caption">个人内容创作工作站</span></div>
      <div className="workspace-label"><span className="workspace-monogram">B</span><div><strong>我的工作空间</strong><small>个人版 · V1.0</small></div></div>
      <nav className="primary-nav" aria-label="工作站导航">
        {navigation.map(([href,label,Icon],index)=><div key={href}>{(index===0||href==='/admin/providers')&&<p className="nav-group">{index===0?'工作空间':'偏好与配置'}</p>}<a href={href} aria-current={active?.[0]===href?'page':undefined}><Icon size={18}/><span>{label}</span></a></div>)}
      </nav>
      <div className="sidebar-bottom"><div className="workspace-note"><span className="live-dot"/> 个人创作工作流<p>从灵感开始，由你完成发布。</p><a href="/admin/writing/templates">探索提示词 <ArrowUpRight size={14}/></a></div>
      <div className="account"><span className="avatar" aria-hidden="true">{username.slice(0,1).toUpperCase()}</span><div><strong>{username}</strong><small>工作站管理员</small></div><button className="icon-button" title="退出登录" aria-label="退出登录" disabled={busy} onClick={onSignOut}><LogOut size={17}/></button></div></div>
    </aside>
    <div className="app-body"><header className="app-topbar"><div className="breadcrumbs"><span>工作空间</span><ChevronRight size={14}/><strong>{active?.[1]||'内容工作台'}</strong></div><span className="topbar-label"><span className="live-dot"/>个人工作站</span></header>
      <main className="workspace-content" id="workspace-content" tabIndex={-1}>{message&&<p role="alert" className="shell-alert">{message}</p>}{children}</main>
    </div>
  </div>;
}
