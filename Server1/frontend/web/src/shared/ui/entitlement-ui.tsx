import { type ReactNode } from "react";
import { lockMessage } from "@/shared/lib/entitlement-ui";

type LockedValueProps = {
  allowed: boolean;
  value: ReactNode;
  reason?: string;
  lockedText?: string;
};

export function LockedValue({
  allowed,
  value,
  reason = "",
  lockedText = "Locked"
}: LockedValueProps) {
  if (allowed) return <>{value}</>;
  return <span title={lockMessage(reason, "Unavailable on current plan")}>{lockedText}</span>;
}

type LockedTableStateProps = {
  allowed: boolean;
  colSpan: number;
  reason?: string;
  lockedText?: string;
};

export function LockedTableState({
  allowed,
  colSpan,
  reason = "",
  lockedText = "Unavailable on current plan"
}: LockedTableStateProps) {
  if (allowed) return null;
  return (
    <tr>
      <td colSpan={Math.max(1, colSpan)} className="muted" title={lockMessage(reason, lockedText)}>
        {lockedText}
      </td>
    </tr>
  );
}

type LockedActionButtonProps = {
  allowed: boolean;
  reason?: string;
  className?: string;
  disabled?: boolean;
  type?: "button" | "submit";
  onClick?: () => void;
  children: ReactNode;
};

export function LockedActionButton({
  allowed,
  reason = "",
  className,
  disabled,
  type = "button",
  onClick,
  children
}: LockedActionButtonProps) {
  return (
    <button
      type={type}
      className={className}
      onClick={onClick}
      disabled={!allowed || Boolean(disabled)}
      title={!allowed ? lockMessage(reason, "Unavailable on current plan") : ""}
      aria-disabled={!allowed || Boolean(disabled)}
    >
      {children}
    </button>
  );
}

