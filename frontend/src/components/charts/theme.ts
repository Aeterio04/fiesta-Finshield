import type React from "react";

export const CHART_THEME = {
  axisTick: {
    fontSize: 12,
    fill: "var(--ink-muted)",
    fontFamily: '"IBM Plex Sans", system-ui, sans-serif',
  },
  axisLine: false as const,
  tickLine: false as const,
  gridStroke: "var(--line)",
  gridDasharray: "3 3",
  strokeWidth: 2,
  animationDurationMs: 150,
  tooltipStyle: {
    backgroundColor: "var(--tooltip-bg)",
    color: "var(--tooltip-ink)",
    border: "1px solid var(--line-strong)",
    borderRadius: "var(--radius-panel)",
    padding: "8px 10px",
    fontSize: "12px",
    lineHeight: "16px",
    boxShadow: "var(--shadow-overlay)",
  } satisfies React.CSSProperties,
} as const;

export interface ChartSeriesStyle {
  stroke: string;
  dash?: string;
}

export const CHART_SERIES_STYLES: readonly ChartSeriesStyle[] = [
  { stroke: "var(--accent)" },
  { stroke: "var(--bank-b)", dash: "5 3" },
  { stroke: "var(--bank-d)", dash: "2 2" },
  { stroke: "var(--bank-c)", dash: "8 3 2 3" },
];
