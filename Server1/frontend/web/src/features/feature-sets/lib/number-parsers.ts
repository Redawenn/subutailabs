export function parsePositiveInteger(raw: unknown, fieldLabel: string, cardLabel: string): number {
  const text = String(raw ?? "").trim();
  const value = Number(text);
  if (!Number.isInteger(value) || value <= 0) {
    throw new Error(`${cardLabel} - ${fieldLabel} must be a positive integer.`);
  }
  return value;
}

export function parseRequiredFloat(raw: unknown, fieldLabel: string, cardLabel: string): number {
  const text = String(raw ?? "").trim();
  if (!text) {
    throw new Error(`${cardLabel} - ${fieldLabel} is required.`);
  }
  const value = Number(text);
  if (!Number.isFinite(value)) {
    throw new Error(`${cardLabel} - ${fieldLabel} must be a valid number.`);
  }
  return value;
}

export function parseOptionalFloat(raw: unknown, fieldLabel: string, cardLabel: string): number | undefined {
  const text = String(raw ?? "").trim();
  if (!text) {
    return undefined;
  }
  const value = Number(text);
  if (!Number.isFinite(value)) {
    throw new Error(`${cardLabel} - ${fieldLabel} must be a valid number.`);
  }
  return value;
}
