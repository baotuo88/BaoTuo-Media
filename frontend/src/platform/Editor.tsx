import {useEffect,useRef,useState} from 'react';
import {msg,Pages,State,useRows} from '../writing/shared';
import {call,Detail,download,href,Job,labels,Pic,Profile,root} from './common';

type Preview={draft:Detail;profile:Profile;notice:string;warnings:string[]};
type Form={title:string;body:string;summary:string;tags:string;hashtags:string};
type Recovery={raw:string;draft?:{version:number;form:Form}};
function recoveryCopy(raw:string):Recovery{
 try{
  const draft=JSON.parse(raw);
  if(Number.isInteger(draft?.version)&&draft.version>0&&
     ['title','body','summary','tags','hashtags'].every(k=>typeof draft.form?.[k]==='string'))return {raw,draft};
 }catch{/* Preserve unreadable copies for download instead of overwriting them. */}
 return {raw};
}
type RecordItem={id:string;status:string;published_url:string;published_at:string;notes:string;metrics_json:{version:number}};
const form=(d:Detail):Form=>({title:d.title||'',body:d.body,summary:d.summary||'',tags:d.tags.join(', '),hashtags:(d.platform_options.hashtags||[]).join(', ')});
const tokens=(v:string)=>v.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
const clean=(rows:Pic[])=>rows.map(({asset_id,purpose,caption})=>({asset_id,purpose,caption}));
const tabs=['编辑','图片','预览与检查','修订与差异','导出与发布','平台规则'];

export default function Editor({id}:{id:string}){
 const path='drafts/'+id,[d,D]=useState<Detail>(),[f,F]=useState<Form>(),[dirty,dirtySet]=useState(false),[busy,B]=useState(false),[info,I]=useState(''),[error,E]=useState(''),[tab,T]=useState(tabs[0]);
 const [length,L]=useState('normal'),[tone,O]=useState('自然'),[j,J]=useState<Job>(),[preview,P]=useState<Preview>(),[rule,R]=useState('');
 const [recovery,setRecovery]=useState<Recovery|null>(null);
 const [pics,S]=useState<Pic[]>([]),[asset,A]=useState(''),[ap,AP]=useState(1),[hp,HP]=useState(1),[rp,RP]=useState(1),[jobPage,jobPaging]=useState(1);
 const [cropIndex,CI]=useState(0),[cw,CW]=useState(640),[ch,CH]=useState(360);
 const [url,U]=useState(''),[date,M]=useState(''),[notes,N]=useState(''),[confirmed,C]=useState(false),[versionOK,CV]=useState(false),[platformOK,CP]=useState(false),[recordID,recordSet]=useState(''),[recordStatus,recordState]=useState('published');
 const assets=useRows<{id:string;original_name:string}>('images/assets?adopted=true&page='+ap,true),history=useRows<{number:number;reason:string}>('platform/'+path+'/versions?page='+hp,true),records=useRows<RecordItem>('platform/publications?draft='+id+'&page='+rp,true),jobs=useRows<Job>('platform/jobs?draft='+id+'&page='+jobPage,true);
 const publicationKey=useRef(crypto.randomUUID()),gate=useRef(false),key='bt-platform:'+id;
 function install(next:Detail){D(next);F(form(next));dirtySet(false);S(clean(next.images));history.refresh();records.refresh();jobs.refresh()}
 async function run(fn:()=>Promise<void>){if(gate.current)return;gate.current=true;B(true);E('');try{await fn()}catch(e){E(msg(e))}finally{gate.current=false;B(false)}}
 useEffect(()=>{void run(async()=>{
  const next=await call<Detail>(path);
  try{const raw=sessionStorage.getItem(key);setRecovery(raw===null?null:recoveryCopy(raw))}
  catch{E('无法读取浏览器暂存，请检查浏览器存储权限。')}
  install(next);
 })},[id]);
 useEffect(()=>{const active=jobs.rows.find(x=>['queued','running'].includes(x.status));if(active)J(active)},[jobs.rows]);
 useEffect(()=>{if(!j||!['queued','running'].includes(j.status))return;let live=true;const timer=setTimeout(async()=>{try{const next=await call<Job>('jobs/'+j.id);if(!live)return;J(next);if(!['queued','running'].includes(next.status)){install(await call<Detail>(path));I(next.error_message||'适配任务结束')}}catch(e){if(live)E(msg(e))}},400);return()=>{live=false;clearTimeout(timer)}},[j]);
 useEffect(()=>{let live=true;if(d)call<Preview>(path+'/preview').then(v=>{if(live){P(v);R(JSON.stringify(v.profile.constraints_json,null,2))}}).catch(e=>{if(live)E(msg(e))});return()=>{live=false}},[d]);
 function change(k:keyof Form,value:string){if(!f||!d||recovery)return;const update={...f,[k]:value};F(update);dirtySet(true);I('等待自动保存');try{sessionStorage.setItem(key,JSON.stringify({version:d.adaptation_version,form:update}))}catch{E('浏览器暂存不可用，请手动保存。')}}
 async function save(){if(!d||!f||recovery)return;await run(async()=>{const next=await call<Detail>(path,'PUT',{...f,tags:tokens(f.tags),hashtags:tokens(f.hashtags),base_version:d.adaptation_version});install(next);sessionStorage.removeItem(key);I('平台稿已保存')})}
 useEffect(()=>{if(!dirty||!f||!d||recovery)return;const timer=setTimeout(()=>void save(),1000);return()=>clearTimeout(timer)},[f,dirty,recovery]);
 async function restoreCopy(){
  const saved=recovery?.draft;if(!saved)return;
  await run(async()=>{
   const next=await call<Detail>(path);
   if(next.status==='adapting'||next.source_snapshot.legacy)throw Error('当前稿件暂不能恢复编辑，请等待适配结束或选择其他稿件。');
   const question=saved.version===next.adaptation_version?'恢复未同步编辑并保存为新修订？':`服务器已更新到 v${next.adaptation_version}，本地副本来自 v${saved.version}。确认用本地副本保存为新修订？`;
   if(!confirm(question))return;
   sessionStorage.setItem(key,JSON.stringify({version:next.adaptation_version,form:saved.form}));
   install(next);F(saved.form);dirtySet(true);setRecovery(null);I('已恢复本地副本，等待保存');
  });
 }
 async function discardCopy(){
  if(!recovery||!confirm('丢弃未同步的本地副本，保留服务器稿？此操作不可撤销。'))return;
  await run(async()=>{const next=await call<Detail>(path);sessionStorage.removeItem(key);setRecovery(null);install(next);I('已保留服务器稿')});
 }
 function downloadCopy(){
  if(!recovery)return;
  const url=URL.createObjectURL(new Blob([recovery.raw],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download=`platform-draft-${id}-recovery.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
 }
 if(!d||!f)return <State loading={!error} error={error} empty={false}/>;
 const base={base_version:d.adaptation_version},locked=busy||dirty||d.status==='adapting',allowed=['approved','exported','published'].includes(d.status),file=(asset:string)=>`/api/v1/platform/${path}/images/${asset}/file`;
 const act=(suffix:string,method='POST',data:unknown=base)=>run(async()=>{install(await call<Detail>(path+suffix,method,data));I('已更新平台稿')});
 const updatePic=(idx:number,patch:Partial<Pic>)=>S(pics.map((x,i)=>idx===i?{...x,...patch}:x));
 function move(idx:number,by:number){const next=[...pics];[next[idx],next[idx+by]]=[next[idx+by],next[idx]];S(next)}
 return <><small>{preview?.profile.display_name||d.platform} · 独立平台稿 · 源 v{d.source_version??'?'} / 稿 v{d.adaptation_version}</small><h1>{d.title||'无标题平台稿'}</h1><p>{labels[d.status]}　{d.platform_options.mock?'Mock 适配':'源文快照'}　{d.platform_options.adapted_at&&new Date(d.platform_options.adapted_at).toLocaleString()}</p>
 {recovery&&<section className="recovery" aria-label="未同步的平台稿"><h2>发现未同步的平台稿</h2>
  <p>请先恢复或丢弃本地副本，再继续编辑。下载副本后仍会保留恢复选择。</p>
  {recovery.draft?<><p>本地副本 v{recovery.draft.version} · 服务器 v{d.adaptation_version}</p>
   {recovery.draft.version!==d.adaptation_version&&<p>服务器版本已变化，请先对照内容；恢复会保存为新修订。</p>}
   <details><summary>对照未同步内容与服务器稿</summary><h3>未同步内容</h3><pre>{Object.values(recovery.draft.form).join('\n\n')}</pre><h3>服务器稿</h3><pre>{Object.values(form(d)).join('\n\n')}</pre></details></>:<p>本地副本格式无法读取，请先下载备份，再决定是否丢弃。</p>}
  <button disabled={busy||!recovery.draft||d.status==='adapting'||!!d.source_snapshot.legacy} onClick={()=>void restoreCopy()}>恢复未同步编辑</button>
  <button disabled={busy} onClick={downloadCopy}>下载本地副本</button>
  <button disabled={busy} onClick={()=>void discardCopy()}>丢弃本地副本，保留服务器稿</button>
 </section>}
 <p role="status">{info}</p>{error&&<p role="alert">{error}</p>}
 <fieldset disabled={!!recovery}>
 <nav aria-label="平台稿面板">{tabs.map(t=><button key={t} disabled={t===tab||busy} onClick={()=>T(t)}>{t}</button>)}</nav>
 {tab===tabs[0]&&<><fieldset disabled={locked||!!d.source_snapshot.legacy}><div className="fields"><label>适配篇幅<select value={length} onChange={e=>L(e.target.value)}><option value="normal">标准</option><option value="short">缩写</option><option value="expanded">扩写</option></select></label><label>语气<input value={tone} maxLength={80} onChange={e=>O(e.target.value)}/></label></div><button onClick={()=>run(async()=>{const job=await call<Job>(path+'/adapt','POST',{...base,length,tone,request_id:crypto.randomUUID()});J(job);D({...d,status:'adapting'});I('已提交本地 Mock 任务')})}>提交 Mock 适配</button></fieldset>{j&&<p>Mock · {labels[j.status]} {j.error_message} {['queued','running'].includes(j.status)&&<button onClick={()=>run(async()=>{J(await call<Job>('jobs/'+j.id+'/cancel','POST'));install(await call<Detail>(path))})}>取消任务</button>}</p>}
 <fieldset disabled={busy||d.status==='adapting'||!!d.source_snapshot.legacy}><label>平台稿标题<input maxLength={500} value={f.title} onChange={e=>change('title',e.target.value)}/></label><label>平台摘要<textarea value={f.summary} maxLength={10000} onChange={e=>change('summary',e.target.value)}/></label><label>平台稿 Markdown 正文<textarea rows={16} maxLength={200000} value={f.body} onChange={e=>change('body',e.target.value)}/></label><div className="fields"><label>标签（逗号分隔）<input value={f.tags} onChange={e=>change('tags',e.target.value)}/></label><label>话题（逗号分隔）<input value={f.hashtags} onChange={e=>change('hashtags',e.target.value)}/></label></div><button disabled={!dirty} onClick={save}>保存平台稿</button>
 </fieldset>
 <details><summary>适配历史</summary><State loading={jobs.loading} empty={!jobs.rows.length} error={jobs.error}/>{jobs.rows.map(x=><p key={x.id}>{x.id} · {labels[x.status]} {x.error_message}</p>)}<Pages page={jobPage} set={jobPaging} more={jobs.more}/></details>
 <div className="actions"><button disabled={locked} onClick={()=>run(async()=>location.assign(href((await call<Detail>(path+'/copy','POST',base)).id)))}>复制为独立稿</button><button disabled={locked} onClick={()=>run(async()=>{if(confirm('删除此平台稿？已有审核或发布历史的稿件不能删除。')){await call(path+'?base_version='+d.adaptation_version,'DELETE');location.assign(root)}})}>删除平台稿</button></div></>}
 {tab===tabs[1]&&<fieldset disabled={locked}><h2>稿件图片</h2><label>已采纳素材<select value={asset} onChange={e=>A(e.target.value)}><option value="">选择图片</option>{assets.rows.map(a=><option key={a.id} value={a.id}>{a.original_name}</option>)}</select></label><State loading={assets.loading} empty={!assets.rows.length} error={assets.error}/><Pages page={ap} set={AP} more={assets.more}/><button disabled={!asset||pics.some(p=>p.asset_id===asset)} onClick={()=>S([...pics,{asset_id:asset,purpose:'body',caption:''}])}>插入图片</button>
 {pics.map((p,i)=><div key={i} className="model-row"><img className="asset-thumb" alt={p.caption||'素材'} src={'/api/v1/images/assets/'+p.asset_id+'/file?thumb=true'}/><label>用途<select value={p.purpose} onChange={e=>updatePic(i,{purpose:e.target.value})}>{['cover','body','thumbnail','social','poster','custom'].map(x=><option key={x}>{x}</option>)}</select></label><label>图片说明<input maxLength={500} value={p.caption} onChange={e=>updatePic(i,{caption:e.target.value})}/></label><button disabled={!i} title="上移" onClick={()=>move(i,-1)}>↑</button><button disabled={i===pics.length-1} title="下移" onClick={()=>move(i,1)}>↓</button><button onClick={()=>S(pics.filter((_,n)=>n!==i))}>移除引用</button></div>)}<button onClick={()=>act('/images','PUT',{...base,images:clean(pics)})}>确认图片安排</button></fieldset>}
 {tab===tabs[2]&&preview&&<><p>{preview.notice}</p><article className={'platform-preview layout-'+d.platform}><small>{preview.profile.display_name} / {preview.profile.capabilities.kind}</small><h2>{d.title}</h2><p>{d.summary}</p>{d.images.filter(x=>x.purpose==='cover').map(x=><img className="asset-full" key={x.asset_id} src={file(x.asset_id)} alt={x.caption||'封面'}/>)}{d.body.split(/\n\n/).map((s,i)=>/^## /.test(s)?<h3 key={i}>{s.slice(3)}</h3>:<p key={i}>{s}</p>)}<div className="asset-grid">{d.images.filter(x=>x.purpose!=='cover').map((x,i)=><figure key={i}><img src={file(x.asset_id)} alt={x.caption||'稿件配图'}/><figcaption>{x.caption}</figcaption></figure>)}</div><small>{d.platform_options.hashtags?.join(' ')}</small></article><h2>内部编辑建议</h2>{preview.warnings.length?preview.warnings.map(w=><p key={w}>{w}</p>):<p>未发现建议项异常</p>}<p>{preview.profile.constraints_json.cover} · 建议比例 {preview.profile.constraints_json.ratio}</p></>}
 {tab===tabs[1]&&d.images.length>0&&<details><summary>创建独立裁切图</summary><label>已保存的图片<select value={cropIndex} onChange={e=>CI(+e.target.value)}>{d.images.map((x,i)=><option key={i} value={i}>{i+1} · {x.caption||x.purpose}</option>)}</select></label><div className="fields"><label>输出宽度<input type="number" min="32" max="1600" value={cw} onChange={e=>CW(+e.target.value)}/></label><label>输出高度<input type="number" min="32" max="1600" value={ch} onChange={e=>CH(+e.target.value)}/></label></div><button disabled={locked||JSON.stringify(pics)!==JSON.stringify(clean(d.images))} onClick={()=>act('/crop','POST',{...base,position:cropIndex,width:cw,height:ch})}>确认居中裁切并用于本稿</button></details>}
 {tab===tabs[3]&&<><div className="fields"><section><h2>创建时的源文快照</h2><h3>{d.source_snapshot.title}</h3><small>SHA-256 {d.source_snapshot.hash||'旧稿未知'}</small><pre>{d.source_snapshot.body}</pre><p>{d.source_snapshot.images?.length||0} 项图片引用</p></section><section><h2>平台稿对照</h2><h3>{d.title}</h3><pre>{f.body}</pre></section></div><h2>版本历史</h2><State loading={history.loading} empty={!history.rows.length} error={history.error}/>{history.rows.map(v=><p key={v.number}>v{v.number} · {v.reason} <button disabled={locked} onClick={()=>act('/versions/'+v.number+'/restore')}>恢复为新修订</button></p>)}<Pages page={hp} set={HP} more={history.more}/></>}
 {tab===tabs[4]&&<><h2>人工审核</h2><div className="actions">{[['submit','送审',['draft','adapted','failed']],['approve','确认审核通过',['submitted','reviewing']],['return','退回编辑',['submitted','reviewing','approved','exported']]].map(([a,label,states])=><button key={String(a)} disabled={locked||!states.includes(d.status)} onClick={()=>act('/review/'+a)}>{label}</button>)}</div><fieldset disabled={!allowed||locked}><h2>导出与复制</h2><div className="actions">{['md','html','txt','zip'].map(ext=><button key={ext} onClick={()=>run(async()=>{await download(d,ext);install(await call<Detail>(path));I('已下载 '+ext.toUpperCase())})}>下载 {ext.toUpperCase()}</button>)}</div><div className="actions">{[['标题',d.title],['摘要',d.summary],['正文',d.body],['标签',[...d.tags,...d.platform_options.hashtags||[]].join(' ')]].map(([label,text])=><button key={label} onClick={()=>run(async()=>{await navigator.clipboard.writeText(text);I('已复制'+label)})}>复制{label}</button>)}</div>{d.images.map((x,i)=><p key={i}><a href={file(x.asset_id)+'?download=true'}>下载图片 {i+1}</a></p>)}
 <h2>手动发布登记</h2>{preview?.profile.publish_url?.startsWith('https://')&&<a href={preview.profile.publish_url} target="_blank" rel="noopener noreferrer">打开平台入口</a>}<label>发布状态<select value={recordStatus} onChange={e=>recordState(e.target.value)}><option value="published">已手动发布</option><option value="ready">准备发布</option><option value="failed">未发布成功</option></select></label><label>发布 URL<input type="url" value={url} onChange={e=>U(e.target.value)}/></label><label>发布时间<input type="datetime-local" value={date} onChange={e=>M(e.target.value)}/></label><label>发布备注<input value={notes} onChange={e=>N(e.target.value)}/></label><label className="check"><input type="checkbox" checked={confirmed} onChange={e=>C(e.target.checked)}/>我已在平台手动发布</label><label className="check"><input type="checkbox" checked={versionOK} onChange={e=>CV(e.target.checked)}/>确认发布修订 v{d.adaptation_version}</label><label className="check"><input type="checkbox" checked={platformOK} onChange={e=>CP(e.target.checked)}/>确认发布平台 {d.platform}</label><button disabled={recordStatus==='published'&&!(confirmed&&versionOK&&platformOK&&url&&date)} onClick={()=>run(async()=>{await call(path+'/publications'+(recordID?'/'+recordID:''),recordID?'PUT':'POST',{...base,status:recordStatus,confirmed,confirmed_platform:platformOK?d.platform:null,confirmed_version:versionOK?d.adaptation_version:null,request_id:publicationKey.current,published_url:url||null,published_at:date?new Date(date).toISOString():null,notes});C(false);CV(false);CP(false);publicationKey.current=crypto.randomUUID();recordSet('');install(await call<Detail>(path));I('已保存发布记录')})}>{recordID?'更新记录':'登记发布结果'}</button></fieldset><State loading={records.loading} error={records.error} empty={!records.rows.length}/>{records.rows.map(r=><p key={r.id}>{r.status} · v{r.metrics_json.version} · {r.published_url} {r.notes} <button disabled={r.metrics_json.version!==d.adaptation_version} onClick={()=>{recordSet(r.id);recordState(r.status);U(r.published_url||'');N(r.notes||'');M(r.published_at?new Date(new Date(r.published_at).getTime()-new Date(r.published_at).getTimezoneOffset()*60000).toISOString().slice(0,16):'');C(false)}}>编辑记录</button></p>)}<Pages page={rp} set={RP} more={records.more}/></>}
 {tab===tabs[5]&&preview&&<><h2>{preview.profile.display_name} · 内部适配规则</h2><p>编辑建议，不是平台官方限制。以平台发布页提示为准。</p><label>适配参数 JSON<textarea rows={16} value={rule} onChange={e=>R(e.target.value)}/></label><button disabled={busy} onClick={()=>run(async()=>{await call('profiles/'+d.platform+'/rules','PUT',JSON.parse(rule));install(await call<Detail>(path));I('已保存内部规则')})}>保存平台规则</button></>}
 </fieldset></>
}
