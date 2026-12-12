import { NODE_TYPE_OPTIONS } from "../constants";
import { buildNodeLabel } from "../lib/card-factory";
import { type FeatureNode, type NodeType } from "../model/types";
import { AdvancedNodeEditor } from "./advanced-node-editor";
import { type NodeOption } from "./node-editor-props";
import { SourceConstEditor } from "./source-const-editor";
import { WindowTransformEditor } from "./window-transform-editor";

type NodeEditorProps = {
  node: FeatureNode;
  nodeIndex: number;
  nodeInputOptions: NodeOption[];
  onChangeNodeType: (nextType: NodeType) => void;
  onUpdateNode: (patch: Partial<FeatureNode>) => void;
  onDeleteNode: () => void;
};

export function NodeEditor(props: NodeEditorProps) {
  return (
    <div className="card" style={{ marginTop: 8 }}>
      <p>
        <strong>{buildNodeLabel(props.node, props.nodeIndex)}</strong>
      </p>

      <div className="row">
        <div style={{ minWidth: 220 }}>
          <label>Type</label>
          <select value={props.node.type} onChange={(event) => props.onChangeNodeType(event.target.value as NodeType)}>
            {NODE_TYPE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <SourceConstEditor node={props.node} onUpdateNode={props.onUpdateNode} />
      <WindowTransformEditor
        node={props.node}
        nodeInputOptions={props.nodeInputOptions}
        onUpdateNode={props.onUpdateNode}
      />
      <AdvancedNodeEditor node={props.node} nodeInputOptions={props.nodeInputOptions} onUpdateNode={props.onUpdateNode} />

      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" onClick={props.onDeleteNode}>
          Delete Node
        </button>
      </div>
    </div>
  );
}
