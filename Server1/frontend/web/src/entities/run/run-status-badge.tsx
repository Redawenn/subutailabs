import { getStatusTone } from "@/entities/run/status-utils";
import { Badge, type BadgeVariant } from "@/shared/ui/ds";

// map the status tone to a DS Badge variant.
const TONE_TO_VARIANT: Record<ReturnType<typeof getStatusTone>, BadgeVariant> = {
  success: "ready",
  error: "failed",
  warning: "pending",
  info: "info",
  neutral: "neutral"
};

function formatLabel(status: string): string {
  const raw = String(status || "unknown").replace(/_/g, " ");
  return raw.charAt(0).toUpperCase() + raw.slice(1);
}

export function RunStatusBadge({ status }: { status: string }) {
  const normalized = String(status || "").toLowerCase();
  const tone = getStatusTone(normalized);
  const variant = TONE_TO_VARIANT[tone];
  return (
    <Badge variant={variant} dot={tone === "info"}>
      {formatLabel(status)}
    </Badge>
  );
}
