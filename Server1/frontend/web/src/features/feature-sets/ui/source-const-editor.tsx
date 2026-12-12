import { SOURCE_OPTIONS } from "../constants";
import { type FeatureNode, type SourceField } from "../model/types";

type SourceConstEditorProps = {
  node: FeatureNode;
  onUpdateNode: (patch: Partial<FeatureNode>) => void;
};

export function SourceConstEditor({ node, onUpdateNode }: SourceConstEditorProps) {
  if (node.type === "source") {
    return (
      <div style={{ minWidth: 240 }}>
        <label>Source Data</label>
        <select
          value={node.source || "price_close"}
          onChange={(event) => onUpdateNode({ source: event.target.value as SourceField })}
        >
          {SOURCE_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>
    );
  }

  if (node.type === "const") {
    return (
      <div style={{ minWidth: 220 }}>
        <label>Value</label>
        <input value={String(node.value ?? "0")} onChange={(event) => onUpdateNode({ value: event.target.value })} />
      </div>
    );
  }

  return null;
}
