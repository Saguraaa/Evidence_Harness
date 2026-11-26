import type {S} from '../../api/client';
export type Span=S['Span'];export type Event=S['Event'];export type Case=S['CaseSnapshot'];
export function record(value:unknown):Record<string,unknown>{return value&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:{};}
export function payload(ev:Event){ const envelope=record(ev.data?.payload);return {...envelope,...record(envelope.data)}; }
export function text(row:Record<string,unknown>):string{for(const key of ['content','text','delta','answer','message','output']){const v=row[key];if(typeof v==='string')return v;if(v&&typeof v==='object'){const part=text(record(v));if(part)return part;}}return '';}
export function model(events:Event[]){
 const latest=new Map<string,{span:Span;ev:Event}>();const cases:Case[]=[];
 for(const ev of events){const data=ev.data??{};const spans=[...(data.span?[data.span]:[]),...(Array.isArray(data.steps)?data.steps:[]),...(Array.isArray(data.closed_spans)?data.closed_spans:[])];for(const raw of spans){const span=raw as Span;latest.set(span.id,{span,ev});}if(ev.type==='case.fetched'&&data.snapshot)cases.push(data.snapshot as Case);}
 const values=[...latest.values()];const flattened:({span:Span;ev:Event;depth:number})[]=[];
 const visit=(id?:string,depth=0)=>{for(const x of values.filter(x=>(x.span.parent_span_id||undefined)===id)){flattened.push({...x,depth});visit(x.span.id,depth+1);}};visit();
 return {rows:flattened,cases};
}
export function badge(events:Event[]){const cases=events.filter(e=>e.type==='case.fetched').map(e=>e.data?.snapshot as Case);const matched=new Set(cases.map(c=>c.case_id));const bad=new Set(events.filter(e=>e.type==='case.unreachable').map(e=>e.data?.case_id));const terminal=events.some(e=>e.type==='run.finished'||e.type==='run.interrupted');const running=events.some(e=>e.type==='case.detected'&&!matched.has(String(e.data?.case_id))&&!bad.has(e.data?.case_id))||(!terminal&&model(events).rows.some(x=>x.span.kind==='case'&&x.span.status==='running'));
 if(running)return '检索中';if(bad.size)return '不可达';if(cases.length){const n=cases.reduce((a,c)=>a+c.evidence.length,0);return n?`+${n} 证据`:'零命中';}return '';}
export function duration(ms:number){return ms<1000?`${Math.round(ms)} ms`:`${(ms/1000).toFixed(2)} s`;}
