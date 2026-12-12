import type { ReactNode } from "react";
import { StatCard } from "@/shared/ui/ds";
import type { TileTone } from "@/shared/ui/ds";

type KpiTone = "blue" | "green" | "purple" | "orange" | "red" | "neutral";

type KpiCardProps = {
  icon: ReactNode;
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: KpiTone;
};

// Map the old tone names to the DS IconTile tones.
const TONE_MAP: Record<KpiTone, TileTone> = {
  blue: "blue",
  green: "green",
  purple: "violet",
  orange: "amber",
  red: "red",
  neutral: "neutral"
};

export function KpiCard({ icon, label, value, detail, tone = "blue" }: KpiCardProps) {
  return <StatCard icon={icon} tone={TONE_MAP[tone]} label={label} value={value} sub={detail} />;
}
