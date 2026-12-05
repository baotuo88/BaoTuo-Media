import {useCallback,useEffect,useState} from 'react';

export const root='/admin/writing';
export const tasks:Record<string,string>={ideas:'选题生成',titles:'标题生成与改写',plan:'内容策划',outline:'大纲生成',long:'长文写作',short:'短文写作',continue:'续写',section:'分段生成',expand:'扩写',shorten:'缩写',polish:'润色',rewrite:'改写',correct:'纠错',tone:'调整语气',summary:'摘要',lead:'导语',seo:'SEO 优化',check:'内容检查'};
export const msg=(e:unknown)=>e instanceof Error?e.message:'操作失败，请重试。';
export class ApiError extends Error {status:number;constructor(message:string,status:number){super(message);this.status=status;}}
export async function api<T>(path:string, method='GET',body?:unknown, external=false):Promise<{data:T;more?:boolean}>{
  const headers:Record<string,string>={};
  if(method!=='GET'){
    const c=await fetch('/api/v1/auth/csrf',{cache:'no-store'});
    if(c.status===401){location.assign('/login');throw Error('会话已过期');}
    if(!c.ok)throw Error('无法校验登录状态。');headers['X-CSRF-Token']=(await c.json()).data.token;
    if(body!==undefined)headers['Content-Type']='application/json';
  }
  const r=await fetch('/api/v1/'+(external?'':'writing/')+path,{method,headers,cache:'no-store',body:body===undefined?undefined:JSON.stringify(body)});
  if(r.status===401){location.assign('/login');throw Error('会话已过期');}
  const json=await r.json();if(!r.ok)throw new ApiError(json.error?.message||'请求失败',r.status);return json;
}
export function useRows<T>(path:string,external=false){
  const [seq,bump]=useState(0),[rows,set]=useState<T[]>([]),[loading,load]=useState(true),[error,fail]=useState(''),[more,setMore]=useState(false);
  const refresh=useCallback(()=>bump(x=>x+1),[]);
  useEffect(()=>{let live=true;load(true);fail('');api<T[]>(path,'GET',undefined,external).then(r=>{if(live){set(r.data);setMore(!!r.more);}}).catch(e=>{if(live)fail(msg(e));}).finally(()=>{if(live)load(false);});return()=>{live=false;};},[path,seq,external]);
  return {rows,loading,error,more,refresh};
}
export function State({loading,error,empty}:{loading:boolean;error:string;empty:boolean}){return error?<p role="alert">{error}</p>:loading?<p role="status">正在读取…</p>:empty?<p className="empty">暂无记录</p>:null;}
export function Pages({page,set,more}:{page:number;set:(n:number)=>void;more:boolean}){return <div className="actions"><button disabled={page===1} onClick={()=>set(page-1)}>上一页</button><small>第 {page} 页</small><button disabled={!more} onClick={()=>set(page+1)}>下一页</button></div>;}
export type Template={id:string;template_key:string;name:string;version:number;category:string;system_prompt:string;user_template:string;variables:string[];is_active:boolean};
export type Job={id:string;task:string;status:string;mode:'mock'|'provider';result:string|null;error_message:string|null;created_at:string;document_id:string|null;route:{provider:string;model:string};key:string;version:number;input_tokens:number|null;output_tokens:number|null;latency_ms:number|null};
export const jobError=(code:string|null)=>code?({upstream_auth:'供应商拒绝凭据，请检查密钥和模型权限。',upstream_limit:'供应商限流或额度不足，请核对后再创建新任务。',upstream_timeout:'供应商响应超时，可能已计费。请先核对供应商记录。',timeout:'生成超时，请检查调用记录。',upstream_network:'连接供应商失败，请检查网络；请求可能已被接收。',invalid_output:'模型返回的内容格式不符合任务要求，请调整模型或模板。',invalid_upstream_response:'供应商返回格式不兼容，请检查模型与协议。',configuration_changed:'排队期间模型配置已改变，请确认后重新生成。',model_unavailable:'所选模型已停用或删除，请重新选择。',endpoint_not_allowed:'请在部署配置中允许该供应商地址。',key_missing:'供应商未设置密钥。',key_decryption_failed:'供应商密钥无法解密，请检查配置。',worker_interrupted:'服务中断，任务未自动重试。请核对供应商记录后再生成。',generation_failed:'生成失败，请检查模型和调用记录。',cancelled:'任务已取消。'} as Record<string,string>)[code]||'生成失败：'+code:'';
export type Draft={id:string;current_version:number;title:string;summary:string|null;body_markdown:string;tags:string[];status:string};
export const editor=(id:string)=>`${root}/editor?id=${encodeURIComponent(id)}`;
