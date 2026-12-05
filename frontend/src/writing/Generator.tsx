import {useEffect,useRef,useState,type FormEvent} from 'react';
import {api,ApiError,msg,jobError,tasks,useRows,type Template,type Job} from './shared';

type Props={modes:string[];source?:string;theme?:string;docId?:string;onBegin?:()=>void;onDone?:(j:Job)=>void;onApply?:(s:string,task:string)=>void};
type Submission={body:Record<string,unknown>;jobId?:string};
export default function Generator({modes,source,theme='',docId,onBegin,onDone,onApply}:Props){
  const storageKey='bt-generation:'+(docId||location.pathname);
  const [saved,setSaved]=useState<Submission|null>(()=>{try{const value=JSON.parse(sessionStorage.getItem(storageKey)||'null');return value?.body?.request_id && (value.body.mode==='provider'||value.jobId)?value:null;}catch{return null;}});
  const mode='provider' as const;
  const [outline,setOutline]=useState<string|null>(null),[seconds,setSeconds]=useState(0);
  const sending=useRef(false),form=useRef<HTMLFormElement>(null);
  const [task,setTask]=useState(modes[0]),[model,setModel]=useState(''),[tpl,choose]=useState(''),[job,setJob]=useState<Job|null>(null),[pending,setPending]=useState(false),[err,fail]=useState('');
  const templates=useRows<Template>('templates'),providers=useRows<{id:string;name:string;is_enabled:boolean}>('providers',true),models=useRows<{id:string;name:string;provider_id:string;is_enabled:boolean;is_default:boolean}>('models?model_type=text',true);
  const available=models.rows.filter(m=>m.is_enabled&&providers.rows.some(p=>p.id===m.provider_id&&p.is_enabled));
  const selected=templates.rows.find(t=>t.template_key===(tpl||'writing.'+task));
  const done=useRef(onDone);done.current=onDone;
  const active=job?.status==='queued'||job?.status==='running';
  const unresolved=!!saved&&!job;
  const defaultModel=available.find(m=>m.is_default),chosen=model?available.find(m=>m.id===model):defaultModel;
  function remember(value:Submission){sessionStorage.setItem(storageKey,JSON.stringify(value));setSaved(value);}
  useEffect(()=>{if(!saved?.jobId||job)return;let live=true;api<Job>('jobs/'+saved.jobId).then(r=>{if(live){setJob(r.data);if(r.data.status==='success')done.current?.(r.data);}}).catch(e=>{if(live)fail(msg(e));});return()=>{live=false;};},[saved?.jobId,job]);
  useEffect(()=>{if(!active||!job)return;const update=()=>setSeconds(Math.max(0,Math.floor((Date.now()-Date.parse(job.created_at))/1000)));update();const timer=setInterval(update,1000);return()=>clearInterval(timer);},[active,job?.created_at]);
  useEffect(()=>{if(!job||!active)return;let live=true;let timer:ReturnType<typeof setTimeout>;
    async function poll(){try{const {data}=await api<Job>('jobs/'+job!.id);if(!live)return;setJob(data);fail('');if(['queued','running'].includes(data.status))timer=setTimeout(poll,1000);else if(data.status==='success')done.current?.(data);}catch(e){if(live){fail('读取任务状态失败，将继续查询。'+msg(e));timer=setTimeout(poll,3000);}}}
    timer=setTimeout(poll,150);return()=>{live=false;clearTimeout(timer);};},[job?.id,active]);
  async function submit(value:Submission){
    if(value.body.mode!=='provider'){fail('旧模拟请求已停用，请到创作历史或系统设置核查。');return;}
    if(sending.current)return;sending.current=true;setPending(true);fail('');
    try{remember(value);const {data}=await api<Job>('jobs','POST',value.body);setJob(data);remember({...value,jobId:data.id});if(data.status==='success')done.current?.(data);}
    catch(e){if(e instanceof ApiError&&e.status>=400&&e.status<500&&e.status!==408){sessionStorage.removeItem(storageKey);setSaved(null);}fail(msg(e));}
    finally{sending.current=false;setPending(false);}
  }
  async function generate(e:FormEvent<HTMLFormElement>){e.preventDefault();if(sending.current||active||unresolved)return;
    if(mode==='provider'&&!chosen){fail('请先配置并选择启用的文本模型。');return;}
    const f=new FormData(e.currentTarget),val=(n:string)=>String(f.get(n)||'');
    const brief=Object.fromEntries(['theme','audience','platform','direction','style','goal'].map(k=>[k,val(k)]));
    const m=available.find(x=>x.id===model);onBegin?.();setJob(null);
    await submit({body:{request_id:crypto.randomUUID(),mode,task,template_key:tpl||null,brief:{...brief,keywords:val('keywords').split(/[,，]/).map(x=>x.trim()).filter(Boolean),count:Number(val('count')||1),length:Number(val('length')||800)},source:outline??source??val('source'),values:Object.fromEntries((selected?.variables||[]).filter(x=>!['brief','source'].includes(x)).map(k=>[k,val('v:'+k)])),model_id:m?.id,provider_id:m?.provider_id,document_id:docId}});
  }
  return <section className="generator"><form ref={form} onSubmit={generate}><fieldset disabled={pending||active||unresolved}>
    <p className="mode">真实 AI 生成 · 不提供模拟结果</p>
    {mode==='provider'&&<p className="generation-note">生成会将主题和素材发送给所选供应商，并可能产生费用。结果需人工采纳；超时或失败不会自动重新生成。<a href="/admin/providers">配置供应商</a></p>}
    <div className="fields"><label>创作任务<select value={task} onChange={e=>{setTask(e.target.value);choose('');setOutline(null);}}>{modes.map(k=><option key={k} value={k}>{tasks[k]}</option>)}</select></label><label>模板<select value={tpl} onChange={e=>choose(e.target.value)}><option value="">系统任务模板</option>{templates.rows.filter(t=>t.category===task&&t.is_active).map(t=><option key={t.id} value={t.template_key}>{t.name} · v{t.version}</option>)}</select></label></div>
    {outline&&<p role="status">已将生成的大纲作为本次素材。<button type="button" onClick={()=>setOutline(null)}>改用原素材</button></p>}
    <label>主题<input name="theme" defaultValue={theme} maxLength={300}/></label>{source===undefined&&<label>正文、原标题或大纲<textarea name="source" rows={4} maxLength={200000}/></label>}
    <div className="fields">{[['keywords','关键词（逗号分隔）'],['platform','目标平台'],['audience','受众'],['direction','内容方向'],['style','风格与语气'],['goal','创作目标']].map(([k,l])=><label key={k}>{l}<input name={k} list={k==='style'?'writing-styles':undefined} maxLength={k==='keywords'?1000:120}/></label>)}<datalist id="writing-styles">{['专业','新闻','故事','悬念','知识科普','情绪共鸣'].map(s=><option key={s}>{s}</option>)}</datalist><label>目标字数<input name="length" type="number" defaultValue={800} min={20} max={20000}/></label>{['ideas','titles'].includes(task)&&<label>候选数量<input type="number" name="count" defaultValue={3} min={1} max={10}/></label>}</div>
    {(selected?.variables||[]).filter(k=>!['brief','source'].includes(k)).map(k=><label key={k}>{k}<input name={'v:'+k} required maxLength={4000}/></label>)}
    <label>文本模型<select value={model} onChange={e=>setModel(e.target.value)}><option value="">{defaultModel?'系统默认：'+defaultModel.name:'请选择模型或配置默认模型'}</option>{available.map(m=><option key={m.id} value={m.id}>{providers.rows.find(p=>p.id===m.provider_id)?.name} / {m.name}</option>)}</select></label>
    {!chosen&&!models.loading&&!providers.loading&&<p>尚未配置可用的文本模型，请先配置供应商与模型。不会生成占位内容。</p>}
    <button disabled={templates.loading||!!templates.error||(mode==='provider'&&(!chosen||models.loading||providers.loading||!!models.error||!!providers.error))}>开始真实生成</button></fieldset></form>
    {(err||templates.error||models.error||providers.error)&&<p role="alert">{err||templates.error||models.error||providers.error}</p>}
    {unresolved&&<section role="status"><p>上次提交的结果尚未确认。继续查询同一请求不会重复创建任务。</p><button disabled={pending} onClick={()=>void submit(saved!)}>查询或重试原请求</button><a href="/admin/writing/history">查看创作历史</a></section>}
    {job&&<section aria-label="生成结果"><h3>{job.mode==='provider'?'真实 AI 建议':'历史模拟结果（待核查）'} · {tasks[job.task]}</h3><small>{job.route.provider} / {job.route.model} · {job.key} v{job.version}</small><p role="status">{({queued:'排队中',running:'生成中',success:'已生成',cancelled:'已取消',failed:'生成失败'} as Record<string,string>)[job.status]}{active&&(' · 已等待 '+seconds+' 秒')} {jobError(job.error_message)}</p>
    {job.mode==='provider'&&<p>输入 {job.input_tokens??'未知'} / 输出 {job.output_tokens??'未知'} Token{job.latency_ms!=null&&(' · '+(job.latency_ms/1000).toFixed(1)+' 秒')}。用量以供应商返回为准；取消或失败不代表未计费。</p>}
    {active&&<button onClick={()=>api<Job>('jobs/'+job.id+'/cancel','POST').then(r=>setJob(r.data)).catch(e=>fail(msg(e)))}>取消任务</button>}
    {job.result&&!['ideas','titles'].includes(job.task)&&<><pre>{job.result}</pre>{job.mode==='provider'&&onApply&&<button onClick={()=>onApply(job.result!,job.task)}>采纳建议</button>}{job.mode==='provider'&&job.task==='outline'&&modes.includes('long')&&<button onClick={()=>{setOutline(job.result!);setTask('long');choose('');form.current?.scrollIntoView({behavior:'smooth',block:'start'});}}>以此大纲准备正文</button>}</>}</section>}</section>;
}
