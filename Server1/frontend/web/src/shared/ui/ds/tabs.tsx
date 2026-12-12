import type { HTMLAttributes } from "react";

export type TabItem = string | { id: string; label: React.ReactNode };

export interface TabsProps extends Omit<HTMLAttributes<HTMLDivElement>, "onChange"> {
  tabs?: TabItem[];
  active?: string;
  onChange?: (id: string) => void;
  variant?: "underline" | "pills";
}

export function Tabs({ tabs = [], active, onChange, variant = "underline", className = "", ...rest }: TabsProps) {
  return (
    <div
      className={`sf-tabs ${variant === "pills" ? "sf-tabs--pills" : ""} ${className}`}
      role="tablist"
      {...rest}
    >
      {tabs.map((t) => {
        const tab = typeof t === "string" ? { id: t, label: t } : t;
        const isActive = tab.id === active;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={isActive}
            className={`sf-tab ${isActive ? "sf-tab--active" : ""}`}
            onClick={() => onChange?.(tab.id)}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
