import {useState,useEffect,useRef,type FormEvent} from 'react';
import {RefreshCw} from 'lucide-react';
import {ApiError,msg,Pages,State,useRows} from '../writing/shared';
import {call,file,detail,home,purpose,type Job,type Model,type Params} from './common';

export type PlanSeed={plan_id:string;plan_item:number;prompt:string;style:string;purpose:string;ratio:string};
type Submission={body:Params;jobId?:string};
const states:Record<string,string>={queued:'排队中',running:'生成中',success:'已完成',partial:'部分完成',failed:'失败',cancelled:'已取消',unknown:'结果未知'};
const errors:Record<string,string>={image_items_failed:'部分图片未能保存，请查看逐项结果。',upstream_timeout:'供应商请求超时，可能已经计费。',upstream_network:'供应商连接中断，可能已经计费。',worker_interrupted:'任务中断，请先核对供应商记录。',cancelled_after_dispatch:'已停止本地等待，供应商可能仍在生成或已经计费。',image_storage_failed:'图片保存失败，可恢复已获取的结果。',media_quota:'素材配额或磁盘空间不足。',invalid_image:'供应商图片损坏、类型无效或尺寸超限。',missing_image:'供应商没有返回此图片。',remote_image_unsupported:'供应商返回远程地址；当前仅接收内嵌图片，请检查协议。',image_size_limit:'图片超过文件大小上限。',configuration_changed:'供应商或模型配置已变化，请重新检查。'};

function Result({job,onChange}:{job:Job;onChange:(j:Job)=>void}){
 const [busy,setBusy]=useState(false),[err,fail]=useState(''),[adopted,setAdopted]=useState<string[]>([]);
 async function action(name:string){if(name==='cancel'&&!confirm(job.status==='running'?'停止本地等待不保证停止供应商生成，也不代表未计费。继续？':'取消排队任务？'))return;setBusy(true);try{onChange(await call<Job>('jobs/'+job.id+'/'+name,'POST'));}catch(e){fail(msg(e));}finally{setBusy(false);}}
 return <section aria-label="图片生成结果"><h2>{job.mode==='provider'?'真实图片任务':'历史模拟任务'}</h2><p role="status">{states[job.status]||job.status} · {job.route.provider} / {job.route.model} · {job.params.count} 张 · {job.params.size}</p><p>{job.params.prompt}</p>
 {job.error_message&&<p role="alert">{errors[job.error_message]||job.error_message}</p>}
 {job.mode==='provider'&&<p>供应商返回用量：输入 {job.input_tokens??'未知'} / 输出 {job.output_tokens??'未知'} / 总计 {job.total_tokens??'未知'} Token。失败、取消或结果未知不代表未计费；请以供应商账单为准。</p>}
 <div className="asset-grid">{job.assets.map(id=><article key={id}><a href={detail(id)}><img className="asset-thumb" src={file(id,true)} alt="生成图片预览"/></a><a href={detail(id)}>查看原图与来源</a><button disabled={busy||adopted.includes(id)} onClick={async()=>{setBusy(true);try{await call('assets/'+id,'PATCH',{adopt:true});setAdopted(a=>[...a,id]);}catch(e){fail(msg(e));}finally{setBusy(false);}}}>{adopted.includes(id)?'已采纳':'人工采纳图片'}</button></article>)}</div>
 {job.assets.length>0&&<p>采纳后，在<a href="/admin/writing/documents">文章编辑器</a>的“文章配图”中选择图片并插入正文或设置封面。不会自动覆盖原封面。</p>}
 {job.items?.filter(x=>x.error_code).map(x=><p key={x.index}>图片 {x.index+1}：{errors[x.error_code!]||x.error_code}</p>)}
 {['queued','running'].includes(job.status)&&<button disabled={busy} onClick={()=>void action('cancel')}>{job.status==='queued'?'取消排队':'停止本地等待'}</button>}
 {job.can_recover&&!['queued','running'].includes(job.status)&&<button disabled={busy} onClick={()=>void action('recover')}>恢复保存已有图片（不重新生成）</button>}
 {job.mode==='mock'&&<p>历史模拟任务已停用，不能重新生成。</p>}<p role="alert">{err}</p><a href={home+'/jobs?id='+job.id}>任务永久记录</a></section>;
}

function useJob(id:string){
 const [job,setJob]=useState<Job|null>(null),[err,fail]=useState(''),[seq,bump]=useState(0);
 useEffect(()=>{setJob(null);if(!id)return;let live=true,t:ReturnType<typeof setTimeout>;
 async function poll(){try{const next=await call<Job>('jobs/'+id);if(!live)return;setJob(next);fail('');if(['queued','running'].includes(next.status))t=setTimeout(poll,1000);}catch(e){if(live){fail('读取任务失败，将继续查询。'+msg(e));t=setTimeout(poll,3000);}}}
 void poll();return()=>{live=false;clearTimeout(t);};},[id,seq]);
 return {job,err,refresh:()=>bump(x=>x+1)};
}

export function Studio({plan,disabled=false}:{plan?:PlanSeed;disabled?:boolean}={}){
 const storageKey=plan?'bt-real-image-plan:'+plan.plan_id+':'+plan.plan_item:'bt-real-image-submission';
 const models=useRows<Model>('images/models',true);
 const [selection,select]=useState(''),[busy,setBusy]=useState(false),[error,fail]=useState(''),[confirmed,confirmCharge]=useState(false);
 const [saved,setSaved]=useState<Submission|null>(()=>{try{const v=JSON.parse(sessionStorage.getItem(storageKey)||'null');return v?.body?.mode==='provider'&&v.body.request_id?v:null;}catch{return null;}});
 const [storageError]=useState(()=>{try{const raw=sessionStorage.getItem(storageKey);if(raw){const v=JSON.parse(raw);if(!v?.body?.request_id||v.body.mode!=='provider')return '本地任务记录损坏，请先到任务列表核对，避免重复生成。';}return '';}catch{return '无法读取本地任务记录，请先到任务列表核对。';}});
 const sending=useRef(false),{job,err,refresh}=useJob(saved?.jobId||'');
 const route=models.rows.find(x=>x.model_id===selection)||models.rows.find(x=>x.default&&x.ready)||models.rows.find(x=>x.ready);
 const active=!!job&&['queued','running'].includes(job.status),unresolved=!!saved&&!job;
 function remember(value:Submission){sessionStorage.setItem(storageKey,JSON.stringify(value));setSaved(value);}
 async function send(value:Submission){if(sending.current)return;sending.current=true;setBusy(true);fail('');try{remember(value);const next=await call<Job>('jobs','POST',value.body);remember({...value,jobId:next.id});refresh();confirmCharge(false);}catch(e){if(e instanceof ApiError&&e.status>=400&&e.status<500&&e.status!==408){sessionStorage.removeItem(storageKey);setSaved(null);}fail(msg(e));}finally{sending.current=false;setBusy(false);}}
 async function generate(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!route||!confirmed||active||unresolved||sending.current||disabled)return;const data=new FormData(e.currentTarget);await send({body:{mode:'provider',request_id:crypto.randomUUID(),charge_confirmed:true,...(plan?{plan_id:plan.plan_id,plan_item:plan.plan_item}:{}),model_id:route.model_id,provider_id:route.provider_id,prompt:String(data.get('prompt')),negative:String(data.get('negative')||''),style:String(data.get('style')||''),purpose:String(data.get('purpose')),size:String(data.get('size')),count:Number(data.get('count')),quality:String(data.get('quality')||'')||null,output_format:String(data.get('output_format')||'')||null}});}
 return <>{plan?<h3>确认此项图片参数</h3>:<h1>真实 AI 图片生成</h1>}{plan&&<p>规划建议比例 {plan.ratio}；请从模型实际支持的尺寸中选择，系统不会自动裁切或承诺比例一致。</p>}<p>选择已配置的图片模型，确认描述和数量后生成。生成图片先保存到素材库，人工采纳后才能用于文章。</p><a href="/admin/providers">配置图片供应商与模型</a> · <a href={home+'/library'}>打开素材库并上传图片</a><State {...models} empty={!models.rows.length}/>
 {models.rows.filter(x=>!x.ready).map(x=><p key={x.model_id}>{x.provider} / {x.model}：{x.unavailable_reason}</p>)}
 <form onSubmit={generate}><fieldset disabled={disabled||busy||active||unresolved||!!storageError}><label>图片模型<select aria-label="图片模型" value={route?.model_id||''} onChange={e=>{select(e.target.value);confirmCharge(false);}}><option value="" disabled>选择图片模型</option>{models.rows.filter(x=>x.ready).map(x=><option key={x.model_id} value={x.model_id!}>{x.provider} / {x.model}</option>)}</select></label>
 <label>图片描述<textarea aria-label="图片描述" name="prompt" required maxLength={6000} rows={5} defaultValue={saved?.body.prompt??plan?.prompt}/></label><label>图片风格<input aria-label="图片风格" name="style" maxLength={80} defaultValue={saved?.body.style??plan?.style}/></label>
 <div className="fields" key={route?.model_id}><label>用途<select name="purpose" defaultValue={saved?.body.purpose??plan?.purpose}>{Object.entries(purpose).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><label>图片尺寸<select name="size" required>{route?.sizes.map(s=><option key={s}>{s}</option>)}</select></label><label>图片数量<input name="count" type="number" min={1} max={route?.max_count||1} defaultValue={1} required onChange={()=>confirmCharge(false)}/></label>
 {!!route?.qualities.length&&<label>图片质量<select name="quality"><option value="">模型默认</option>{route.qualities.map(s=><option key={s}>{s}</option>)}</select></label>}
 {!!route?.formats.length&&<label>图片格式<select name="output_format"><option value="">模型默认</option>{route.formats.map(s=><option key={s}>{s}</option>)}</select></label>}</div>
 {route?.negative&&<label>负面提示词<input name="negative" maxLength={2000}/></label>}
 <p>将描述发送至 {route?route.provider+' / '+route.model:'所选供应商'}，按上述数量生成，可能产生费用。页面刷新不会再次生成；供应商超时不自动重试。</p>
 <label className="check"><input type="checkbox" checked={confirmed} onChange={e=>confirmCharge(e.target.checked)}/>我已确认供应商、模型、图片数量及可能计费</label><button disabled={!route?.ready||!confirmed}>开始真实生图</button></fieldset></form>
 {unresolved&&<p role="status">上次请求尚未确认，请先查询同一请求。<button disabled={busy} onClick={()=>void send(saved!)}>查询或重试原请求</button></p>}
 {(error||err||storageError)&&<p role="alert">{error||err||storageError} <a href={home+'/jobs'}>查看图片任务</a></p>}
 {job&&<Result job={job} onChange={refresh}/>}</>;
}

export function Jobs(){
 const [page,set]=useState(1),list=useRows<Job>('images/jobs?page='+page,true),[id,choose]=useState(new URLSearchParams(location.search).get('id')||'');
 const {job,err,refresh}=useJob(id);
 return <><h1>图片任务</h1><div className="catalog-grid"><aside><button title="刷新任务" onClick={list.refresh}><RefreshCw size={16}/></button><State {...list} empty={!list.rows.length}/>{list.rows.map(j=><button className="provider" key={j.id} onClick={()=>{choose(j.id);history.replaceState(null,'',home+'/jobs?id='+j.id);}}>{j.params.prompt.slice(0,26)} · {states[j.status]||j.status}</button>)}<Pages page={page} set={set} more={list.more}/></aside><section>{job?<Result job={job} onChange={()=>{refresh();list.refresh();}}/>:<p>请选择任务</p>}</section></div><p role="alert">{err}</p></>;
}
