import {lazy,Suspense,memo,useDeferredValue,useEffect,useRef,useState} from 'react';
import Markdown from 'react-markdown';
import gfm from 'remark-gfm';
import {Download,Eye,Save,Undo2} from 'lucide-react';
import {api,msg,Pages,useRows,State,type Draft} from './shared';
import Generator from './Generator';
import Picker from '../images/Picker';
import RecoveryPanel,{recoveryCopy,type Recovery} from './Recovery';
import type {MergeFields} from './VersionCompare';
import {DocumentSources} from '../news/Intelligence';
const Illustrations=lazy(()=>import('../images/Illustrations'));
const VersionCompare=lazy(()=>import('./VersionCompare'));
type Historical={title:string;body_markdown:string;version_no:number};
const Preview=memo(({text}:{text:string})=><article className="preview"><Markdown remarkPlugins={[gfm]} skipHtml components={{img:({alt,src})=>typeof src==='string'&&/^\/api\/v1\/images\/assets\/[0-9a-f-]{36}\/file$/.test(src)?<img className="asset-full" src={src} alt={alt}/>:<em>{alt||'图片'}</em>}}>{text}</Markdown></article>);

export default function Editor({id}:{id:string}){
 const [doc,show]=useState<Draft|null>(null),[note,say]=useState('读取中…'),[err,fail]=useState(''),[local,setLocal]=useState<Recovery|null>(null),[preview,toggle]=useState(false),[dirty,setDirty]=useState(false),[page,paginate]=useState(1),[selected,select]=useState(''),[historical,history]=useState<Historical|null>(null);
 const [saving,setSaving]=useState(false),[restoring,setRestoring]=useState(false),[compare,setCompare]=useState(false),[mediaBusy,setMediaBusy]=useState(false);
 const current=useRef<Draft|null>(null),busy=useRef(false),recovery=useRef<Recovery|null>(null),timer=useRef<ReturnType<typeof setTimeout>|undefined>(undefined),area=useRef<HTMLTextAreaElement>(null),slice=useRef<[number,number,string]>([0,0,'']),submitted=useRef<[number,number,string]>([0,0,'']),historyRequest=useRef(0);
 const hk='bt-writing:'+id,versions=useRows<{version_no:number;title:string;change_note:string}>('documents/'+id+'/versions?page='+page);
 const deferred=useDeferredValue(doc?.body_markdown||'');
 function lockCopy(value:Recovery|null){recovery.current=value;setLocal(value)}
 useEffect(()=>{let live=true;api<Draft>('documents/'+id).then(r=>{if(!live)return;current.current=r.data;show(r.data);say('已保存');try{const raw=localStorage.getItem(hk);if(raw!==null)lockCopy(recoveryCopy(raw,id));}catch{lockCopy({raw:null});fail('本地恢复副本不可用。');}}).catch(e=>fail(msg(e)));return()=>{live=false;clearTimeout(timer.current);};},[id,hk]);
 useEffect(()=>{const guard=(e:BeforeUnloadEvent)=>{if(dirty||local)e.preventDefault();};window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard);},[dirty,local]);
 function backup(d:Draft){try{localStorage.setItem(hk,JSON.stringify(d));return true;}catch{fail('浏览器存储空间不足，请立即手动保存或导出。');return false;}}
 function edit(p:Partial<Draft>){if(!current.current||recovery.current||restoring||mediaBusy)return;const d={...current.current,...p};current.current=d;show(d);setDirty(true);say('待保存');clearTimeout(timer.current);backup(d);timer.current=setTimeout(()=>void persist(),1100);}
 async function persist(){
  const d=current.current;if(!d||busy.current||recovery.current||mediaBusy)return;
  clearTimeout(timer.current);busy.current=true;setSaving(true);say('保存中…');
  try{
   const {data}=await api<Draft>('documents/'+id,'PUT',{base_version:d.current_version,title:d.title,body_markdown:d.body_markdown,summary:d.summary||'',tags:d.tags,status:d.status});const latest=current.current;
   if(latest===d){current.current=data;show(data);localStorage.removeItem(hk);setDirty(false);say('已保存');}
   else{const next={...latest!,current_version:data.current_version};current.current=next;show(next);backup(next);timer.current=setTimeout(()=>void persist(),1100);}
   fail('');versions.refresh();
  }catch(e){clearTimeout(timer.current);fail(msg(e));say('未同步，请重试或刷新后恢复本地稿');backup(current.current!);}
  finally{busy.current=false;setSaving(false);}
 }
 function install(d:Draft){current.current=d;show(d);setDirty(false);versions.refresh();history(null);setCompare(false);select('');slice.current=[0,0,''];}
 async function recover(discard=false){
  const copy=recovery.current;if(busy.current||!copy||(!discard&&!copy.draft))return;
  clearTimeout(timer.current);busy.current=true;setRestoring(true);
  try{
   const {data}=await api<Draft>('documents/'+id);
   if(!discard&&data.current_version!==current.current?.current_version){install(data);say('服务器又有更新，请重新对照后再次恢复本地稿');return;}
   if(!confirm(discard?'丢弃本地副本，保留服务器稿？请先下载需要保留的内容。':'以本地稿作为当前编辑内容并保存新版本？未同步副本不会自动与服务器稿合并。'))return;
   if(discard){localStorage.removeItem(hk);lockCopy(null);install(data);say('已保留服务器稿');fail('');}
   else{const next={...copy.draft!,current_version:data.current_version};if(!backup(next))return;install(data);lockCopy(null);current.current=next;show(next);setDirty(true);say('待保存');fail('');timer.current=setTimeout(()=>void persist(),1100);}
  }catch(e){fail(msg(e));}finally{busy.current=false;setRestoring(false);}
 }
 async function openRecovery(){if(busy.current||!current.current)return;clearTimeout(timer.current);const d=current.current;if(!backup(d))return;lockCopy(recoveryCopy(JSON.stringify(d),id));busy.current=true;setRestoring(true);try{const {data}=await api<Draft>('documents/'+id);install(data);say('请对照并处理未同步副本');}catch(e){fail(msg(e));}finally{busy.current=false;setRestoring(false);}}
 async function readHistory(n:number){const request=++historyRequest.current;setCompare(false);history(null);try{const {data}=await api<Historical>('documents/'+id+'/versions/'+n);if(request===historyRequest.current)history(data);}catch(e){if(request===historyRequest.current)fail(msg(e));}}
 async function restoreHistory(){if(!historical||busy.current||dirty||recovery.current||mediaBusy)return;if(!confirm('从此版本恢复草稿？'))return;clearTimeout(timer.current);busy.current=true;setRestoring(true);try{const r=await api<Draft>('documents/'+id+'/versions/'+historical.version_no+'/restore','POST',{base_version:current.current!.current_version});install(r.data);say('已恢复');fail('');}catch(e){fail(msg(e));}finally{busy.current=false;setRestoring(false);}}
 function merge(next:MergeFields,base:Draft){if(busy.current||dirty||recovery.current||mediaBusy||current.current!==base){fail('编辑内容已变化，请重新对照版本。');return;}if(!backup({...base,...next}))return;edit(next);history(null);setCompare(false);}
 function capture(){if(!area.current||!doc)return;const {selectionStart:a,selectionEnd:b}=area.current;const text=doc.body_markdown.slice(a,b);slice.current=[a,b,text];select(text);}
 function exportMarkdown(){const d=current.current;if(!d)return;const url=URL.createObjectURL(new Blob(['# '+d.title+'\n\n'+d.body_markdown],{type:'text/markdown;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=(d.title.replace(/[<>:"/\|?*\u0000-\u001f]/g,'_').slice(0,80)||'文章')+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 function apply(value:string,task:string){const d=current.current!;if(task==='summary'){if(!d.summary||confirm('替换当前摘要？'))edit({summary:value});return;}
  if(['long','short','outline'].includes(task)){if(d.body_markdown&&!confirm('用生成结果替换当前正文？已保存的内容可在历史版本中查看。'))return;edit({body_markdown:value});return;}
  const [a,b,text]=submitted.current;if(text&&['rewrite','expand','shorten','polish','correct','tone'].includes(task)){if(d.body_markdown.slice(a,b)!==text){fail('选区已更改，请重新选择并生成。');return;}if(!confirm('以建议替换所选文字？'))return;edit({body_markdown:d.body_markdown.slice(0,a)+value+d.body_markdown.slice(b)});select('');slice.current=[0,0,''];}
  else edit({body_markdown:[d.body_markdown,value].filter(Boolean).join('\n\n')});}
 if(!doc)return <p role={err?'alert':'status'}>{err||note}</p>;
 const locked=dirty||!!local||mediaBusy||saving||restoring;
 return <><div className="actions"><strong>v{doc.current_version}</strong><small>{note} · {deferred.replace(/\s/g,'').length} 字</small><button disabled={!!local||mediaBusy||saving||restoring} onClick={()=>void persist()}><Save size={16}/> 保存</button><button onClick={()=>toggle(!preview)}><Eye size={16}/> {preview?'返回编辑':'Markdown 预览'}</button></div><p role="alert">{err}</p>
  {!local&&dirty&&note.startsWith('未同步')&&<button disabled={saving||mediaBusy||restoring} onClick={()=>void openRecovery()}>保留本地副本并读取服务器稿对照</button>}
  {local&&<RecoveryPanel value={local} doc={doc} busy={restoring||saving} onRestore={()=>void recover()} onDiscard={()=>void recover(true)}/>}
  <fieldset disabled={!!local||mediaBusy||restoring}><label>文章标题<input aria-label="文章标题" value={doc.title} maxLength={300} onChange={e=>edit({title:e.target.value})}/></label>{preview?<Preview text={deferred}/>:<label>Markdown 正文<textarea aria-label="Markdown 正文" ref={area} rows={18} maxLength={200000} value={doc.body_markdown} onChange={e=>edit({body_markdown:e.target.value})} onSelect={capture}/></label>}
   <label>摘要<textarea value={doc.summary||''} onChange={e=>edit({summary:e.target.value})}/></label><div className="fields"><label>标签（逗号分隔）<input defaultValue={doc.tags.join(', ')} key={doc.id+':'+doc.tags.join(',')} onBlur={e=>{const tags=e.target.value.split(/[,，]/).map(x=>x.trim()).filter(Boolean);if(tags.join()!==doc.tags.join())edit({tags});}}/></label><label>草稿状态<select value={doc.status} onChange={e=>edit({status:e.target.value})}><option value="draft">草稿</option><option value="review">待审核</option><option value="archived">归档</option></select></label></div>
  </fieldset>
  <DocumentSources documentId={id}/>
  <Suspense fallback={<p role="status">正在读取配图规划…</p>}><Illustrations key={id} doc={doc} disabled={locked}/></Suspense>
  <Picker doc={doc} disabled={locked} caret={()=>area.current?.selectionStart} onBusy={setMediaBusy} onSaved={d=>{current.current=d;show(d);versions.refresh();say('配图已保存');}}/>
  <div className="actions"><button onClick={exportMarkdown} disabled={!!local}><Download size={16}/> 导出 Markdown</button><small>导出当前编辑内容；素材图片仍引用工作站地址。</small></div>
  {!local&&!mediaBusy&&!restoring&&<details><summary>AI 编辑与创作{selected?' · 已选中文字':''}</summary><p>先生成大纲，再选择「以此大纲准备正文」，生成后采纳、修改并导出。</p><Generator modes={['outline','long','short','plan','continue','section','rewrite','expand','shorten','polish','correct','tone','summary','lead','seo','check']} source={selected||doc.body_markdown} theme={doc.title} docId={id} onBegin={()=>{submitted.current=[...slice.current];}} onApply={apply}/></details>}
  <h2>历史版本</h2><State {...versions} empty={!versions.rows.length}/>{versions.rows.map(v=><button key={v.version_no} onClick={()=>void readHistory(v.version_no)}>v{v.version_no} · {v.change_note}</button>)}<Pages page={page} set={paginate} more={versions.more}/>
  {historical&&<section aria-label="选中的历史版本"><h3>{historical.title} · v{historical.version_no}</h3><details><summary>查看历史正文全文</summary><pre>{historical.body_markdown}</pre></details><div className="actions"><button disabled={locked} onClick={()=>setCompare(true)}>与当前版本对照并选择恢复</button><button disabled={locked} onClick={()=>void restoreHistory()}><Undo2 size={16}/> 恢复此版本</button></div>{compare&&<Suspense fallback={<p>正在读取版本对照…</p>}><VersionCompare key={historical.version_no+':'+doc.current_version} doc={doc} version={historical.version_no} disabled={locked} onApply={merge}/></Suspense>}</section>}
 </>;
}
