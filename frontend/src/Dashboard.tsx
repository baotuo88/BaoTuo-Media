import {useState} from 'react';
import {ArrowRight, ArrowUpRight, CheckCheck, FileText, Image, Lightbulb, LoaderCircle, Newspaper, PenLine, Plus, Search, Sparkles} from 'lucide-react';
import {api, type Draft, editor, msg, useRows} from './writing/shared';
import {href, type Item, labels} from './platform/common';

const shortcuts=[
  {href:'/admin/writing/ideas',title:'寻找下一个好选题',text:'从一个想法，延展内容方向',icon:Lightbulb,color:'amber'},
  {href:'/admin/images',title:'让内容更有画面感',text:'上传配图，整理你的素材',icon:Image,color:'blue'},
  {href:'/admin/platform',title:'一份内容，多种表达',text:'为不同平台建立独立稿件',icon:CheckCheck,color:'green'},
  {href:'/admin/news?view=hot',title:'查看新闻热点',text:'进入热榜与新闻情报中心',icon:Newspaper,color:'violet'},
];
const draftLabels:Record<string,string>={draft:'草稿',review:'待审核',archived:'已归档',published:'已发布',ready:'待使用'};

export default function Dashboard(){
  const documents=useRows<Draft>('documents?page=1');
  const platforms=useRows<Item>('platform/drafts?page=1',true);
  const [query,setQuery]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const recent=documents.rows.slice(0,6);
  const filtered=recent.filter(d=>(d.title||'').toLocaleLowerCase().includes(query.toLocaleLowerCase()));
  async function create(){setBusy(true);setError('');try{const result=await api<Draft>('documents','POST',{});location.assign(editor(result.data.id));}catch(e){setError(msg(e));setBusy(false);}}
  return <div className="dashboard">
    <div className="dashboard-heading"><div><p className="eyebrow">YOUR CREATIVE SPACE</p><h1>让好内容，从这里发生。</h1><p className="muted">整理灵感、打磨文章，把每一次创作向前推进。</p></div><button className="primary-action" disabled={busy} onClick={()=>void create()}>{busy?<LoaderCircle size={17} className="spin"/>:<Plus size={18}/>} {busy?'正在创建…':'新建文章'}</button></div>
    {error&&<p role="alert">{error}</p>}
    <section className="creative-banner" aria-label="创作起点"><div><span className="banner-kicker"><Sparkles size={15}/> 给灵感一个开始</span><h2>从一句想法，<br/>到一篇值得分享的内容。</h2><p>选题、写作、配图、适配，在一个工作空间里完成。</p><a className="banner-link" href="/admin/writing/plan">开始内容策划 <ArrowRight size={16}/></a></div><div className="editorial-art" aria-hidden="true"><div className="paper paper-back"/><div className="paper paper-front"><span className="paper-overline">THE NEXT STORY</span><div className="paper-title">好内容，<br/>自有回响。</div><div className="paper-line"/><div className="paper-line short"/><div className="paper-stamp"><PenLine size={24}/></div></div><span className="art-label"><span/> 灵感正在发生</span></div></section>
    <section className="shortcut-grid" aria-label="快捷创作">{shortcuts.map(({href,title,text,icon:Icon,color})=><a className="shortcut" key={href} href={href}><span className={'shortcut-icon '+color}><Icon size={21}/></span><span><strong>{title}</strong><small>{text}</small></span><ArrowUpRight size={17}/></a>)}</section>
    <div className="dashboard-columns"><section className="surface recent-documents" aria-labelledby="recent-title"><div className="surface-heading"><div><h2 id="recent-title">继续你的创作</h2><p>最近文章，随时接着写。</p></div><a href="/admin/writing">全部文章 <ArrowRight size={14}/></a></div>
      <label className="document-search"><Search size={17}/><input aria-label="搜索最近文章" placeholder="搜索最近文章…" value={query} onChange={e=>setQuery(e.target.value)}/><span>标题</span></label>
      {documents.error?<div className="dashboard-empty"><p role="alert">{documents.error}</p><button className="secondary" onClick={documents.refresh}>重新读取文章</button></div>:documents.loading?<p role="status" className="dashboard-empty">正在读取文章…</p>:!recent.length?<div className="dashboard-empty"><span className="empty-icon"><PenLine size={27}/></span><h3>你的第一篇内容，值得期待</h3><p>新建一篇文章，或先从选题中寻找灵感。</p><button className="secondary" disabled={busy} onClick={()=>void create()}>写下第一篇文章 <ArrowRight size={15}/></button></div>:!filtered.length?<p className="dashboard-empty">最近文章中没有匹配的标题。</p>:<div className="document-list"><div className="list-labels"><span>文章</span><span>当前状态</span></div>{filtered.map(d=><a href={editor(d.id)} className="document-row" key={d.id}><span className="document-icon"><FileText size={19}/></span><span className="document-title"><strong>{d.title||'未命名文章'}</strong><small>{d.tags?.slice(0,2).join(' · ')||'未添加标签'}<span>修订 v{d.current_version}</span></small></span><span className="status-pill">{draftLabels[d.status]||d.status}</span><ArrowUpRight size={15}/></a>)}</div>}
      <div className="surface-footer"><FileText size={14}/><span>每一次修改，都是内容的一次成长。</span></div>
    </section><aside className="dashboard-rail"><section className="surface workflow"><span className="eyebrow">MAKE IT HAPPEN</span><h2>把创作变成作品</h2><p className="muted">从想法到发布，按自己的节奏。</p><ol>{[['寻找方向','收集选题，梳理内容大纲','/admin/writing/ideas'],['打磨内容','完善正文，挑选合适配图','/admin/writing'],['准备发布','适配平台，审核后手动发布','/admin/operations']].map(([title,text,url],i)=><li key={title}><span className="step-number">0{i+1}</span><a href={url}><strong>{title}</strong><small>{text}</small></a><ArrowUpRight size={14}/></li>)}</ol><p className="workflow-note"><Sparkles size={15}/> 文字创作已接入真实 AI</p></section>
    <section className="surface platform-recent"><div className="surface-heading"><h2>平台稿动态</h2><a href="/admin/platform" aria-label="查看全部平台稿"><ArrowUpRight size={17}/></a></div>{platforms.error?<><p role="alert">{platforms.error}</p><button className="secondary" onClick={platforms.refresh}>重新读取平台稿</button></>:platforms.loading?<p role="status">正在读取平台稿…</p>:platforms.rows.length?platforms.rows.slice(0,3).map(d=><a key={d.id} href={href(d.id)} className="platform-row"><span className="platform-dot"/><span><strong>{d.title||'未命名平台稿'}</strong><small>{d.platform} · {labels[d.status]||d.status}</small></span><ArrowUpRight size={14}/></a>):<p className="muted">文章准备好后，为不同平台创建独立稿件。<a className="text-link" href="/admin/platform">创建平台稿 <ArrowRight size={14}/></a></p>}</section></aside></div>
    <footer className="dashboard-footer"><span>BaoTuo Media · 为持续创作而设计</span><span>内容由你掌握，发布由你决定。</span></footer>
  </div>;
}
