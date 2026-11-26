import {useEffect,useMemo,useRef,useState} from 'react';
import {useMutation,useQuery,useQueryClient} from '@tanstack/react-query';
import cytoscape,{type ElementDefinition} from 'cytoscape';
import {api,type S} from '../../../api/client';
import {Empty,Icon} from '../../../components';
import {useUI} from '../../../ui';
import {record} from '../model';

const labels={Answer:'回答',Claim:'论断',Excerpt:'证据片段',Source:'资料来源',Step:'核验步骤'};
const colors={Answer:'#425b75',Claim:'#645ba2',Excerpt:'#1b8175',Source:'#3276a3',Step:'#9b672f'};
const edges:Record<string,string>={excerpt_of:'源自',supports:'支持',refutes:'反驳',conditional:'条件支持',condition_mismatch:'条件不匹配',cites:'引用',verified_by:'推断核验',similar:'相似待确认'};
export function elements(g:S['Graph']):ElementDefinition[]{return [...(g.nodes??[]).map(n=>({data:{id:n.id,label:n.label.length>19?n.label.slice(0,18)+'…':n.label,kind:n.kind,color:colors[n.kind],category:labels[n.kind]}})),...(g.edges??[]).map(e=>({data:{id:`${e.kind}|${e.source}|${e.target}`,source:e.source,target:e.target,kind:e.kind,label:edges[e.kind]??e.kind}}))];}
export function GraphView(){
 const {run,task,focus,select}=useUI();const [scope,setScope]=useState<'run'|'workspace'>('run');const [selected,setSelected]=useState('');const el=useRef<HTMLDivElement>(null);const client=useQueryClient();
 const query=useQuery({queryKey:['graph',scope,scope==='run'?run:task],queryFn:()=>scope==='run'?api.snapshot(run):api.graph(task),enabled:!!(scope==='run'?run:task)});
 const graph=query.data;const hasNodes=!!graph?.nodes?.length;
 const contents=useMemo(()=>graph?elements(graph):[],[graph]);
 useEffect(()=>{if(!el.current||!contents.length)return;const cy=cytoscape({container:el.current,elements:contents,layout:{name:'breadthfirst',directed:true,padding:24,spacingFactor:1.25},minZoom:.15,maxZoom:2.5,style:[
 {selector:'node',style:{'background-color':'data(color)',label:'data(label)',color:'#233947','font-size':10,'text-margin-y':5,'text-valign':'bottom',width:21,height:21}},
 {selector:'node:selected',style:{'border-color':'#073c44','border-width':3}},
 {selector:'edge',style:{'curve-style':'bezier','line-color':'#a4b4c0','target-arrow-color':'#a4b4c0','target-arrow-shape':'triangle',width:1.2}},
 {selector:'edge[kind="similar"], edge[kind="verified_by"]',style:{'line-style':'dashed'}},
 {selector:'edge[kind="refutes"], edge[kind="condition_mismatch"]',style:{'line-color':'#b26c50','target-arrow-color':'#b26c50'}},
 ]});cy.on('tap','node',e=>setSelected(e.target.id()));const ro=new ResizeObserver(()=>{cy.resize();});ro.observe(el.current);return()=>{ro.disconnect();cy.destroy();};},[contents]);
 const confirm=useMutation({mutationFn:(edge:NonNullable<S['Graph']['edges']>[number])=>api.equivalent(task,{contract_version:"1.0",first:edge.source,second:edge.target}),onSuccess:()=>client.invalidateQueries({queryKey:['graph','workspace',task]})});
 const nodes=graph?.nodes??[];const node=nodes.find(n=>n.id===selected)??nodes.find(n=>n.kind==='Excerpt')??nodes[0];const data=node?.data??{};const note=record(data.provenance).verification_note;
 const linkRun=async()=>{if(!data.span_id)return;const id=String(data.run_id??run);if(id!==run){const row=await api.run(id);select(task,row.conversation_id,id);}focus(id,String(data.span_id));};
 const url=typeof data.url==='string'&&/^https?:\/\//i.test(data.url)?data.url:null;
 return <div className="analysis-content"><div className="section-heading"><div><span className="eyebrow">EVIDENCE RELATIONSHIPS</span><h3>资料图谱</h3></div>{graph&&<span className="count">{nodes.length} 节点</span>}</div>
 <div className="segmented"><button className={scope==='run'?'active':''} onClick={()=>{setSelected('');setScope('run');}}>本轮快照</button><button className={scope==='workspace'?'active':''} onClick={()=>{setSelected('');setScope('workspace');}}>工作区累积</button></div>
 {hasNodes?<><div className="network" ref={el} aria-label="资料关系网络"/><div className="legend-line graph-legend">{Object.entries(labels).map(([kind,label])=><span key={kind}><i style={{background:colors[kind as keyof typeof colors]}}/>{label}</span>)}</div><label className="node-select">检查节点<select value={node?.id??''} onChange={e=>setSelected(e.target.value)}>{nodes.map(n=><option value={n.id} key={n.id}>{labels[n.kind]} · {n.label}</option>)}</select></label></>:<Empty icon="graph" title={query.isPending?'正在加载图谱':'暂无资料节点'}>{query.error?.message??'当前还没有可展示的案例账本。'}</Empty>}
 {node&&<div className="detail-card"><span className="eyebrow">{labels[node.kind]}</span><h4>{node.label}</h4>{!!data.source_id&&<div className="detail-meta">Source ID · {String(data.source_id)}</div>}{!!data.quote&&<blockquote>{String(data.quote)}</blockquote>}{node.kind==='Excerpt'&&<><div className="detail-meta">页码 {String(data.page??'未知')} · 章节 {String(data.section??'未知')}</div><div className="detail-meta">立场 {String(data.stance??'未知')} · 核验 {String(data.verification_status??'未知')}</div>{!!note&&<p>{String(note)}</p>}</>}{!!data.span_id&&<button className="text-button" onClick={()=>void linkRun()}>定位核验步骤（推断） <Icon name="arrow" size={14}/></button>}{url&&<a className="text-button" href={url} target="_blank" rel="noreferrer">打开原文 <Icon name="external" size={14}/></a>}
 <div className="graph-relations">{(graph?.edges??[]).filter(e=>e.source===node.id||e.target===node.id).map(e=>{const other=nodes.find(n=>n.id===(e.source===node.id?e.target:e.source));return <div key={`${e.source}${e.target}${e.kind}`}><span>{edges[e.kind]??e.kind} · <button className="text-button" onClick={()=>other&&setSelected(other.id)}>{other?.label}</button></span>{scope==='workspace'&&e.kind==='similar'&&<button className="small-button" onClick={()=>confirm.mutate(e)} disabled={confirm.isPending}>确认等价</button>}</div>;})}</div>{confirm.error&&<p role="alert" className="error">{confirm.error.message}</p>}</div>}</div>;
}

