import type { HTMLAttributes, ReactNode } from "react";
import { IconTile, type TileTone } from "./icon-tile";

export interface StatCardProps extends HTMLAttributes<HTMLDivElement> {
  icon?: ReactNode;
  tone?: TileTone;
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  trend?: "up" | "down";
}

export function StatCard({
  icon,
  tone = "neutral",
  label,
  value,
  sub,
  trend,
  className = "",
  ...rest
}: StatCardProps) {
  const subCls = [
    "sf-stat__sub",
    trend === "up" ? "sf-stat__sub--pos" : "",
    trend === "down" ? "sf-stat__sub--neg" : ""
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={`sf-stat ${className}`} {...rest}>
      <div className="sf-stat__top">
        {icon && (
          <IconTile tone={tone} size="md">
            {icon}
          </IconTile>
        )}
        <span className="sf-stat__label">{label}</span>
      </div>
      <div className="sf-stat__value">{value}</div>
      {sub && <span className={subCls}>{sub}</span>}
    </div>
  );
}
