import {useEffect,useRef,useState,type FormEvent} from 'react';
import {api,msg,tasks,useRows,type Template,type Job} from './shared';

type Props={modes:string[];source?:string;theme?:string;docId?:string;onBegin?:()=>void;onDone?:(j:Job)=>void;onApply?:(s:string,task:string)=>void};
export default function Generator({modes,source,theme='',docId,onBegin,onDone,onApply}:Props){
  const [task,setTask]=useState(modes[0]),[model,setModel]=useState(''),[tpl,choose]=useState(''),[job,setJob]=useState<Job|null>(null),[pending,setPending]=useState(false),[err,fail]=useState('');
  const templates=useRows<Template>('templates'),providers=useRows<{id:string;name:string;is_enabled:boolean}>('providers',true),models=useRows<{id:string;name:string;provider_id:string;is_enabled:boolean}>('models?model_type=text',true);
  const available=models.rows.filter(m=>m.is_enabled&&providers.rows.some(p=>p.id===m.provider_id&&p.is_enabled));
  const selected=templates.rows.find(t=>t.template_key===(tpl||'writing.'+task));
  const done=useRef(onDone);done.current=onDone;
  const active=job?.status==='queued'||job?.status==='running';
  useEffect(()=>{if(!job||!active)return;let live=true;let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const {data}=await api<Job>('jobs/'+job!.id);if(!live)return;setJob(data);if(['queued','running'].includes(data.status))timer=setTimeout(poll,350);else if(data.status==='success')done.current?.(data);}catch(e){if(live){fail(msg(e));timer=setTimeout(poll,2500);}}}
    timer=setTimeout(poll,150);return()=>{live=false;clearTimeout(timer);};},[job?.id,active]);
  async function generate(e:FormEvent<HTMLFormElement>){e.preventDefault();onBegin?.();const f=new FormData(e.currentTarget);const val=(n:string)=>String(f.get(n)||'');setPending(true);fail('');setJob(null);
    try{const brief=Object.fromEntries(['theme','audience','platform','direction','style','goal'].map(k=>[k,val(k)]));const m=available.find(x=>x.id===model);
      const r=await api<Job>('jobs','POST',{task,template_key:tpl||null,brief:{...brief,keywords:val('keywords').split(/[,，]/).map(x=>x.trim()).filter(Boolean),count:Number(val('count')||1),length:Number(val('length')||800)},source:source??val('source'),values:Object.fromEntries((selected?.variables||[]).filter(x=>!['brief','source'].includes(x)).map(k=>[k,val('v:'+k)])),model_id:m?.id,provider_id:m?.provider_id,document_id:docId});setJob(r.data);
    }catch(e){fail(msg(e));}finally{setPending(false);}}
  return <section className="generator"><form onSubmit={generate}><fieldset disabled={pending||active}><div className="fields"><label>创作任务<select value={task} onChange={e=>{setTask(e.target.value);choose('');}}>{modes.map(k=><option key={k} value={k}>{tasks[k]}</option>)}</select></label><label>模板<select value={tpl} onChange={e=>choose(e.target.value)}><option value="">系统任务模板</option>{templates.rows.filter(t=>t.category===task&&t.is_active).map(t=><option key={t.id} value={t.template_key}>{t.name} · v{t.version}</option>)}</select></label></div>
    <label>主题<input name="theme" defaultValue={theme} maxLength={300}/></label>{source===undefined&&<label>正文、原标题或大纲<textarea name="source" rows={4} maxLength={200000}/></label>}
    <div className="fields">{[['keywords','关键词（逗号分隔）'],['platform','目标平台'],['audience','受众'],['direction','内容方向'],['style','风格与语气'],['goal','创作目标']].map(([k,l])=><label key={k}>{l}<input name={k} list={k==='style'?'writing-styles':undefined} maxLength={k==='keywords'?1000:120}/></label>)}<datalist id="writing-styles">{['专业','新闻','故事','悬念','知识科普','情绪共鸣'].map(s=><option key={s}>{s}</option>)}</datalist><label>目标字数<input name="length" type="number" defaultValue={800} min={20} max={20000}/></label>{['ideas','titles'].includes(task)&&<label>候选数量<input type="number" name="count" defaultValue={3} min={1} max={10}/></label>}</div>
    {(selected?.variables||[]).filter(k=>!['brief','source'].includes(k)).map(k=><label key={k}>{k}<input name={'v:'+k} required maxLength={4000}/></label>)}
    <label>文本模型<select value={model} onChange={e=>setModel(e.target.value)}><option value="">系统默认 · Mock 执行</option>{available.map(m=><option key={m.id} value={m.id}>{providers.rows.find(p=>p.id===m.provider_id)?.name} / {m.name}</option>)}</select></label>
    <button disabled={templates.loading||!!templates.error}>生成建议</button></fieldset></form>
    {(err||templates.error||models.error||providers.error)&&<p role="alert">{err||templates.error||models.error||providers.error}</p>}
    {job&&<section aria-label="生成结果"><h3>Mock 建议 · {tasks[job.task]}</h3><small>{job.route.provider} / {job.route.model} · {job.key} v{job.version}</small><p role="status">{({queued:'排队中',running:'生成中',success:'已生成',cancelled:'已取消',failed:'生成失败'} as Record<string,string>)[job.status]} {job.error_message}</p>{active&&<button onClick={()=>api<Job>('jobs/'+job.id+'/cancel','POST').then(r=>setJob(r.data)).catch(e=>fail(msg(e)))}>取消任务</button>}{job.result&&!['ideas','titles'].includes(job.task)&&<><pre>{job.result}</pre>{onApply&&<button onClick={()=>onApply(job.result!,job.task)}>采纳建议</button>}</>}</section>}</section>;
}
