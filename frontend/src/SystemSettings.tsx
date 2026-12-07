import {useEffect, useState, type FormEvent} from 'react';
import {api, msg} from './writing/shared';
import SimulationInventory from './SimulationInventory';

export function Setup({complete}:{complete:()=>void}) {
  const [busy,setBusy]=useState(false), [error,setError]=useState('');
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault();const form=e.currentTarget, data=new FormData(form);
    if(data.get('password')!==data.get('confirmation')){setError('两次输入的密码不一致。');return;}
    setBusy(true);setError('');
    try{
      const r=await fetch('/api/v1/system/setup',{method:'POST',credentials:'same-origin',cache:'no-store',
        headers:{'Content-Type':'application/json','X-BT-Setup':'1'},
        body:JSON.stringify({installation_code:data.get('code'),username:data.get('username'),password:data.get('password')})});
      const value=await r.json();if(!r.ok)throw Error(value.error?.message||'初始化失败，请重试。');
      form.reset();complete();
    }catch(e){setError(msg(e));}finally{setBusy(false);}
  }
  return <><header><b>B</b> BaoTuo Media</header><main className="setup-card"><small>首次安装 · 个人创作工作站</small>
    <h1>创建唯一管理员</h1><p>请在服务器的私有终端运行以下命令取得安装码，不要转发或保存到聊天记录：</p>
    <pre>docker compose exec app python -m app.bootstrap install-code</pre>
    <p>安装码不会出现在容器日志中。创建管理员后此入口关闭；没有默认账号或密码。</p>
    <form onSubmit={submit}><fieldset disabled={busy}>
      <label>安装码<input name="code" type="password" required autoComplete="off" maxLength={128}/></label>
      <label>管理员账号<input name="username" required autoComplete="username" maxLength={80}/></label>
      <label>管理员密码<input name="password" type="password" required autoComplete="new-password" minLength={15} maxLength={128}/></label>
      <label>确认密码<input name="confirmation" type="password" required autoComplete="new-password" minLength={15} maxLength={128}/></label>
      <p>密码须为 15–128 个字符，至少 6 种不同字符，无首尾空格。</p>
      <button>{busy?'正在初始化…':'创建管理员'}</button></fieldset></form><p role="alert">{error}</p></main></>;
}

type Preferences={media_quota_mib:number;media_upload_mib:number;media_warn_percent:number;media_retain_days:number;queue_concurrency:number;keep_daily:number;keep_weekly:number;keep_monthly:number};
const fields:[keyof Preferences,string,number,number][]=[
  ['media_quota_mib','素材容量上限（MiB）',32,1048576],['media_upload_mib','单张上传上限（MiB）',1,24],
  ['media_warn_percent','容量预警百分比',1,100],['media_retain_days','未采纳 Mock 素材保留天数',1,3650],
  ['queue_concurrency','每类任务队列最大并发',1,4],['keep_daily','备份保留日数',1,365],
  ['keep_weekly','备份保留周数',1,104],['keep_monthly','备份保留月数',1,120],
];

export default function SystemSettings(){
  const [inventory,showInventory]=useState(false);
  const [value,setValue]=useState<Preferences|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  async function load(){setError('');try{setValue((await api<Preferences>('system/preferences','GET',undefined,true)).data);}catch(e){setError(msg(e));}}
  useEffect(()=>{void load();},[]);
  async function save(e:FormEvent){e.preventDefault();setBusy(true);setError('');setNotice('');try{setValue((await api<Preferences>('system/preferences','PUT',value,true)).data);setNotice('设置已保存，将用于后续请求和任务；无需重启。');}catch(e){setError(msg(e));}finally{setBusy(false);}}
  return <><section className="catalog writing settings-page"><h1>系统设置</h1>
    <p>文字创作与图片生成使用真实 AI；配置图片协议后可生图。平台改写先生成建议，人工采纳后生效。上传图片与手动编辑可用。<a href="/admin/providers">供应商与模型管理</a></p>
    {!value&&!error&&<p role="status">正在读取…</p>}{error&&<p role="alert">{error} <button onClick={()=>void load()}>重新读取</button></p>}
    {value&&<form onSubmit={save}><fieldset disabled={busy}>{fields.map(([key,label,min,max])=><label key={key}>{label}<input type="number" required min={min} max={max} step={1} value={value[key]} onChange={e=>setValue({...value,[key]:Number(e.target.value)})}/></label>)}
      <p>小主机建议并发保持 1。写作、图片和平台适配分别限制；降低限制不会中断已运行任务。</p>
      <p>保留策略只影响清理预览，不自动删除；已采纳或被正文、历史版本引用的素材继续受保护。备份保留规则用于手动执行的保留检查，不会自动定时备份。</p>
      <button>{busy?'保存中…':'保存系统设置'}</button></fieldset></form>}<p role="status">{notice}</p>
    <h2>部署与数据保护</h2><p>端口、访问域名、HTTPS 和卷路径由部署配置管理。加密主密钥不在后台显示；请按部署手册单独离线备份密钥卷，再进行配对数据备份。</p>
    <button onClick={()=>showInventory(!inventory)}>{inventory?'收起模拟数据清单':'查看历史模拟数据清单'}</button>
    {inventory&&<SimulationInventory/>}</section></>;
}
