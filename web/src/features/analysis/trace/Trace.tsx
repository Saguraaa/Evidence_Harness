import {useEffect,useMemo,useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import type {EChartsOption} from 'echarts';
import {api} from '../../../api/client';
import {Empty,Icon,Status} from '../../../components';
import {useUI} from '../../../ui';
import {Chart} from '../Chart';
import {type Event,model,duration} from '../model';

export function waterfall(rows:ReturnType<typeof model>['rows'], now:number){const base=Math.min(...rows.map(x=>x.span.started_at));return rows.map(({span},i)=>[i,span.started_at-base,Math.max(span.started_at,span.ended_at??now)-base,span.queued_at==null?-1:span.queued_at-base]);}
const colors:Record<string,string>={run:'#365c76',tool:'#5d65ad',case:'#177a77',step:'#248477',model:'#66759f',wait:'#ba7b29',session:'#8497a9'};
const actionNames:Record<string,string>={SEARCH_SUPPORT:'检索支持证据',SEARCH_COUNTER:'检索反证',RUN_METHOD_AUDIT:'审查方法',RESOLVE_CONFLICT:'解释冲突',FINAL_SYNTHESIS:'合成判断',DECOMPOSE_CLAIM:'拆解论断',DECOMPOSE_CLAIMS:'拆解论断',RETRIEVE_EVIDENCE:'检索证据',VERIFY_EVIDENCE:'核验证据',SEARCH_COUNTER_EVIDENCE:'检索反证',ANALYZE_CONFLICT:'分析冲突',CHECK_CONDITIONS:'检查适用条件',SYNTHESIZE:'合成判断',AUDIT_METHOD:'审查方法',AUDIT_DATASET:'审查数据集'};
export function Trace({events}:{events:Event[]}){
 const {rows}=useMemo(()=>model(events),[events]);const {span,run,set}=useUI();const [clock,tick]=useState(Date.now);const [full,expand]=useState(false);
 const running=rows.some(x=>!x.span.ended_at)&&!events.some(e=>e.type==='run.finished'||e.type==='run.interrupted');
 useEffect(()=>{if(running){const id=window.setInterval(()=>tick(Date.now()),250);return()=>clearInterval(id);}},[running]);
 const current=rows.find(x=>x.span.id===span)??rows.find(x=>x.span.kind==='step')??rows[0];
 useEffect(()=>expand(false),[current?.span.id]);
 const detail=useQuery({queryKey:['event',current?.ev.id,full],queryFn:()=>api.detail(current!.ev.id,full),enabled:!!current});
 if(!rows.length)return <Empty title="还没有运行轨迹">发送一条研究问题后，工具调用与证据步骤将在这里显示。</Empty>;
 const data=waterfall(rows,running?Math.max(clock,Date.now()):Math.max(...rows.map(x=>x.span.ended_at??x.span.started_at)));
 const option:EChartsOption={animation:false,grid:{top:3,bottom:26,left:12,right:12},tooltip:{confine:true,formatter:p=>{const a=Array.isArray(p)?p[0]:p;const s=rows[a.dataIndex]?.span;return s?`${duration((s.ended_at??Date.now())-s.started_at)} · ${s.relation==='inferred'?'推断关联 · ':''}排队${s.queued_at==null?'未知':'已知'}`:'';}},xAxis:{type:'value',min:0,axisLabel:{color:'#728291',formatter:(v:number)=>duration(v)},splitLine:{lineStyle:{color:'#e7edf1',type:'dashed'}}},yAxis:{type:'category',inverse:true,data:rows.map(x=>x.span.id),show:false},series:[{type:'custom',data,encode:{x:[1,2],y:0},renderItem:(_,a)=>{
  const i=Number(a.value(0));const [left,y]=a.coord([a.value(1),i]);const [right]=a.coord([a.value(2),i]);const color=rows[i].span.status==='error'?'#ad4949':colors[rows[i].span.kind];
  const queued=Number(a.value(3));const start=queued<0?Math.max(0,left-9):a.coord([queued,i])[0];
  return {type:'group',children:[{type:'rect',shape:{x:start,y:y-4,width:Math.max(0,left-start),height:8},style:{fill:queued<0?'#e1e8ed':'#aebdc9',decal:queued<0?{symbol:'rect',dashArrayX:[1,0],dashArrayY:[2,2],rotation:-Math.PI/4,color:'#8395a3'}:undefined}},{type:'rect',shape:{x:left,y:y-4,width:Math.max(3,right-left),height:8,r:2},style:{fill:color,stroke:rows[i].span.id===current?.span.id?'#0e343e':undefined,lineWidth:2}}]};
 }}]};
 const selected=detail.data?.data??{};const safeSpan=[selected.span,...(Array.isArray(selected.steps)?selected.steps:[]),...(Array.isArray(selected.closed_spans)?selected.closed_spans:[])].find(s=>s&&s.id===current.span.id);const details=safeSpan?.data??{};
 return <div className="analysis-content">
  <div className="section-heading"><div><span className="eyebrow">EXECUTION TIMELINE</span><h3>调用树与瀑布图</h3></div><span className="count">{rows.length} 个节点</span></div>
  <div className="timeline"><div className="timeline-head"><span>执行步骤</span><span>相对耗时</span></div><div className="timeline-inner"><div className="tree-rows">{rows.map(({span:s,depth})=><button key={s.id} className={`tree-row ${s.id===current.span.id?'chosen':''} ${s.relation==='inferred'?'inferred':''}`} title={`${s.label}${s.relation==='inferred'?' · 推断关联':''}`} onClick={()=>set({span:s.id})} style={{paddingLeft:9+Math.min(depth,4)*10}}><i style={{background:colors[s.kind]}}/><span>{actionNames[s.label]||s.label.replace('run_eviroute_case','科研案例工具')}</span></button>)}</div><Chart label="执行时间瀑布图" height={rows.length*27+29} option={option} onClick={value=>{if(Array.isArray(value)&&rows[Number(value[0])])set({span:rows[Number(value[0])].span.id});}}/></div></div>
  <div className="legend-line"><span><i className="solid"/> 执行</span><span><i className="striped"/> 排队未知</span><span><i className="dash"/> 推断关联</span></div>
  <div className="section-heading detail-title"><div><span className="eyebrow">STEP INSPECTOR</span><h3>步骤详情</h3></div><Status status={current.span.status}/></div>
  <div className="detail-card"><strong>{actionNames[current.span.label]||current.span.label}</strong><div className="detail-meta"><span><Icon name="clock" size={14}/> {duration(Math.max(0,(current.span.ended_at??Date.now())-current.span.started_at))}</span>{details.agent_id&&<span>{String(details.agent_id)}</span>}{details.priority!=null&&<span>优先级 {String(details.priority)}</span>}</div>
   {['reason','input','output','error','summary'].map(k=>details[k]!=null&&details[k]!==''?<div className="detail-field" key={k}><b>{{reason:'路由理由',input:'输入',output:'输出',error:'错误',summary:'摘要'}[k]}</b><div>{typeof details[k]==='string'?details[k]:JSON.stringify(details[k],null,2)}</div></div>:null)}
   {detail.error&&<p className="error">{detail.error.message}</p>}
   <details><summary>查看脱敏 JSON</summary><pre>{safeSpan?JSON.stringify(safeSpan,null,2):'正在读取详情…'}</pre><button className="text-button" onClick={()=>expand(!full)}>{full?'显示截断内容':'展开完整本地内容'}</button></details>
   {current.span.kind==='step'&&<button className="text-button" onClick={()=>set({tab:'state',run})}>查看此步状态 <Icon name="arrow" size={14}/></button>}
  </div>
 </div>;
}

