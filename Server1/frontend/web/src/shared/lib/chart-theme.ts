"use client";

import { useEffect, useState } from "react";

// ECharts (canvas) cannot read CSS variables; this hook RESOLVES the globals.css tokens (including
// var chains) into concrete colors and repaints the charts by watching html[data-theme] changes.
export type ChartTheme = {
  isDark: boolean;
  text: string;        // primary text (title/value)
  textMuted: string;   // axis label / secondary
  axis: string;        // axis / baseline line
  grid: string;        // splitLine (recessive)
  surface: string;     // card surface
  up: string;          // positive (green)
  down: string;        // negative (red)
  accent: string;      // accent / link (blue)
  series: string[];    // validated categorical palette (identity)
};

// Categorical palette VALIDATED with the dataviz skill (references/palette.md). The same 8 hues,
// stepped for each surface. Prefix-safe: adjacent pairs have a high CVD ΔE (light worst 24.2, dark 10.3
// floor band -> a legend is required for >=2 series, which there always is). Tested with node scripts/validate_palette.js.
const SERIES_LIGHT = ["#2a78d6", "#1baf7a", "#eda100", "#008300", "#4a3aa7", "#e34948", "#e87ba4", "#eb6834"];
const SERIES_DARK = ["#3987e5", "#199e70", "#c98500", "#008300", "#9085e9", "#e66767", "#d55181", "#d95926"];

const FALLBACK: ChartTheme = {
  isDark: false,
  text: "#111111",
  textMuted: "#6b7280",
  axis: "#d1d5db",
  grid: "#e5e7eb",
  surface: "#ffffff",
  up: "#16a34a",
  down: "#dc2626",
  accent: "#2563eb",
  series: SERIES_LIGHT
};

// Resolves a CSS color expression (e.g. "var(--text-primary)") into a concrete rgb(...) value
// through a hidden probe element; since the browser resolves var chains, it does not depend on token names.
function resolve(probe: HTMLElement, expr: string, fallback: string): string {
  probe.style.color = expr;
  const value = getComputedStyle(probe).color;
  return value ? value : fallback;
}

function readTheme(): ChartTheme {
  if (typeof document === "undefined") return FALLBACK;
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const probe = document.createElement("span");
  probe.style.cssText = "position:absolute;width:0;height:0;visibility:hidden;pointer-events:none";
  document.body.appendChild(probe);
  const theme: ChartTheme = {
    isDark,
    text: resolve(probe, "var(--text-primary)", FALLBACK.text),
    textMuted: resolve(probe, "var(--text-muted)", FALLBACK.textMuted),
    axis: resolve(probe, "var(--border-strong)", FALLBACK.axis),
    grid: resolve(probe, "var(--border-default)", FALLBACK.grid),
    surface: resolve(probe, "var(--surface-card)", FALLBACK.surface),
    up: resolve(probe, "var(--text-positive)", FALLBACK.up),
    down: resolve(probe, "var(--text-negative)", FALLBACK.down),
    accent: resolve(probe, "var(--text-link)", FALLBACK.accent),
    series: isDark ? SERIES_DARK : SERIES_LIGHT
  };
  probe.remove();
  return theme;
}

// "rgb(r, g, b)" -> "rgba(r, g, b, a)" (for area fills/soft lines). Since resolve() returns rgb,
// this is enough; hex/rgba values are left as they are.
export function withAlpha(color: string, a: number): string {
  if (color.startsWith("rgb(")) return color.replace("rgb(", "rgba(").replace(")", `, ${a})`);
  return color;
}

export function useChartTheme(): ChartTheme {
  const [theme, setTheme] = useState<ChartTheme>(FALLBACK);
  useEffect(() => {
    setTheme(readTheme());
    const observer = new MutationObserver(() => setTheme(readTheme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);
  return theme;
}
