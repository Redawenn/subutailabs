import type { ReactNode } from "react";

type TableCardProps = {
  title?: string;
  action?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
};

export function TableCard({ title, action, footer, children }: TableCardProps) {
  return (
    <article className="card table-card">
      {title || action ? (
        <div className="table-card__header">
          {title ? <h3>{title}</h3> : <span />}
          {action}
        </div>
      ) : null}
      <div className="table-wrap">{children}</div>
      {footer ? <div className="table-card__footer">{footer}</div> : null}
    </article>
  );
}
