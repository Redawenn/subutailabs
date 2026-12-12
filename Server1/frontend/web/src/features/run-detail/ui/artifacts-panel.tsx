import { useMemo, useState } from "react";
import { type RunArtifact } from "@/shared/lib/schemas";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { LockedActionButton } from "@/shared/ui/entitlement-ui";

type ArtifactsPanelProps = {
  artifacts: RunArtifact[];
  onDownload: (artifact: RunArtifact) => Promise<void>;
  onDownloadAll: () => Promise<void>;
  downloadingArtifactKey: string;
  downloadingAll: boolean;
  downloadAllLockedReason?: string;
};

function formatSize(value?: number | null): string {
  if (value === null || value === undefined) return "-";
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

type SortBy = "updated_desc" | "updated_asc" | "name_asc" | "name_desc";

export function ArtifactsPanel({ artifacts, onDownload, onDownloadAll, downloadingArtifactKey, downloadingAll, downloadAllLockedReason = "Export requires Starter or higher." }: ArtifactsPanelProps) {
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [sortBy, setSortBy] = useState<SortBy>("updated_desc");

  const typeOptions = useMemo(() => {
    const set = new Set<string>();
    for (const item of artifacts) {
      const value = String(item.artifact_type || "").trim();
      if (value) set.add(value);
    }
    return ["all", ...Array.from(set).sort((a, b) => a.localeCompare(b))];
  }, [artifacts]);

  const filteredArtifacts = useMemo(() => {
    const q = search.trim().toLowerCase();
    const rows = artifacts.filter((item) => {
      if (typeFilter !== "all" && String(item.artifact_type || "") !== typeFilter) return false;
      if (!q) return true;
      const hay = `${item.filename || ""} ${item.artifact_key || ""} ${item.artifact_type || ""}`.toLowerCase();
      return hay.includes(q);
    });
    rows.sort((a, b) => {
      if (sortBy === "updated_desc") return Date.parse(String(b.created_at || "")) - Date.parse(String(a.created_at || ""));
      if (sortBy === "updated_asc") return Date.parse(String(a.created_at || "")) - Date.parse(String(b.created_at || ""));
      if (sortBy === "name_asc") return String(a.filename || "").localeCompare(String(b.filename || ""));
      return String(b.filename || "").localeCompare(String(a.filename || ""));
    });
    return rows;
  }, [artifacts, search, typeFilter, sortBy]);

  const canDownloadAll = useMemo(() => filteredArtifacts.some((item) => item.can_download !== false), [filteredArtifacts]);
  const downloadZipSizeLabel = useMemo(() => {
    const totalBytes = filteredArtifacts
      .reduce((sum, item) => sum + (Number(item.size_bytes) || 0), 0);
    const mb = totalBytes / (1024 * 1024);
    return `${mb.toFixed(1)} MB`;
  }, [filteredArtifacts]);

  return (
    <div className="dashboard-stack">
      <div style={{ display: "grid", gridTemplateColumns: "1.8fr 1fr", gap: 12 }}>
        <div className="card">
          <div style={{ display: "grid", gridTemplateColumns: "1.6fr 1fr 1fr", gap: 10 }}>
            <input type="text" value={search} placeholder="Search artifacts" onChange={(e) => setSearch(e.target.value)} />
            <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
              {typeOptions.map((option) => (
                <option key={option} value={option}>{option === "all" ? "All types" : option}</option>
              ))}
            </select>
            <select value={sortBy} onChange={(e) => setSortBy(e.target.value as SortBy)}>
              <option value="updated_desc">Updated (newest)</option>
              <option value="updated_asc">Updated (oldest)</option>
              <option value="name_asc">Name (A-Z)</option>
              <option value="name_desc">Name (Z-A)</option>
            </select>
          </div>
        </div>
        <div className="card" style={{ display: "flex", alignItems: "center", justifyContent: "flex-end" }}>
          <LockedActionButton
            allowed={canDownloadAll}
            reason={downloadAllLockedReason}
            type="button"
            className="button secondary"
            onClick={() => void onDownloadAll()}
            disabled={downloadingAll}
          >
            {downloadingAll ? "Downloading..." : `Download ZIP (${downloadZipSizeLabel})`}
          </LockedActionButton>
        </div>
      </div>

      <div className="card table-card">
        <div style={{ padding: 22 }}><h3>Artifacts</h3></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Type</th>
                <th>Size</th>
                <th>Updated</th>
                <th>Download</th>
              </tr>
            </thead>
            <tbody>
              {filteredArtifacts.map((artifact) => (
                <tr key={`${artifact.artifact_key}-${artifact.created_at}`}>
                  <td>{artifact.filename}</td>
                  <td>{artifact.artifact_type}</td>
                  <td>{formatSize(artifact.size_bytes)}</td>
                  <td>{formatRelativeTime(artifact.created_at)} ago</td>
                  <td>
                    <button
                      type="button"
                      className="button secondary"
                      onClick={() => void onDownload(artifact)}
                      disabled={downloadingArtifactKey === artifact.artifact_key || artifact.can_download === false}
                      title={artifact.can_download === false ? "Download is unavailable on your current plan." : ""}
                    >
                      {artifact.can_download === false ? "Locked" : downloadingArtifactKey === artifact.artifact_key ? "Downloading..." : "Download"}
                    </button>
                  </td>
                </tr>
              ))}
              {filteredArtifacts.length === 0 ? (
                <tr>
                  <td colSpan={5} className="muted">No artifacts.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
