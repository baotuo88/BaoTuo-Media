import {useEffect,useState} from 'react';
import {api,msg,Pages} from './writing/shared';

const kinds={jobs:'模拟任务',candidates:'模拟选题与标题',assets:'模拟图片及衍生图',documents:'关联文章（需核查）',platform_drafts:'关联平台稿（需核查）',runs:'模拟调用记录'};
type Kind=keyof typeof kinds;
type Reference={kind:string;id:string;label:string};
type Entry={id:string;label:string;evidence:string;caution:string;reference_count:number;references:Reference[];references_more:boolean};
type Report={generated_at:string;counts:Record<Kind,number>;kind:Kind;page:number;more:boolean;entries:Entry[];notice:string;read_only:boolean};

export default function SimulationInventory(){
  const [kind,setKind]=useState<Kind>('jobs'),[page,setPage]=useState(1),[report,setReport]=useState<Report|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(false),[revision,refresh]=useState(0);
  useEffect(()=>{let live=true;setLoading(true);setError('');setReport(null);
    api<Report>('system/simulation-inventory?kind='+kind+'&page='+page,'GET',undefined,true).then(r=>{if(live)setReport(r.data);}).catch(e=>{if(live)setError(msg(e));}).finally(()=>{if(live)setLoading(false);});
    return()=>{live=false;};
  },[kind,page,revision]);
  function download(){if(!report)return;const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='simulation-inventory-'+kind+'-page-'+page+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);}
  return <section aria-label="历史模拟数据清单"><h2>历史模拟数据清单（只读）</h2>
    <p>先核对，再确认清理。此页面不会删除或隐藏任何数据，也不会执行生成任务。</p>
    <label>清单类别<select value={kind} onChange={e=>{setKind(e.target.value as Kind);setPage(1);}}>{Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
    <button disabled={loading} onClick={()=>refresh(x=>x+1)}>刷新清单</button>
    {loading&&<p role="status">正在读取服务器数据…</p>}{error&&<p role="alert">{error}</p>}
    {report&&<><p>{report.notice}</p><p>读取时间：{new Date(report.generated_at).toLocaleString()}</p>
      <ul>{Object.entries(kinds).map(([k,v])=><li key={k}>{v}：{report.counts[k as Kind]}</li>)}</ul>
      <p>不同类别存在关联，数量不能相加当作可删除数量。每条最多展示 20 个引用，完整范围需在清理前再次核对。</p>
      {!report.entries.length&&<p>本页没有匹配数据。</p>}
      {report.entries.map(row=><article className="candidate" key={row.id}><h3>{row.label}</h3><p style={{overflowWrap:'anywhere'}}>编号：{row.id}</p><p>{row.evidence}</p><p>{row.caution}</p>
        <p>已知关联记录：{row.reference_count}</p><ul>{row.references.map((r,i)=><li key={i} style={{overflowWrap:'anywhere'}}>{r.label} · {r.kind} · {r.id}</li>)}</ul>
        {row.references_more&&<p>还有更多引用，不能依据本页执行删除。</p>}</article>)}
      <Pages page={page} set={setPage} more={report.more}/><button onClick={download}>下载本页清单 JSON</button>
    </>}
  </section>;
}
