import {api} from '../writing/shared';
export const root='/admin/platform';
export const call=<T,>(path:string,method='GET',body?:unknown)=>api<T>('platform/'+path,method,body,true).then(r=>r.data);
export type Profile={platform_key:string;display_name:string;publish_url:string;capabilities:Record<string,any>;constraints_json:Record<string,any>};
export type Pic={asset_id:string;purpose:string;caption:string;sha256?:string;position?:number};
export type Item={id:string;title:string;platform:string;status:string;adaptation_version:number;source_id:string;source_version:number;updated_at:string};
export type Detail=Item&{body:string;summary:string;tags:string[];images:Pic[];platform_options:{ai_job_id?:string;hashtags?:string[];mock?:boolean;seo?:string;adapted_at?:string};source_snapshot:{title:string;body:string;hash:string;images:Pic[];legacy?:boolean}};
export type Job={id:string;status:string;error_message:string|null;payload:{draft_id:string}};
export const labels:Record<string,string>={draft:'草稿',adapting:'适配中',adapted:'已适配',reviewing:'审核中',approved:'已审核',exported:'已导出',published:'已手动发布',failed:'失败',queued:'排队中',running:'执行中',success:'完成',cancelled:'已取消'};
export const href=(id:string)=>root+'?draft='+encodeURIComponent(id);
export async function download(d:Item,fmt:string){return attachment(`drafts/${d.id}/export/${fmt}`,{base_version:d.adaptation_version},`${d.platform}-${d.id}-v${d.adaptation_version}.${fmt}`)}
export async function downloadBatch(ds:Item[]){return attachment('exports',{drafts:ds.map(d=>({id:d.id,base_version:d.adaptation_version}))},'platform-drafts.zip')}
async function attachment(path:string,body:unknown,name:string){
  const csrf=await api<{token:string}>('auth/csrf','GET',undefined,true);
  const r=await fetch(`/api/v1/platform/${path}`,{method:'POST',headers:{'X-CSRF-Token':csrf.data.token,'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!r.ok)throw Error((await r.json()).error.message);const url=URL.createObjectURL(await r.blob()); const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
}
