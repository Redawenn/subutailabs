import { Trash2 } from "lucide-react";
import {
  BINARY_OP_OPTIONS,
  COMPARE_OP_OPTIONS,
  LOGIC_OP_OPTIONS,
  SOURCE_OPTIONS,
  TRANSFORM_OP_OPTIONS,
  WINDOW_OP_OPTIONS
} from "../constants";
import { type WorkflowNodeData } from "../lib/feature-card-to-reactflow";
import { type FeatureNode } from "../model/types";

type Props = {
  node: WorkflowNodeData | null;
  onPatch: (patch: Partial<FeatureNode>) => void;
  onDelete: () => void;
};

function TextInput({ label, value, onChange }: { label: string; value: string | number | undefined; onChange: (value: string) => void }) {
  return (
    <label>
      {label}
      <input value={String(value ?? "")} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

export function NodeInspector({ node, onPatch, onDelete }: Props) {
  if (!node) {
    return (
      <aside className="workflow-side-panel">
        <h4>Inspector</h4>
        <p className="muted">Select a node to edit parameters.</p>
      </aside>
    );
  }

  return (
    <aside className="workflow-side-panel">
      <div className="section-title-row">
        <h4>Inspector</h4>
        <button type="button" className="icon-button" aria-label="Delete node" onClick={onDelete}>
          <Trash2 size={16} />
        </button>
      </div>
      <div className="inspector-stack">
        <div className="status-badge status-badge--neutral">{node.type}</div>
        {node.type === "source" ? (
          <label>Source Field<select value={node.source || "price_close"} onChange={(event) => onPatch({ source: event.target.value as FeatureNode["source"] })}>{SOURCE_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        ) : null}
        {node.type === "const" ? <TextInput label="Value" value={node.value} onChange={(value) => onPatch({ value })} /> : null}
        {node.type === "window_op" ? (
          <>
            <label>Operation<select value={String(node.op || "mean")} onChange={(event) => onPatch({ op: event.target.value as FeatureNode["op"] })}>{WINDOW_OP_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
            <TextInput label="Window" value={node.window} onChange={(value) => onPatch({ window: value })} />
          </>
        ) : null}
        {node.type === "transform_op" ? (
          <>
            <label>Operation<select value={String(node.op || "lag")} onChange={(event) => onPatch({ op: event.target.value as FeatureNode["op"] })}>{TRANSFORM_OP_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
            {["lag", "diff", "pct_change"].includes(String(node.op)) ? <TextInput label="Periods" value={node.periods} onChange={(value) => onPatch({ periods: value })} /> : null}
            {["zscore", "minmax"].includes(String(node.op)) ? <TextInput label="Window" value={node.window} onChange={(value) => onPatch({ window: value })} /> : null}
            {node.op === "clip" ? <TextInput label="Min" value={node.min_value} onChange={(value) => onPatch({ min_value: value })} /> : null}
            {node.op === "clip" ? <TextInput label="Max" value={node.max_value} onChange={(value) => onPatch({ max_value: value })} /> : null}
          </>
        ) : null}
        {node.type === "binary_op" ? (
          <label>Operation<select value={String(node.op || "add")} onChange={(event) => onPatch({ op: event.target.value as FeatureNode["op"] })}>{BINARY_OP_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        ) : null}
        {node.type === "compare_op" ? (
          <label>Operation<select value={String(node.op || "gt")} onChange={(event) => onPatch({ op: event.target.value as FeatureNode["op"] })}>{COMPARE_OP_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        ) : null}
        {node.type === "logic_op" ? (
          <label>Operation<select value={String(node.op || "and")} onChange={(event) => onPatch({ op: event.target.value as FeatureNode["op"] })}>{LOGIC_OP_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        ) : null}
        {node.type === "output" ? <p className="muted">The connected input becomes this feature column.</p> : null}
      </div>
    </aside>
  );
}
