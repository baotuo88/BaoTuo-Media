import {useEffect,useState} from 'react';
import {call,labels} from '../platform/common';
import {msg} from '../writing/shared';
export const root='/admin/operations';
export const states={...labels,submitted:'待审核',rejected:'已驳回',changes_requested:'要求修改',withdrawn:'已撤回',ready:'暂未发布',deleted:'已删除'} as Record<string,string>;
export const actions:Record<string,string>={submit:'提交审核',start:'开始审核',approve:'审核通过',reject:'驳回',revise:'要求修改',withdraw:'撤回审核',return:'退回编辑'};
export const stamp=(v:string|null)=>v?new Date(v).toLocaleString():'未记录';
export const local=(v:string)=>{const d=new Date(v);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)};
export type Rec={id:string;platform_draft_id:string;revision_number:number|null;metrics_json:{platform?:string};status:string;published_url:string|null;published_at:string|null;notes:string;platform?:string;revision_content?:{title:string;body:string}|null};
export function useDetail<T>(path:string){const [value,S]=useState<T>(),[seq,B]=useState(0),[error,E]=useState('');useEffect(()=>{let live=true;E('');call<T>(path).then(x=>{if(live)S(x)}).catch(e=>{if(live)E(msg(e))});return()=>{live=false}},[path,seq]);return {value,error,refresh:()=>B(x=>x+1)}}
