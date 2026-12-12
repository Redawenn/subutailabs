const SAFE_KEY_RE = /[^A-Za-z0-9._:-]+/g;

function safePrefix(rawPrefix: string): string {
  const normalized = String(rawPrefix || "")
    .trim()
    .replace(SAFE_KEY_RE, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
  return normalized || "request";
}

export function generateIdempotencyKey(prefix: string): string {
  const safe = safePrefix(prefix);
  const randomPart =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  const key = `${safe}:${randomPart}`;
  return key.slice(0, 128);
}
