import {useEffect,useState} from 'react';
import {api,msg,type Draft} from './shared';

type Meta={version:number;title:string;summary:string;tags:string[];status:string};
type Block={id:number;kind:'equal'|'replace'|'insert'|'delete';before_line:number;after_line:number;before:string;after:string};
type Comparison={before:Meta;after:Meta;detailed:boolean;blocks:Block[]};
export type MergeFields=Pick<Draft,'title'|'summary'|'tags'|'body_markdown'>;
const labels={replace:'正文修改',insert:'当前稿新增',delete:'当前稿删除',equal:'内容相同'};

export default function VersionCompare({doc,version,disabled,onApply}:{doc:Draft;version:number;disabled:boolean;onApply:(next:MergeFields,base:Draft)=>void}){
 const [value,V]=useState<Comparison|null>(null),[error,E]=useState(''),[selected,S]=useState<number[]>([]),[fields,F]=useState<string[]>([]),[preview,P]=useState(false);
 useEffect(()=>{let live=true;V(null);E('');S([]);F([]);P(false);
  api<Comparison>('documents/'+doc.id+'/versions/'+version+'/compare?against='+doc.current_version).then(r=>{if(live)V(r.data)}).catch(e=>{if(live)E(msg(e))});
  return()=>{live=false};
 },[doc.id,doc.current_version,version]);
 if(!value)return <p role={error?'alert':'status'}>{error||'正在读取版本差异…'}</p>;
 const baseMatches=value.after.version===doc.current_version&&value.blocks.map(b=>b.after).join('')===doc.body_markdown&&value.after.title===doc.title&&value.after.summary===(doc.summary||'')&&JSON.stringify(value.after.tags)===JSON.stringify(doc.tags);
 const locked=disabled||!baseMatches;
 const changes=value.blocks.filter(b=>b.kind!=='equal');
 const next:MergeFields={title:fields.includes('title')?value.before.title:doc.title,summary:fields.includes('summary')?value.before.summary:doc.summary,tags:fields.includes('tags')?value.before.tags:doc.tags,body_markdown:value.blocks.map(b=>selected.includes(b.id)?b.before:b.after).join('')};
 const count=selected.length+fields.length;
 function choose(id:number){S(old=>old.includes(id)?old.filter(x=>x!==id):[...old,id]);P(false)}
 function chooseField(key:string){F(old=>old.includes(key)?old.filter(x=>x!==key):[...old,key]);P(false)}
 return <section aria-label="文章版本对照" className="version-compare">
  <h3>历史 v{value.before.version} 与当前 v{value.after.version} 对照</h3>
  <p>仅比较已保存内容，不调用 AI。勾选的改动恢复为左侧历史内容，未勾选的保留右侧当前内容；文章状态、封面和既有图片关联不自动恢复。</p>
  {locked&&<p role="status">请先保存当前编辑或处理未同步副本，再应用历史内容。</p>}
  {!value.detailed&&<p>文章较长，已改为整块对照以避免页面卡顿；文字没有截断，请仔细核对整个改动块。</p>}
  <fieldset disabled={locked}>
   {(['title','summary','tags'] as const).map(key=>{const title={title:'标题',summary:'摘要',tags:'标签'}[key];const left=key==='tags'?value.before.tags.join('，'):value.before[key];const right=key==='tags'?value.after.tags.join('，'):value.after[key];return <div key={key} className="diff-block"><h4>{title}</h4><div className="diff-pair"><div><small>历史</small><pre>{left||'（空）'}</pre></div><div><small>当前</small><pre>{right||'（空）'}</pre></div></div>{JSON.stringify(value.before[key])!==JSON.stringify(value.after[key])&&<label className="check"><input type="checkbox" checked={fields.includes(key)} onChange={()=>chooseField(key)}/>恢复历史{title}</label>}</div>})}
   <p>正文共 {changes.length} 个改动块；换行和空白也是正文的一部分。</p>
   {value.blocks.map(block=>block.kind==='equal'?<details key={block.id}><summary>相同内容 · 历史行 {block.before_line} / 当前行 {block.after_line}</summary><pre>{block.after}</pre></details>:<section key={block.id} className={'diff-block diff-'+block.kind} aria-label={'正文改动块 '+block.id}><h4>{labels[block.kind]}</h4><div className="diff-pair"><div><small>历史 · 从第 {block.before_line} 行起</small><pre>{block.before||'（无内容）'}</pre></div><div><small>当前 · 从第 {block.after_line} 行起</small><pre>{block.after||'（无内容）'}</pre></div></div><label className="check"><input type="checkbox" checked={selected.includes(block.id)} onChange={()=>choose(block.id)}/>恢复此块为历史内容{block.kind==='insert'?'（移除本块新增文字）':''}</label></section>)}
   <button disabled={!count} onClick={()=>P(true)}>预览选择性恢复（{count} 项）</button>
  </fieldset>
  {preview&&<section aria-label="选择性恢复预览"><h3>待保存的新版本预览</h3><p>仅恢复选中内容；当前稿和历史版本仍保留。保存时若服务器已更新会拒绝覆盖，并保留本地副本。</p><h4>{next.title}</h4><p>摘要：{next.summary||'（空）'}</p><p>标签：{next.tags.join('，')||'（空）'}</p><pre>{next.body_markdown||'（空正文）'}</pre><button disabled={locked||!count||next.body_markdown.length>200000} onClick={()=>{if(confirm('将预览内容应用到编辑稿并保存为新版本？未勾选内容保持不变。'))onApply(next,doc)}}>应用选择并保存新版本</button>{next.body_markdown.length>200000&&<p role="alert">合并正文超过 200000 字符，请减少选择。</p>}</section>}
 </section>;
}
