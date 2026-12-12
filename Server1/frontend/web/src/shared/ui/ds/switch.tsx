import type { ReactNode } from "react";

export interface SwitchProps {
  checked?: boolean;
  onChange?: (checked: boolean) => void;
  label?: ReactNode;
  disabled?: boolean;
  className?: string;
}

export function Switch({ checked = false, onChange, label, disabled = false, className = "" }: SwitchProps) {
  return (
    <label className={`sf-switch ${disabled ? "sf-switch--disabled" : ""} ${className}`}>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange?.(event.target.checked)}
      />
      <span className={`sf-switch__track ${checked ? "sf-switch__track--on" : ""}`}>
        <span className="sf-switch__thumb" />
      </span>
      {label && <span className="sf-switch__label">{label}</span>}
    </label>
  );
}
