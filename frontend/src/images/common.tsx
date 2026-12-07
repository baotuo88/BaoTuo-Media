import {useEffect,useState} from 'react';
import {api,msg} from '../writing/shared';
export const home='/admin/images';
export const file=(id:string,thumb=false)=>`/api/v1/images/assets/${id}/file${thumb?'?thumb=true':''}`;
export const detail=(id:string)=>`${home}/library?id=${id}`;
export const purpose:Record<string,string>={cover:'文章封面',body:'正文配图',social:'社交配图',poster:'海报',thumbnail:'缩略图',custom:'自定义'};
export const call=<T,>(path:string,method='GET',body?:unknown)=>api<T>('images/'+path,method,body,true).then(r=>r.data);
export function useItem<T>(path:string){const [seq,bump]=useState(0),[data,set]=useState<T|null>(null),[err,fail]=useState('');useEffect(()=>{let live=true;fail('');call<T>(path).then(x=>{if(live)set(x);}).catch(e=>{if(live)fail(msg(e));});return()=>{live=false;};},[seq,path]);return {data,err,refresh:()=>bump(x=>x+1)};}
export type Model={model_id:string|null;provider_id:string|null;provider:string;model:string;sizes:string[];negative:boolean;max_count:number;default:boolean;ready:boolean;unavailable_reason:string|null;image_protocol:string|null;qualities:string[];formats:string[]};
export type Params={prompt:string;negative:string;size:string;style:string;count:number;purpose:string;model_id:string|null;provider_id:string|null;parent_id?:string|null;mode?:'mock'|'provider';request_id?:string;charge_confirmed?:boolean;quality?:string|null;output_format?:string|null;plan_id?:string;plan_item?:number};
export type Job={id:string;params:Params;route:Model;assets:string[];status:string;error_message:string;created_at:string;retry_of:string|null;mode:'mock'|'provider';can_recover:boolean;items:{index:number;asset_id:string|null;error_code:string|null}[];input_tokens:number|null;output_tokens:number|null;total_tokens:number|null};
export type Asset={id:string;original_name:string;category:string;tags:string[];source_type:string;adopted_at:string|null;favorite:boolean;width:number;height:number;mime_type:string;size_bytes:number;sha256:string;job_id:string|null;created_at:string};
