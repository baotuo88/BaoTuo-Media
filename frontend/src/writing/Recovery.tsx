import type {Draft} from './shared';

export type Recovery={raw:string|null;draft?:Draft};
export function recoveryCopy(raw:string,id:string):Recovery{
 try{
  const d=JSON.parse(raw);
  if(d?.id===id&&Number.isInteger(d.current_version)&&d.current_version>0&&
   typeof d.title==='string'&&d.title.trim().length>0&&d.title.length<=300&&
   typeof d.body_markdown==='string'&&d.body_markdown.length<=200000&&
   (d.summary===null||typeof d.summary==='string'&&d.summary.length<=10000)&&
   Array.isArray(d.tags)&&d.tags.length<=30&&d.tags.every((t:unknown)=>typeof t==='string'&&t.trim().length>0&&t.length<=80)&&
   ['draft','review','archived'].includes(d.status))return {raw,draft:d};
 }catch{/* Keep unreadable bytes for explicit recovery/download, never overwrite. */}
 return {raw};
}

export default function RecoveryPanel({value,doc,busy,onRestore,onDiscard}:{value:Recovery;doc:Draft;busy:boolean;onRestore:()=>void;onDiscard:()=>void}){
 function download(){if(value.raw===null)return;const url=URL.createObjectURL(new Blob([value.raw],{type:'application/json;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='writing-'+doc.id+'-recovery.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1500)}
 return <section className="recovery" aria-label="未同步的文章稿"><h2>发现未同步的本地稿</h2><p>先恢复或明确丢弃副本，再继续编辑。下载不会删除副本；不会自动覆盖服务器稿。</p>
  {value.draft?<><p>本地副本原版本 v{value.draft.current_version} · 服务器 v{doc.current_version}</p>{value.draft.current_version!==doc.current_version&&<p>服务器版本已变化，请先对照；恢复将以本地副本保存新版本，而不是自动合并。</p>}<details><summary>对照本地正文与服务器稿</summary><div className="diff-pair"><div><h3>本地：{value.draft.title}</h3><pre>{value.draft.body_markdown}</pre><p>摘要：{value.draft.summary||'（空）'}</p><p>标签：{value.draft.tags.join('，')}</p><p>状态：{value.draft.status}</p></div><div><h3>服务器：{doc.title}</h3><pre>{doc.body_markdown}</pre><p>摘要：{doc.summary||'（空）'}</p><p>标签：{doc.tags.join('，')}</p><p>状态：{doc.status}</p></div></div></details></>:<p role="alert">本地副本损坏、格式不兼容或无法读取。编辑已锁定；可读取的原始内容仍保留，请先下载核对，不会用空白稿替代它。</p>}
  <div className="actions"><button disabled={value.raw===null} onClick={download}>下载本地恢复副本</button><button disabled={busy||!value.draft} onClick={onRestore}>恢复本地稿</button><button disabled={busy} onClick={onDiscard}>保留服务器稿</button></div>
 </section>;
}
