import type { HTMLAttributes, ReactNode } from "react";

export interface SummaryRowProps extends HTMLAttributes<HTMLDivElement> {
  icon?: ReactNode;
  label: ReactNode;
  value: ReactNode;
  positive?: boolean;
}

export function SummaryRow({ icon, label, value, positive = false, className = "", ...rest }: SummaryRowProps) {
  return (
    <div className={`sf-srow ${className}`} {...rest}>
      <div className="sf-srow__left">
        {icon && <span className="sf-srow__icon">{icon}</span>}
        <span className="sf-srow__label">{label}</span>
      </div>
      <span className={`sf-srow__value ${positive ? "sf-srow__value--pos" : ""}`}>{value}</span>
    </div>
  );
}
