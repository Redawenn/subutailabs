"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { LineChart, BarChart, ScatterChart, CandlestickChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkPointComponent,
  AxisPointerComponent,
  VisualMapComponent
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

// Shared module registration for all charts (once, tree-shaken).
echarts.use([
  LineChart,
  BarChart,
  ScatterChart,
  CandlestickChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkPointComponent,
  AxisPointerComponent,
  VisualMapComponent,
  CanvasRenderer
]);

type ChartInstance = ReturnType<typeof echarts.init>;
export type EChartOption = Parameters<ChartInstance["setOption"]>[0];
type EventHandlers = Record<string, (params: unknown) => void>;

type Props = {
  option: EChartOption;
  height?: number | string;
  className?: string;
  notMerge?: boolean;
  onEvents?: EventHandlers;
};

// Reusable ECharts wrapper: init + ResizeObserver + dispose in one place;
// setOption when the option changes. The caller should useMemo the `option` (theme/data derived). With
// this component individual charts shrink to ~60-100 lines. (The live chart stays separate with its own bespoke zoom logic.)
export function EChart({ option, height = 320, className, notMerge = true, onEvents }: Props) {
  const elRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<ChartInstance | null>(null);

  useEffect(() => {
    if (!elRef.current) return;
    const chart = echarts.init(elRef.current, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(elRef.current);
    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !onEvents) return;
    const entries = Object.entries(onEvents);
    for (const [name, fn] of entries) chart.on(name, fn);
    return () => {
      for (const [name, fn] of entries) chart.off(name, fn);
    };
  }, [onEvents]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.setOption(option, { notMerge, lazyUpdate: true });
  }, [option, notMerge]);

  return <div ref={elRef} className={className} style={{ width: "100%", height }} />;
}
