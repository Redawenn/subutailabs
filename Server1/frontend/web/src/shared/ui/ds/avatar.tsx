import type { HTMLAttributes } from "react";

export interface AvatarProps extends HTMLAttributes<HTMLSpanElement> {
  name?: string;
  src?: string;
  size?: "sm" | "md" | "lg";
}

function initials(name = ""): string {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0] ?? "")
    .join("")
    .toUpperCase();
}

export function Avatar({ name = "", src, size = "md", className = "", ...rest }: AvatarProps) {
  return (
    <span className={`sf-avatar sf-avatar--${size} ${className}`} {...rest}>
      {src ? <img src={src} alt={name} /> : initials(name)}
    </span>
  );
}
