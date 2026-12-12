import type { CSSProperties, HTMLAttributes, ReactNode } from "react";

type CardPadding = "sm" | "md" | "lg";

const PAD: Record<CardPadding, string> = { sm: "16px", md: "20px", lg: "24px" };

export interface CardProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  title?: ReactNode;
  eyebrow?: ReactNode;
  action?: ReactNode;
  padding?: CardPadding;
  flat?: boolean;
  hover?: boolean;
}

export function Card({
  children,
  title,
  eyebrow,
  action,
  padding = "lg",
  flat = false,
  hover = false,
  className = "",
  style,
  ...rest
}: CardProps) {
  const cls = ["sf-card", flat ? "sf-card--flat" : "", hover ? "sf-card--hover" : "", className]
    .filter(Boolean)
    .join(" ");
  const mergedStyle: CSSProperties = { padding: PAD[padding] || PAD.md, ...style };
  return (
    <div className={cls} style={mergedStyle} {...rest}>
      {(title || eyebrow || action) && (
        <div className="sf-card__head">
          <div className="sf-card__titles">
            {eyebrow && <span className="sf-card__eyebrow">{eyebrow}</span>}
            {title && <span className="sf-card__title">{title}</span>}
          </div>
          {action}
        </div>
      )}
      {children}
    </div>
  );
}
