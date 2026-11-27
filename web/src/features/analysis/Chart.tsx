import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { CustomChart, LineChart, ScatterChart } from 'echarts/charts';
import {
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  LegendComponent,
  MarkLineComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsOption } from 'echarts';
echarts.use([
  CustomChart,
  LineChart,
  ScatterChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  LegendComponent,
  MarkLineComponent,
  CanvasRenderer,
]);
export function Chart({
  option,
  onClick,
  onHover,
  height,
  label,
}: {
  option: EChartsOption;
  onClick?: (data: unknown) => void;
  // data of the hovered item, or undefined once the pointer leaves the chart
  onHover?: (data: unknown) => void;
  height: number;
  label: string;
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.EChartsType | null>(null);
  useEffect(() => {
    const target = el.current!;
    const instance = echarts.init(target);
    chart.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(target);
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);
  useEffect(() => {
    const instance = chart.current!;
    instance.resize();
    instance.setOption(option, true);
    const click = (event: { data?: unknown }) => onClick?.(event.data);
    const over = (event: { data?: unknown }) => onHover?.(event.data);
    const out = () => onHover?.(undefined);
    instance.on('click', click);
    instance.on('mouseover', over);
    instance.on('globalout', out);
    return () => {
      instance.off('click', click);
      instance.off('mouseover', over);
      instance.off('globalout', out);
    };
  }, [option, onClick, onHover]);
  return <div ref={el} style={{ height, width: '100%' }} role="img" aria-label={label} />;
}
