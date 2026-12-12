import { Activity, Boxes, Clock, Database } from "lucide-react";

type Props = {
  featureCount: number;
  maxLookback: number;
  groups: string[];
  statusText: string;
};

export function FeatureSummaryPanel({ featureCount, maxLookback, groups, statusText }: Props) {
  return (
    <div className="feature-summary-grid">
      <div><Boxes size={17} /><span>Features</span><strong>{featureCount}</strong></div>
      <div><Clock size={17} /><span>Req. Lookback</span><strong>{maxLookback || "-"}</strong></div>
      <div><Database size={17} /><span>Data Inputs</span><strong>{groups.length || 0}</strong></div>
      <div><Activity size={17} /><span>Input List</span><strong>{groups.join(", ") || "-"}</strong></div>
      <div><Activity size={17} /><span>Status</span><strong>{statusText}</strong></div>
    </div>
  );
}
