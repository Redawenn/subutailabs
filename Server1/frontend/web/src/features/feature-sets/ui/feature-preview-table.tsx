import { type FeatureSetPreviewResponse } from "@/shared/lib/schemas";
import { TableCard } from "@/shared/ui/table-card";
import { useEffect, useMemo, useState } from "react";

const PAGE_SIZE = 5;

function cellText(value: unknown): string {
  if (value === null || value === undefined) return "-";
  if (typeof value === "number") return Number.isFinite(value) ? value.toFixed(6).replace(/\.?0+$/, "") : "-";
  return String(value);
}

export function FeaturePreviewTable({ preview }: { preview: FeatureSetPreviewResponse | null }) {
  const [page, setPage] = useState(1);

  const displayColumns = useMemo(() => {
    if (!preview) return [];
    const all = preview.preview.columns || [];
    const selected = preview.feature_columns.slice(0, 5);
    const timestampColumn = all.includes("timestamp") ? "timestamp" : "";
    const columns = timestampColumn ? [timestampColumn, ...selected] : selected;
    const seen = new Set<string>();
    return columns.filter((item) => {
      if (!item || seen.has(item)) return false;
      seen.add(item);
      return true;
    });
  }, [preview]);

  const totalRows = preview?.preview.row_count || 0;
  const totalPages = Math.max(1, Math.ceil(totalRows / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * PAGE_SIZE;
  const end = start + PAGE_SIZE;
  const pageRows = (preview?.preview.rows || []).slice(start, end);

  useEffect(() => {
    setPage(1);
  }, [preview?.canonical_plan_hash]);

  if (!preview) {
    return <div className="card muted">Compile & Preview has not been executed.</div>;
  }
  return (
    <TableCard>
      <table>
        <thead><tr>{displayColumns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {pageRows.map((row, index) => (
            <tr key={index}>{displayColumns.map((column) => <td key={column}>{cellText(row[column])}</td>)}</tr>
          ))}
          {pageRows.length === 0 ? (
            <tr><td colSpan={displayColumns.length || 1} className="muted">No preview rows.</td></tr>
          ) : null}
        </tbody>
      </table>
      <div className="row row--between" style={{ marginTop: 10 }}>
        <span className="muted">{totalRows} rows</span>
        <div className="row" style={{ gap: 8 }}>
          <button type="button" className="secondary" onClick={() => setPage((prev) => Math.max(1, prev - 1))} disabled={safePage <= 1}>Prev</button>
          <span className="muted">Page {safePage} / {totalPages}</span>
          <button type="button" className="secondary" onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))} disabled={safePage >= totalPages}>Next</button>
        </div>
      </div>
    </TableCard>
  );
}
