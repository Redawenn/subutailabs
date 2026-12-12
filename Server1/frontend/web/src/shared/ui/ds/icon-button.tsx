import type { ButtonHTMLAttributes, ReactNode } from "react";

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  size?: "sm" | "md" | "lg";
  plain?: boolean;
  label: string;
  children: ReactNode;
}

export function IconButton({
  children,
  size = "md",
  plain = false,
  disabled = false,
  label,
  className = "",
  ...rest
}: IconButtonProps) {
  const cls = ["sf-iconbtn", `sf-iconbtn--${size}`, plain ? "sf-iconbtn--plain" : "", className]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={cls} disabled={disabled} aria-label={label} title={label} {...rest}>
      {children}
    </button>
  );
}
