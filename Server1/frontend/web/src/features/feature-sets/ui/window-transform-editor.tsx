import { TRANSFORM_OP_OPTIONS, WINDOW_OP_OPTIONS } from "../constants";
import { type FeatureNode, type TransformOp, type WindowOp } from "../model/types";
import { type NodeOption } from "./node-editor-props";

type WindowTransformEditorProps = {
  node: FeatureNode;
  nodeInputOptions: NodeOption[];
  onUpdateNode: (patch: Partial<FeatureNode>) => void;
};

function InputSelector(props: { value?: string; options: NodeOption[]; onChange: (value: string) => void }) {
  return (
    <select value={props.value || ""} onChange={(event) => props.onChange(event.target.value)}>
      <option value="">Select</option>
      {props.options.map((option) => (
        <option key={option.id} value={option.id}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

export function WindowTransformEditor({ node, nodeInputOptions, onUpdateNode }: WindowTransformEditorProps) {
  if (node.type === "window_op") {
    return (
      <div className="row">
        <div style={{ minWidth: 220 }}>
          <label>Operation</label>
          <select value={(node.op as WindowOp) || "mean"} onChange={(event) => onUpdateNode({ op: event.target.value as WindowOp })}>
            {WINDOW_OP_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <div style={{ minWidth: 220 }}>
          <label>Input Node</label>
          <InputSelector value={node.input} options={nodeInputOptions} onChange={(value) => onUpdateNode({ input: value })} />
        </div>
        <div style={{ minWidth: 180 }}>
          <label>Window</label>
          <input
            type="number"
            min={1}
            value={String(node.window ?? 20)}
            onChange={(event) => onUpdateNode({ window: event.target.value })}
          />
        </div>
      </div>
    );
  }

  if (node.type !== "transform_op") {
    return null;
  }

  return (
    <div>
      <div className="row">
        <div style={{ minWidth: 220 }}>
          <label>Operation</label>
          <select
            value={(node.op as TransformOp) || "lag"}
            onChange={(event) => onUpdateNode({ op: event.target.value as TransformOp })}
          >
            {TRANSFORM_OP_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <div style={{ minWidth: 220 }}>
          <label>Input Node</label>
          <InputSelector value={node.input} options={nodeInputOptions} onChange={(value) => onUpdateNode({ input: value })} />
        </div>
      </div>

      {(node.op === "lag" || node.op === "diff" || node.op === "pct_change") && (
        <div style={{ minWidth: 180 }}>
          <label>Periods</label>
          <input
            type="number"
            min={1}
            value={String(node.periods ?? 1)}
            onChange={(event) => onUpdateNode({ periods: event.target.value })}
          />
        </div>
      )}

      {(node.op === "zscore" || node.op === "minmax") && (
        <div style={{ minWidth: 180 }}>
          <label>Window</label>
          <input
            type="number"
            min={1}
            value={String(node.window ?? 20)}
            onChange={(event) => onUpdateNode({ window: event.target.value })}
          />
        </div>
      )}

      {node.op === "clip" && (
        <div className="row">
          <div style={{ minWidth: 180 }}>
            <label>Min Value</label>
            <input
              value={String(node.min_value ?? "")}
              onChange={(event) => onUpdateNode({ min_value: event.target.value })}
              placeholder="optional"
            />
          </div>
          <div style={{ minWidth: 180 }}>
            <label>Max Value</label>
            <input
              value={String(node.max_value ?? "")}
              onChange={(event) => onUpdateNode({ max_value: event.target.value })}
              placeholder="optional"
            />
          </div>
        </div>
      )}
    </div>
  );
}
