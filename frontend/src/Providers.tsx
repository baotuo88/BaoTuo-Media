import { useEffect, useState, type FormEvent } from 'react';

type Provider = {id:string; name:string; protocol:string; base_url:string; is_enabled:boolean; timeout:number; retries:number; key_mask:string|null};
type Model = {id:string; provider_id:string; name:string; model_type:'text'|'image'; is_default:boolean; is_enabled:boolean;
  capabilities:{streaming?:boolean;negative_prompt?:boolean;image_sizes?:string[];max_images?:number;image_protocol?:string;image_qualities?:string[];image_formats?:string[]}; parameters:{temperature?:number; max_tokens?:number; size?:string;quality?:string;output_format?:string}};

async function api(path:string, method='GET', data?:unknown) {
  const headers:Record<string,string> = {};
  if (method !== 'GET') {
    const c = await fetch('/api/v1/auth/csrf', {cache:'no-store'});
    if (c.status === 401) { location.replace('/login'); throw Error('登录已过期'); }
    if (!c.ok) throw Error('无法验证当前会话');
    headers['X-CSRF-Token'] = (await c.json()).data.token;
    if (data) headers['Content-Type'] = 'application/json';
  }
  const r = await fetch('/api/v1/'+path,{method,headers,cache:'no-store',body:data ? JSON.stringify(data) : undefined});
  if (r.status === 401) { location.replace('/login'); throw Error('登录已过期'); }
  if (r.status === 204) return;
  const result = await r.json();
  if (!r.ok) throw Error(result.error?.message || '请求失败');
  return result.data;
}

function ProviderForm({old,save,cancel}:{old?:Provider;save:(v:object)=>void;cancel:()=>void}) {
  function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f=new FormData(e.currentTarget);
    const changed = old && (old.base_url!==f.get('base_url') || old.protocol!==f.get('protocol'));
    if(changed && old.key_mask && !f.get('api_key') && !confirm('更改连接地址或协议会清除旧密钥。继续？')) return;
    save({name:f.get('name'),base_url:f.get('base_url'),protocol:f.get('protocol'),timeout:Number(f.get('timeout')),
      retries:Number(f.get('retries')),is_enabled:f.has('enabled'),...(f.get('api_key')?{api_key:f.get('api_key')}:{})});
  }
  return <form onSubmit={submit}><h3>{old?'编辑供应商':'新增供应商'}</h3><div className="fields">
    <label>供应商名称<input name="name" defaultValue={old?.name} required maxLength={120}/></label>
    <label>协议<select name="protocol" defaultValue={old?.protocol}><option value="openai-compatible">OpenAI 兼容</option><option value="openai-basic">基础 SSE 兼容</option></select></label>
    <label>Base URL<input name="base_url" type="url" placeholder="https://…/v1" defaultValue={old?.base_url} required/></label>
    <label>API Key<input name="api_key" type="password" maxLength={4096} autoComplete="new-password" placeholder={old?.key_mask||'未配置'}/></label>
    <label>超时（秒）<input name="timeout" type="number" min={1} max={900} defaultValue={old?.timeout??30} required/></label>
    <label>探测重试次数<input name="retries" type="number" min={0} max={2} defaultValue={old?.retries??1} required/></label>
  </div><label className="check"><input type="checkbox" name="enabled" defaultChecked={old?.is_enabled??true}/>启用供应商</label>
  <button>保存供应商</button> <button type="button" className="secondary" onClick={cancel}>取消</button></form>;
}

function ModelForm({old,save,cancel}:{old?:Model;save:(v:object)=>void;cancel:()=>void}) {
  const [kind,setKind]=useState(old?.model_type??'text');
  const [enabled,setEnabled]=useState(old?.is_enabled??true);
  function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f=new FormData(e.currentTarget);
    const parameters=kind==='image'?{...(f.get('size')?{size:f.get('size')}:{}),...(f.get('quality')?{quality:f.get('quality')}:{}),...(f.get('output_format')?{output_format:f.get('output_format')}:{})} : {
      ...(f.get('max_tokens')?{max_tokens:Number(f.get('max_tokens'))}:{}),...(f.get('temperature')?{temperature:Number(f.get('temperature'))}:{})};
    const values=(key:string)=>String(f.get(key)||'').split(/[,，\s]+/).filter(Boolean);
    save({name:f.get('name'),model_type:kind,is_enabled:enabled,is_default:enabled&&f.has('default'),parameters,capabilities:kind==='text'?{streaming:f.has('streaming')}:{negative_prompt:f.has('negative'),image_sizes:values('sizes'),max_images:Number(f.get('max_images')),image_protocol:f.get('image_protocol')||null,image_qualities:values('qualities'),image_formats:f.getAll('formats')}});
  }
  return <form onSubmit={submit}><h3>{old?'编辑模型':'新增模型'}</h3><div className="fields"><label>模型名称<input name="name" required maxLength={160} defaultValue={old?.name}/></label>
    <label>模型类型<select value={kind} onChange={e=>setKind(e.target.value as Model['model_type'])}><option value="text">文本</option><option value="image">图片</option></select></label>
    {kind==='text'?<><label>温度<input name="temperature" type="number" min="0" max="2" step="any" defaultValue={old?.parameters.temperature}/></label>
    <label>最大输出 Token<input type="number" name="max_tokens" min="1" max="131072" defaultValue={old?.parameters.max_tokens}/></label></>:<label>图片尺寸<input name="size" placeholder="1024x1024" defaultValue={old?.parameters.size}/></label>}</div>
    <div className="actions"><label className="check"><input type="checkbox" checked={enabled} onChange={e=>setEnabled(e.target.checked)}/>启用模型</label>
    {enabled && <label className="check"><input type="checkbox" name="default" defaultChecked={old?.is_default}/>同类型默认</label>}
    {kind==='text' && <label className="check"><input type="checkbox" name="streaming" defaultChecked={old?.capabilities.streaming}/>流式输出</label>}</div>
    {kind==='image'&&<fieldset><p>仅声明供应商实际支持的能力。图片接口为 images/generations；当前仅保存 Base64 内嵌图片，不下载远程地址、不轮询异步任务。超时可在供应商设置中调整。</p><label>图片生成协议<select name="image_protocol" defaultValue={old?.capabilities.image_protocol||''}><option value="">未配置（不开放生成）</option><option value="images-b64">Images API · 请求 b64_json</option><option value="images-native">Images API · 原生返回 Base64</option></select></label><label>支持尺寸（逗号分隔）<input name="sizes" placeholder="1024x1024,1536x1024,1024x1536" defaultValue={old?.capabilities.image_sizes?.join(',')}/></label><label>支持质量（逗号分隔）<input name="qualities" placeholder="仅填写供应商支持的值" defaultValue={old?.capabilities.image_qualities?.join(',')}/></label><label>默认质量<input name="quality" defaultValue={old?.parameters.quality}/></label><label>可选输出格式<select multiple name="formats" defaultValue={old?.capabilities.image_formats||[]}>{['png','jpeg','webp'].map(s=><option key={s}>{s}</option>)}</select></label><label>默认输出格式<select name="output_format" defaultValue={old?.parameters.output_format||''}><option value="">不发送参数</option>{['png','jpeg','webp'].map(s=><option key={s}>{s}</option>)}</select></label><label>单次最多图片<input type="number" name="max_images" min={1} max={4} defaultValue={old?.capabilities.max_images||1}/></label><label className="check"><input type="checkbox" name="negative" defaultChecked={old?.capabilities.negative_prompt}/>支持 negative_prompt 参数</label></fieldset>}
    <button>保存模型</button> <button type="button" className="secondary" onClick={cancel}>取消</button></form>;
}

export default function Providers() {
  const [providers,setProviders]=useState<Provider[]>([]), [models,setModels]=useState<Model[]>([]);
  const [sel,select]=useState(''),[filter,setFilter]=useState('all'),[editor,edit]=useState('');
  const [busy,setBusy]=useState(true),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const active=providers.find(p=>p.id===sel)??providers[0];
  async function load() { const [p,m]=await Promise.all([api('providers'),api('models')]);setProviders(p);setModels(m); }
  async function act(fn:()=>Promise<void>) {setBusy(true);setError('');setNotice('');try{await fn();}catch(e){setError(e instanceof Error?e.message:'请求失败');}finally{setBusy(false);} }
  useEffect(()=>{void act(load);},[]);
  function change(path:string,method:string,data?:object) { void act(async()=>{const r=await api(path,method,data);if(path==='providers'&&r)select(r.id);edit('');await load();setNotice('已保存更改。');}); }
  const shown=models.filter(m=>m.provider_id===active?.id&&(filter==='all'||m.model_type===filter));
  return <section className="catalog"><h1>AI 供应商管理</h1><p role="status">{busy?'正在处理…':notice}</p>{error&&<p role="alert">{error} <button onClick={()=>void act(load)}>刷新</button></p>}
  <fieldset disabled={busy}><div className="catalog-grid"><aside><h2>供应商</h2><button onClick={()=>edit('new-provider')}>新增供应商</button>
  {providers.map(p=><button className={'provider '+(p.id===active?.id?'selected':'')} key={p.id} onClick={()=>{select(p.id);edit('');setNotice('');setError('');}}>{p.name}<small>{p.is_enabled?'启用':'停用'}</small></button>)}
  </aside><article>{editor==='new-provider'||editor==='edit-provider'?<ProviderForm key={editor+sel} old={editor==='edit-provider'?active:undefined} save={v=>change(editor==='new-provider'?'providers':'providers/'+active.id,editor==='new-provider'?'POST':'PUT',v)} cancel={()=>edit('')}/>:
  !active?<p>尚未配置供应商。</p>:<><h2>{active.name}</h2><p>{active.base_url}</p><p>API Key：{active.key_mask??'未配置'} · {active.protocol}</p><div className="actions">
  <button onClick={()=>void act(async()=>{const r=await api(`providers/${active.id}/test`,'POST');setNotice(`${active.name}：连接成功，${r.latency_ms} ms，目录返回 ${r.model_count} 个模型。`);})}>测试连接</button>
  <button onClick={()=>edit('edit-provider')}>编辑供应商</button><button disabled={!active.key_mask} onClick={()=>confirm('删除此供应商的密钥？')&&change(`providers/${active.id}/key`,'DELETE')}>删除密钥</button>
  <button onClick={()=>confirm('删除供应商及其所有模型？')&&change('providers/'+active.id,'DELETE')}>删除供应商</button></div><hr/>
  {editor==='new-model'||editor.startsWith('model:')?<ModelForm key={editor} old={models.find(m=>'model:'+m.id===editor)} cancel={()=>edit('')} save={v=>change(editor==='new-model'?`providers/${active.id}/models`:'models/'+editor.slice(6),editor==='new-model'?'POST':'PUT',v)}/>:<><h2>模型</h2><div className="actions"><select aria-label="筛选模型类型" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">全部类型</option><option value="text">文本</option><option value="image">图片</option></select><button onClick={()=>edit('new-model')}>新增模型</button></div>
  {shown.length===0?<p>没有符合条件的模型。</p>:shown.map(m=><div className="model-row" key={m.id}><div><strong>{m.name}</strong><small>{m.model_type==='text'?'文本':'图片'} · {m.is_enabled?'启用':'停用'}{m.is_default?' · 默认':''}{m.capabilities.streaming?' · 流式':''}</small></div><div className="actions"><button onClick={()=>edit('model:'+m.id)}>编辑模型</button><button onClick={()=>confirm('删除此模型？')&&change('models/'+m.id,'DELETE')}>删除</button></div></div>)}</>}</>}
  </article></div></fieldset></section>;
}
