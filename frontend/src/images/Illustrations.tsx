import {useEffect,useRef,useState} from 'react';
import {api,ApiError,jobError,msg,useRows,type Draft} from '../writing/shared';
import {Studio,type PlanSeed} from './Studio';
import {purpose} from './common';

type Item={purpose:'cover'|'body';location:string;prompt:string;ratio:string;style:string};
type Plan={id:string;status:string;error_message:string|null;source:{title:string;body:string;version:number};route:{provider:string;model:string};result:null|{items:Item[];notes:string[]};input_tokens:number|null;output_tokens:number|null};
type Pending={body?:{request_id:string;model_id:string;base_version:number;charge_confirmed:boolean;count:number;style:string};jobId?:string};
const call=<T,>(path:string,method='GET',body?:unknown)=>api<T>('illustrations/'+path,method,body,true).then(r=>r.data);
const states:Record<string,string>={queued:'排队中',running:'规划中',success:'规划已生成，请逐项核查',failed:'规划失败',unknown:'结果未知，请核对供应商记录'};

export default function Illustrations({doc,disabled}:{doc:Draft;disabled:boolean}){
 const key='bt-illustration-plan:'+doc.id;
 const [initial]=useState(()=>{try{const raw=sessionStorage.getItem(key);if(!raw)return {saved:null,error:''};const v=JSON.parse(raw);if(!v||(!v.jobId&&!v.body?.request_id))throw Error();return {saved:v as Pending,error:''};}catch{return {saved:null,error:'本地规划记录不可用，请先查看规划历史，核对是否已提交，避免重复计费。'}}});
 const [saved,remembered]=useState<Pending|null>(initial.saved),[error,E]=useState(initial.error),[storageError,storageFail]=useState(initial.error);
 const [model,choose]=useState(''),[count,C]=useState(3),[style,S]=useState(''),[confirmed,confirmCharge]=useState(false),[busy,B]=useState(false);
 const [job,J]=useState<Plan|null>(null),[seq,bump]=useState(0),[selected,select]=useState(-1);
 const gate=useRef(false);
 const models=useRows<{id:string;name:string;provider_id:string;is_enabled:boolean;is_default:boolean}>('models?model_type=text',true);
 const providers=useRows<{id:string;name:string;is_enabled:boolean}>('providers',true);
 const history=useRows<Plan>('illustrations/documents/'+doc.id+'/plans',true);
 const available=models.rows.filter(m=>m.is_enabled&&providers.rows.some(p=>p.id===m.provider_id&&p.is_enabled));
 const chosen=available.find(m=>m.id===model)||available.find(m=>m.is_default);
 const active=!!job&&['queued','running'].includes(job.status),unresolved=!!saved&&!job;
 useEffect(()=>{const id=saved?.jobId;if(!id)return;let live=true,t:ReturnType<typeof setTimeout>;
  async function poll(){try{const next=await call<Plan>('plans/'+id);if(!live)return;J(next);if(['queued','running'].includes(next.status))t=setTimeout(poll,1000);else history.refresh();}catch(e){if(live){E(msg(e));t=setTimeout(poll,3000)}}}
  void poll();return()=>{live=false;clearTimeout(t)};
 },[saved?.jobId,seq,history.refresh]);
 function remember(value:Pending){sessionStorage.setItem(key,JSON.stringify(value));remembered(value);storageFail('');}
 async function send(pending:Pending){if(gate.current||!pending.body)return;gate.current=true;B(true);E('');
  try{remember(pending);J(null);select(-1);const next=await call<Plan>('documents/'+doc.id+'/plans','POST',pending.body);remember({...pending,jobId:next.id});J(next);confirmCharge(false);bump(x=>x+1);}
  catch(e){if(e instanceof ApiError&&e.status>=400&&e.status<500&&e.status!==408){sessionStorage.removeItem(key);remembered(null)}E(msg(e));}finally{gate.current=false;B(false)}
 }
 function open(row:Plan){try{remember({jobId:row.id});J(row);select(-1);E('');}catch(e){E(msg(e))}}
 const seed:PlanSeed|undefined=job?.result&&selected>=0?{...job.result.items[selected],plan_id:job.id,plan_item:selected}:undefined;
 return <details><summary>AI 文章配图规划</summary><section aria-label="文章配图规划"><h2>从文章规划封面与正文图</h2>
 <p>只读取已保存的文章 v{doc.current_version}，不改正文。先用文本模型规划，再逐项确认图片描述和费用；不会自动批量生图。</p>
 {disabled&&<p role="status">请先保存文章并处理本地恢复副本，再提交规划或生图。</p>}
 <fieldset disabled={disabled||busy||active||unresolved||!!storageError}><label>配图规划模型<select aria-label="配图规划模型" value={chosen?.id||''} onChange={e=>{choose(e.target.value);confirmCharge(false)}}><option value="">选择文本模型</option>{available.map(m=><option key={m.id} value={m.id}>{providers.rows.find(p=>p.id===m.provider_id)?.name} / {m.name}</option>)}</select></label>
 <div className="fields"><label>规划图片上限<select value={count} onChange={e=>{C(Number(e.target.value));confirmCharge(false)}}>{[1,2,3,4,5,6].map(n=><option key={n}>{n}</option>)}</select></label><label>规划风格偏好<input maxLength={80} value={style} onChange={e=>{S(e.target.value);confirmCharge(false)}}/></label></div>
 <label className="check"><input type="checkbox" checked={confirmed} onChange={e=>confirmCharge(e.target.checked)}/>确认发送已保存文章给所选文本模型，规划可能计费（不包含生图）</label>
 <button disabled={!chosen||!confirmed||!doc.body_markdown.trim()} onClick={()=>void send({body:{request_id:crypto.randomUUID(),model_id:chosen!.id,base_version:doc.current_version,charge_confirmed:true,count,style}})}>生成配图规划</button></fieldset>
 {unresolved&&saved?.body&&<button disabled={busy} onClick={()=>void send(saved)}>查询原规划请求（不新建请求）</button>}
 <p role="alert">{error||models.error||providers.error||history.error}</p>
 {job&&<section aria-label="配图规划结果"><p role="status">{states[job.status]||job.status}</p>{job.error_message&&<p role="alert">{job.error_message==='invalid_structured_output'?'模型返回的配图规划格式无效，未生成任何图片。':jobError(job.error_message)}</p>}
 <p>{job.route.provider} / {job.route.model} · 输入 {job.input_tokens??'未知'} / 输出 {job.output_tokens??'未知'} Token。失败或结果未知不代表未计费。</p>
 <details><summary>核对固定源文 v{job.source.version} · {job.source.title}</summary><pre>{job.source.body}</pre></details>
 {job.source.version!==doc.current_version&&<p role="status">文章已更新；以下仍是 v{job.source.version} 的规划。请与当前正文核对，或重新规划。</p>}
 {job.result&&<><p>位置和比例都是建议，不会自动插入正文；请核对场景、事实和人物授权。封面文字需另行人工排版。</p>{job.result.notes.map((n,i)=><p key={i}>{n}</p>)}
 {job.result.items.map((item,i)=><article key={i}><h3>配图 {i+1} · {purpose[item.purpose]}</h3><p>建议位置：{item.location} · 比例：{item.ratio} · 风格：{item.style}</p><pre>{item.prompt}</pre><button aria-pressed={selected===i} onClick={()=>select(i)}>核对并准备第 {i+1} 项生图</button></article>)}
 {seed&&<section aria-label="规划项目生图"><Studio key={seed.plan_id+':'+seed.plan_item} plan={seed} disabled={disabled}/></section>}
 <p>图片生成后先人工采纳，再在下方“文章配图”点击“刷新已采纳素材”，选择图片插入正文或设置封面。</p></>}
 </section>}
 <details><summary>配图规划历史（最近 20 条）</summary><button onClick={history.refresh}>刷新规划历史</button>{history.rows.map(r=><p key={r.id}><button disabled={busy||active||unresolved} onClick={()=>open(r)}>v{r.source.version} · {r.route.model} · {states[r.status]||r.status}</button></p>)}</details>
 </section></details>;
}
