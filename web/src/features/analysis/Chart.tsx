import {useEffect,useRef} from 'react';
import * as echarts from 'echarts/core';
import {CustomChart,LineChart,ScatterChart} from 'echarts/charts';
import {GridComponent,TooltipComponent,DataZoomComponent,LegendComponent} from 'echarts/components';
import {CanvasRenderer} from 'echarts/renderers';
import type {EChartsOption} from 'echarts';
echarts.use([CustomChart,LineChart,ScatterChart,GridComponent,TooltipComponent,DataZoomComponent,LegendComponent,CanvasRenderer]);
export function Chart({option,onClick,height,label}:{option:EChartsOption;onClick?:(data:unknown)=>void;height:number;label:string}){
 const el=useRef<HTMLDivElement>(null);const chart=useRef<echarts.EChartsType|null>(null);
 useEffect(()=>{const target=el.current!;const instance=echarts.init(target);chart.current=instance;const observer=new ResizeObserver(()=>instance.resize());observer.observe(target);return()=>{observer.disconnect();instance.dispose();chart.current=null;};},[]);
 useEffect(()=>{const instance=chart.current!;instance.resize();instance.setOption(option,true);const click=(event:{data?:unknown})=>onClick?.(event.data);instance.on('click',click);return()=>{instance.off('click',click);};},[option,onClick]);
 return <div ref={el} style={{height,width:'100%'}} role="img" aria-label={label}/>;
}
