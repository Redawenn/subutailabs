export type LockMode = "value_mask" | "table_mask" | "action_lock";

export type LockState = {
  isAllowed: boolean;
  disabledReason: string;
  maskMode: LockMode;
};

export function toLockState(
  isAllowed: boolean,
  disabledReason: string,
  maskMode: LockMode
): LockState {
  return {
    isAllowed: Boolean(isAllowed),
    disabledReason: String(disabledReason || "").trim(),
    maskMode
  };
}

export function lockMessage(reason: string, fallback: string): string {
  const text = String(reason || "").trim();
  return text || fallback;
}

