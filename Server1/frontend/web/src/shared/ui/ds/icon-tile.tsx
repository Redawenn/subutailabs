import type { HTMLAttributes, ReactNode } from "react";

export type TileTone = "violet" | "green" | "amber" | "blue" | "red" | "neutral";

export interface IconTileProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: TileTone;
  size?: "sm" | "md" | "lg";
  children: ReactNode;
}

export function IconTile({ children, tone = "neutral", size = "md", className = "", ...rest }: IconTileProps) {
  return (
    <span className={`sf-tile sf-tile--${tone} sf-tile--${size} ${className}`} {...rest}>
      {children}
    </span>
  );
}
