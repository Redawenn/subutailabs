import type { ReactNode, SelectHTMLAttributes } from "react";

export type SelectOption = string | { value: string; label: string };

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  options?: SelectOption[];
  placeholder?: string;
  leadingIcon?: ReactNode;
  wrapperClassName?: string;
}

export function Select({
  options = [],
  value,
  placeholder,
  leadingIcon,
  className = "",
  wrapperClassName = "",
  children,
  ...rest
}: SelectProps) {
  const isPlaceholder = (value === undefined || value === "") && Boolean(placeholder);
  const selectCls = [
    "sf-select",
    isPlaceholder ? "sf-select--placeholder" : "",
    leadingIcon ? "sf-select--has-lead" : "",
    className
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={`sf-select__wrap ${wrapperClassName}`}>
      {leadingIcon && <span className="sf-select__lead">{leadingIcon}</span>}
      <select className={selectCls} value={value} {...rest}>
        {placeholder && (
          <option value="" disabled hidden>
            {placeholder}
          </option>
        )}
        {children ??
          options.map((o) => {
            const opt = typeof o === "string" ? { value: o, label: o } : o;
            return (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            );
          })}
      </select>
      <span className="sf-select__chev">
        <svg
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          viewBox="0 0 24 24"
        >
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </span>
    </div>
  );
}
