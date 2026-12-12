import type { InputHTMLAttributes, ReactNode } from "react";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: ReactNode;
  optional?: boolean;
  hint?: ReactNode;
  error?: ReactNode;
  icon?: ReactNode;
  wrapperClassName?: string;
}

export function Input({
  label,
  optional = false,
  hint,
  error,
  icon,
  id,
  className = "",
  wrapperClassName = "",
  ...rest
}: InputProps) {
  const inputId =
    id || (typeof label === "string" ? `sf-${label.replace(/\s+/g, "-").toLowerCase()}` : undefined);
  const inputCls = ["sf-input", icon ? "sf-input--has-icon" : "", error ? "sf-input--error" : "", className]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={`sf-field ${wrapperClassName}`}>
      {label && (
        <label className="sf-field__label" htmlFor={inputId}>
          {label}
          {optional && <span className="sf-field__opt">(optional)</span>}
        </label>
      )}
      <div className="sf-input__wrap">
        {icon && <span className="sf-input__icon">{icon}</span>}
        <input id={inputId} className={inputCls} {...rest} />
      </div>
      {(hint || error) && (
        <span className={`sf-field__hint ${error ? "sf-field__hint--error" : ""}`}>{error || hint}</span>
      )}
    </div>
  );
}
