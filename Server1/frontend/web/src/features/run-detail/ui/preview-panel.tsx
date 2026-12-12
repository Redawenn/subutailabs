import { type ArtifactPreview, type RunArtifact } from "@/shared/lib/schemas";

type PreviewPanelProps = {
  previewableArtifacts: RunArtifact[];
  selectedArtifactKey: string;
  onSelectedArtifactKeyChange: (value: string) => void;
  isLoading: boolean;
  previewError: string;
  preview: ArtifactPreview | null;
};

export function PreviewPanel(props: PreviewPanelProps) {
  return (
    <div className="card">
      <h3>Backtest Preview</h3>
      {props.previewableArtifacts.length > 0 ? (
        <div>
          <label htmlFor="artifact-key-select">
            Artifact:
            <select
              id="artifact-key-select"
              value={props.selectedArtifactKey}
              onChange={(event) => props.onSelectedArtifactKeyChange(event.target.value)}
            >
              <option value="">Select</option>
              {props.previewableArtifacts.map((artifact) => (
                <option key={artifact.artifact_key} value={artifact.artifact_key}>
                  {artifact.filename} ({artifact.artifact_key})
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : (
        <p className="muted">No previewable artifacts.</p>
      )}

      {props.isLoading ? <p className="muted">Preview loading...</p> : null}
      {props.previewError ? <p className="muted">{props.previewError}</p> : null}
      {props.preview && props.preview.columns.length > 0 ? (
        <div className="table-wrap">
          <p className="muted">
            {props.preview.filename} ({props.preview.artifact_key}) - first {props.preview.row_count} rows
          </p>
          <table>
            <thead>
              <tr>
                {props.preview.columns.map((column) => (
                  <th key={column}>{column}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {props.preview.rows.map((row, index) => (
                <tr key={`${props.preview?.artifact_id}-${index}`}>
                  {props.preview?.columns.map((column) => (
                    <td key={`${props.preview?.artifact_id}-${index}-${column}`}>
                      {row[column] === null || row[column] === undefined ? "-" : String(row[column])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
