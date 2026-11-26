import {create} from 'zustand';
export type Tab='trace'|'state'|'graph';
interface UI {task:string; cv:string; run:string; span:string; page:'chat'|'perf'; tab:Tab; panels:Record<string,boolean>; hidden:Record<string,boolean>; select:(task:string,cv?:string,run?:string)=>void; focus:(run:string,span?:string,tab?:Tab)=>void; panel:(run:string,open:boolean)=>void; auto:(run:string)=>void; set:(patch:Partial<UI>)=>void;}
export const useUI=create<UI>((set,get)=>({task:globalThis.localStorage?.getItem('er-task')||'',cv:globalThis.localStorage?.getItem('er-cv')||'',run:'',span:'',page:'chat',tab:'trace',panels:{},hidden:{},
 select:(task,cv='',run='')=>{globalThis.localStorage?.setItem('er-task',task);globalThis.localStorage?.setItem('er-cv',cv);set({task,cv,run,span:'',page:'chat'});},
 focus:(run,span='',tab='trace')=>set(s=>({run,span,tab,panels:{...s.panels,[run]:true}})),
 panel:(run,open)=>set(s=>({panels:{...s.panels,[run]:open},hidden:open?s.hidden:{...s.hidden,[run]:true}})),
 auto:run=>{const s=get();if(!s.hidden[run]&&!s.panels[run])set({panels:{...s.panels,[run]:true}});},set:patch=>set(patch),
}));

