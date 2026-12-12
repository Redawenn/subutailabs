import type { HTMLAttributes, ReactNode } from "react";

export type BadgeVariant =
  | "ready"
  | "running"
  | "draft"
  | "failed"
  | "pending"
  | "info"
  | "neutral"
  | "success";

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  dot?: boolean;
  children: ReactNode;
}

export function Badge({ children, variant = "neutral", dot = false, className = "", ...rest }: BadgeProps) {
  return (
    <span className={`sf-badge sf-badge--${variant} ${className}`} {...rest}>
      {dot && <span className="sf-badge__dot" />}
      {children}
    </span>
  );
}
