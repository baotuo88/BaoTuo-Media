import {useRef,useState} from 'react';
import {ApiError,msg,State,useRows} from '../writing/shared';
import {call,detail,file,type Asset} from './common';

type Design={title:string;subtitle:string;size:string;font:string;title_size:number;subtitle_size:number;margin:number;spacing:number;position:string;align:string;fit:string;text_color:string;background_color:string;panel_color:string;panel_opacity:number;output_format:string};
type Preview={image_base64:string;mime_type:string;sha256:string;source_sha256:string;width:number;height:number;layout:{font_name:string}};
type Pending={body:{request_id:string;design:Design;preview_sha256:string};asset?:Asset};
const defaults:Design={title:'封面标题',subtitle:'',size:'1200x630',font:'sans',title_size:72,subtitle_size:32,margin:64,spacing:12,position:'bottom',align:'left',fit:'cover',text_color:'#ffffff',background_color:'#172d27',panel_color:'#000000',panel_opacity:60,output_format:'png'};

export default function Cover({asset,onSaved}:{asset:Asset;onSaved:()=>void}){
 const key='bt-cover:'+asset.id;
 const [initial]=useState(()=>{try{const raw=sessionStorage.getItem(key);if(!raw)return {saved:null,error:''};const v=JSON.parse(raw);if(!v?.body?.request_id||!v.body.design||!v.body.preview_sha256)throw Error();return {saved:v as Pending,error:''};}catch{return {saved:null,error:'封面本地恢复记录不可用，请先核对素材库中的衍生图片。'}}});
 const [saved,S]=useState<Pending|null>(initial.saved),[design,D]=useState<Design>(initial.saved?.body.design||defaults),[preview,P]=useState<Preview|null>(null),[busy,B]=useState(false),[error,E]=useState(initial.error);
 const [blocked,block]=useState(initial.error);
 const gate=useRef(false),fonts=useRows<{id:string;name:string;ready:boolean;reason:string|null}>('images/covers/fonts',true);
 const unresolved=!!saved&&!saved.asset;
 const chosen=fonts.rows.find(f=>f.id===design.font);
 function edit(p:Partial<Design>){D(d=>({...d,...p}));P(null)}
 function remember(p:Pending){sessionStorage.setItem(key,JSON.stringify(p));S(p)}
 async function inspect(){if(gate.current)return;gate.current=true;B(true);E('');P(null);try{P(await call<Preview>('covers/'+asset.id+'/preview','POST',design));}catch(e){E(msg(e));}finally{gate.current=false;B(false)}}
 async function save(p:Pending){if(gate.current)return;gate.current=true;B(true);E('');try{remember(p);const next=await call<Asset>('covers/'+asset.id+'/save','POST',p.body);remember({...p,asset:next});P(null);onSaved();}catch(e){if(e instanceof ApiError&&e.status>=400&&e.status<500&&e.status!==408){sessionStorage.removeItem(key);S(null);P(null)}E(msg(e));}finally{gate.current=false;B(false)}}
 return <details><summary>封面文字排版（本地）</summary><section aria-label="封面排版工作台"><h2>原图上排版标题与副标题</h2><p>本地绘制，不调用 AI、不产生模型费用。不覆盖原图、不自动采纳或替换文章封面。每次修改参数后请重新预览。</p>
 <State {...fonts} empty={!fonts.rows.length}/>{fonts.rows.filter(f=>!f.ready).map(f=><p key={f.id}>{f.name}：{f.reason}</p>)}
 <form onSubmit={e=>{e.preventDefault();void inspect()}}><fieldset disabled={busy||unresolved||!!blocked}>
 <label>封面标题<textarea aria-label="封面标题" required rows={2} maxLength={120} value={design.title} onChange={e=>edit({title:e.target.value})}/></label>
 <label>封面副标题<textarea aria-label="封面副标题" rows={2} maxLength={180} value={design.subtitle} onChange={e=>edit({subtitle:e.target.value})}/></label>
 <div className="fields"><label>封面尺寸<select aria-label="封面尺寸" value={design.size} onChange={e=>edit({size:e.target.value})}>{['1200x630','1080x1080','1080x1440','1920x1080'].map(x=><option key={x}>{x}</option>)}</select></label>
 <label>封面字体<select aria-label="封面字体" value={design.font} onChange={e=>edit({font:e.target.value})}>{fonts.rows.map(f=><option key={f.id} value={f.id} disabled={!f.ready}>{f.name}{f.ready?'':'（不可用）'}</option>)}</select></label>
 {([['title_size','标题字号',16,160],['subtitle_size','副标题字号',12,80],['margin','安全留白',24,160],['spacing','行间距',0,40],['panel_opacity','文字底板不透明度（%）',0,90]] as const).map(([k,label,min,max])=><label key={k}>{label}<input type="number" required min={min} max={max} value={design[k]} onChange={e=>edit({[k]:Number(e.target.value)})}/></label>)}
 <label>文字位置<select aria-label="文字位置" value={design.position} onChange={e=>edit({position:e.target.value})}><option value="top">顶部</option><option value="center">中部</option><option value="bottom">底部</option></select></label>
 <label>文字对齐<select aria-label="文字对齐" value={design.align} onChange={e=>edit({align:e.target.value})}><option value="left">左对齐</option><option value="center">居中</option></select></label>
 <label>原图适配<select aria-label="原图适配" value={design.fit} onChange={e=>edit({fit:e.target.value})}><option value="cover">居中裁切铺满</option><option value="contain">完整保留，空白填底色</option></select></label>
 {([['text_color','文字颜色'],['background_color','留白底色'],['panel_color','文字底板颜色']] as const).map(([k,label])=><label key={k}>{label}<input type="color" value={design[k]} onChange={e=>edit({[k]:e.target.value})}/></label>)}
 <label>封面文件格式<select aria-label="封面文件格式" value={design.output_format} onChange={e=>edit({output_format:e.target.value})}><option value="png">PNG</option><option value="jpeg">JPEG</option></select></label></div>
 <p>标题和副标题各最多 4 行；按文字宽度换行，也可手动换行。溢出或缺少字形会报错，不自动缩小字号或隐藏文字。导出为不透明图片。</p>
 <button disabled={!chosen?.ready}>预览封面排版</button></fieldset></form>
 {preview&&<section aria-label="封面对照预览"><div className="fields"><figure><img className="asset-full" src={file(asset.id)} alt="封面原图"/><figcaption>原图（不会覆盖）</figcaption></figure><figure><img className="asset-full" src={'data:'+preview.mime_type+';base64,'+preview.image_base64} alt="封面排版预览"/><figcaption>{preview.width}×{preview.height} · {preview.layout.font_name}</figcaption></figure></div><button disabled={busy||unresolved||!!blocked} onClick={()=>void save({body:{request_id:crypto.randomUUID(),design,preview_sha256:preview.sha256}})}>保存为新封面（不覆盖原图）</button></section>}
 {unresolved&&<p role="status">上次保存结果尚未确认，请先恢复原请求。<button disabled={busy} onClick={()=>void save(saved!)}>查询或重试封面保存</button></p>}
 {saved?.asset&&<section aria-label="已保存封面"><h3>已保存独立封面素材</h3><img className="asset-thumb" src={file(saved.asset.id,true)} alt="已保存封面预览"/><div className="actions"><a href={detail(saved.asset.id)}>查看封面与来源</a><a href={file(saved.asset.id)+'?download=true'}>下载封面</a><button disabled={busy||!!saved.asset.adopted_at} onClick={async()=>{if(gate.current)return;gate.current=true;B(true);try{const next=await call<Asset>('assets/'+saved.asset!.id,'PATCH',{adopt:true});remember({...saved,asset:next});onSaved()}catch(e){E(msg(e))}finally{gate.current=false;B(false)}}}>{saved.asset.adopted_at?'封面已采纳':'人工采纳此封面'}</button></div><p>采纳后，在文章编辑器的“文章配图”中选择该封面；原文章不会自动改变。</p></section>}
 {blocked&&<button onClick={()=>{if(!confirm("已核对素材库中的封面记录？这只清除损坏的本地记录，不删除素材或重新保存。"))return;try{sessionStorage.removeItem(key);S(null);block("");E("")}catch(e){E(msg(e))}}}>已核对素材，清除损坏的本地记录</button>}
 <p role="alert">{error}</p></section></details>;
}
