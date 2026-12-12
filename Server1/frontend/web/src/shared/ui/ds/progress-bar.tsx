import type { CSSProperties, HTMLAttributes } from "react";

export type ProgressTone = "blue" | "green" | "red" | "amber";

export interface ProgressBarProps extends Omit<HTMLAttributes<HTMLSpanElement>, "children"> {
  value?: number;
  tone?: ProgressTone;
  showLabel?: boolean;
  labelFirst?: boolean;
  style?: CSSProperties;
}

export function ProgressBar({
  value = 0,
  tone = "blue",
  showLabel = false,
  labelFirst = false,
  className = "",
  style,
  ...rest
}: ProgressBarProps) {
  const pct = <span className="sf-progress__pct">{Math.round(value)}%</span>;
  const width = `${Math.max(0, Math.min(100, value))}%`;
  return (
    <span className={`sf-progress ${className}`} style={style} {...rest}>
      {showLabel && labelFirst && pct}
      <span className="sf-progress__track">
        <span className={`sf-progress__fill sf-progress__fill--${tone}`} style={{ width, display: "block" }} />
      </span>
      {showLabel && !labelFirst && pct}
    </span>
  );
}
