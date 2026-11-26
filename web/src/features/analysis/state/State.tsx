import {useMemo,useState} from 'react';
import type {S} from '../../../api/client';
import {useUI} from '../../../ui';
import {Empty,Icon} from '../../../components';
import {Chart} from '../Chart';
import {model,type Case,type Event,duration} from '../model';

const metrics={C:['evidence_coverage','证据覆盖'],C_v:['verified_evidence_coverage','已核验覆盖'],Q:['evidence_quality','证据质量'],Q_v:['verified_evidence_quality','已核验质量'],X:['contradiction_level','矛盾程度'],K:['condition_completeness','条件完备度'],M:['condition_match','条件匹配'],R:['decision_risk','决策风险'],U:['uncertainty','不确定性'],D_c:['claim_evidence_debt','论断证据债'],N_u:['unverified_evidence_count','未核验证据数'],N_r:['rejected_evidence_count','拒绝证据数'],H:['human_review_required','人工复核'],B:['remaining_calls','剩余调用']} as const;
type Metric=keyof typeof metrics;
export function points(c:Case,key:Metric){
 const value=(s:S['StateVector'])=>{const raw=s[metrics[key][0]];return typeof raw==='boolean'?Number(raw):typeof raw==='number'?raw:raw&&Object.keys(raw).length?Math.max(...Object.values(raw)):null;};
 if(!c.trace.length)return [];
 const [first]=c.trace;const start=Date.parse(first.timestamp)-first.latency_ms;
 return [{t:0,v:value(first.state_before),step:null,state:first.state_before},...c.trace.map(s=>({t:Date.parse(s.timestamp)-start,v:value(s.state_after),step:s.step,state:s.state_after}))];
}
export function stateChartOption(data:ReturnType<typeof points>,metric:Metric,selectedStep?:number){
 const categories=data.map(point=>point.step==null?'初始':String(point.step));
 return {
  animation:false,
  grid:{left:42,right:23,top:16,bottom:38},
  xAxis:{type:'category' as const,data:categories,boundaryGap:false,name:'步骤',nameLocation:'middle' as const,nameGap:25,axisLabel:{color:'#728291'}},
  yAxis:{type:'value' as const,min:0,axisLabel:{color:'#728291'},splitLine:{lineStyle:{color:'#e7edf1',type:'dashed' as const}}},
  tooltip:{trigger:'item' as const,confine:true},
  series:[{type:'line' as const,name:metrics[metric][1],step:'end' as const,connectNulls:false,showSymbol:true,symbolSize:8,itemStyle:{color:'#147b71'},lineStyle:{width:2.5},
   data:data.map((point,index)=>({value:[categories[index],point.v],name:`${point.step==null?'初始':`步骤 ${point.step}`} · ${duration(point.t)}${point.v==null?' · 未知':''}`,step:point.step,symbolSize:point.step!=null&&point.step===selectedStep?13:8})),
  }],
 };
}
export function StateChart({events}:{events:Event[]}){
 const {cases,rows}=useMemo(()=>model(events),[events]);const [metric,setMetric]=useState<Metric>('C');const [caseId,setCase]=useState('');const {span,set}=useUI();
 const selected=rows.find(x=>x.span.id===span)?.span;
 const parent=rows.find(x=>x.span.id===selected?.parent_span_id)?.span;
 const c=cases.find(x=>x.case_id===(parent?.data?.case_id??selected?.data?.case_id??caseId))??cases[0];
 if(!c)return <Empty icon="state" title="等待案例状态">案例数据拉取后将显示每一步的状态变化。未知值不会补为零。</Empty>;
 const data=points(c,metric);const current=data.find(x=>x.step===selected?.data?.step)??data.at(-1);
 const jump=(step:number|null)=>{const parent=rows.find(x=>x.span.data?.case_id===c.case_id);const row=rows.find(x=>x.span.parent_span_id===parent?.span.id&&x.span.data?.step===step);if(row)set({span:row.span.id});};
 return <div className="analysis-content"><div className="section-heading"><div><span className="eyebrow">STATE VECTOR</span><h3>状态向量阶梯图</h3></div><span className="count">{c.trace.length} 步</span></div>
 {cases.length>1&&<select aria-label="案例" value={c.case_id} onChange={e=>{set({span:''});setCase(e.target.value);}}>{cases.map(c=><option key={c.case_id}>{c.case_id}</option>)}</select>}
 <div className="metrics">{(Object.keys(metrics) as Metric[]).map(k=><button key={k} className={k===metric?'selected':''} title={metrics[k][1]} onClick={()=>setMetric(k)}>{k}</button>)}</div>
 <div className="detail-card state-card"><b>{metrics[metric][1]}</b><Chart label={metrics[metric][1]+'阶梯图'} height={220} option={stateChartOption(data,metric,typeof selected?.data?.step==='number'?selected.data.step:undefined)} onClick={d=>{if(d&&typeof d==='object'&&'step' in d)jump(d.step as number|null);}}/>
 <div className="state-points">{data.map(x=><button key={x.step??'start'} title={x.v==null?'未知':String(x.v)} className={`${x.v==null?'unknown':''} ${x===current?'chosen':''}`} disabled={x.step==null} onClick={()=>jump(x.step)}>{x.step??'初始'} · {x.v??'未知'}</button>)}</div></div>
 {metric==='D_c'&&current&&<div className="detail-card"><strong>按论断分解 · {current.step==null?'初始':`步骤 ${current.step}`}</strong>{Object.entries(current.state.claim_debt_breakdown??{}).map(([id,d])=><details key={id}><summary>{id} · {d.debt??'未知'}</summary><div className="detail-meta">E {d.evidence_gap??'未知'} · V {d.verification_gap??'未知'} · K {d.condition_gap??'未知'} · X {d.conflict_gap??'未知'}</div></details>)}</div>}
 {selected?.kind==='step'&&<button className="text-button" onClick={()=>set({tab:'trace'})}>定位到瀑布图 <Icon name="arrow" size={14}/></button>}</div>;
}
