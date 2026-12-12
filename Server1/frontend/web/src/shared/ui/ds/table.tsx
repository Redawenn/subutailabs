import type { HTMLAttributes, ReactNode } from "react";

export type TableColumn =
  | string
  | { label: ReactNode; align?: "left" | "right"; width?: string | number };

export interface TableProps extends HTMLAttributes<HTMLDivElement> {
  columns?: TableColumn[];
  footer?: ReactNode;
}

export function Table({ columns = [], children, footer, className = "", ...rest }: TableProps) {
  return (
    <div className={`sf-table-wrap ${className}`} {...rest}>
      <table className="sf-table">
        {columns.length > 0 && (
          <thead>
            <tr>
              {columns.map((c, i) => {
                const col = typeof c === "string" ? { label: c, align: "left" as const, width: undefined } : c;
                return (
                  <th
                    key={i}
                    className={col.align === "right" ? "sf-th--right" : ""}
                    style={col.width ? { width: col.width } : undefined}
                  >
                    {col.label}
                  </th>
                );
              })}
            </tr>
          </thead>
        )}
        <tbody>{children}</tbody>
      </table>
      {footer && <div className="sf-table__foot">{footer}</div>}
    </div>
  );
}
