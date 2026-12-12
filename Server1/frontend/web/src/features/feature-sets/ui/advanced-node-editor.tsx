import { BINARY_OP_OPTIONS, COMPARE_OP_OPTIONS, LOGIC_OP_OPTIONS } from "../constants";
import { type BinaryOp, type CompareOp, type FeatureNode, type LogicOp } from "../model/types";
import { type NodeOption } from "./node-editor-props";

type AdvancedNodeEditorProps = {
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

function DualInputRow(props: {
  left?: string;
  right?: string;
  options: NodeOption[];
  onLeft: (value: string) => void;
  onRight: (value: string) => void;
}) {
  return (
    <div className="row">
      <div style={{ minWidth: 220 }}>
        <label>Left Input</label>
        <InputSelector value={props.left} options={props.options} onChange={props.onLeft} />
      </div>
      <div style={{ minWidth: 220 }}>
        <label>Right Input</label>
        <InputSelector value={props.right} options={props.options} onChange={props.onRight} />
      </div>
    </div>
  );
}

export function AdvancedNodeEditor({ node, nodeInputOptions, onUpdateNode }: AdvancedNodeEditorProps) {
  if (node.type === "binary_op") {
    return (
      <div className="row">
        <div style={{ minWidth: 220 }}>
          <label>Operation</label>
          <select value={(node.op as BinaryOp) || "sub"} onChange={(event) => onUpdateNode({ op: event.target.value as BinaryOp })}>
            {BINARY_OP_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <DualInputRow
          left={node.left}
          right={node.right}
          options={nodeInputOptions}
          onLeft={(value) => onUpdateNode({ left: value })}
          onRight={(value) => onUpdateNode({ right: value })}
        />
      </div>
    );
  }

  if (node.type === "compare_op") {
    return (
      <div className="row">
        <div style={{ minWidth: 220 }}>
          <label>Comparison</label>
          <select value={(node.op as CompareOp) || "gt"} onChange={(event) => onUpdateNode({ op: event.target.value as CompareOp })}>
            {COMPARE_OP_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <DualInputRow
          left={node.left}
          right={node.right}
          options={nodeInputOptions}
          onLeft={(value) => onUpdateNode({ left: value })}
          onRight={(value) => onUpdateNode({ right: value })}
        />
      </div>
    );
  }

  if (node.type === "logic_op") {
    return (
      <div>
        <div className="row">
          <div style={{ minWidth: 220 }}>
            <label>Logic</label>
            <select value={(node.op as LogicOp) || "and"} onChange={(event) => onUpdateNode({ op: event.target.value as LogicOp })}>
              {LOGIC_OP_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {(node.op as LogicOp) === "not" ? (
          <div style={{ minWidth: 220 }}>
            <label>Input</label>
            <InputSelector value={node.input} options={nodeInputOptions} onChange={(value) => onUpdateNode({ input: value })} />
          </div>
        ) : (
          <DualInputRow
            left={node.left}
            right={node.right}
            options={nodeInputOptions}
            onLeft={(value) => onUpdateNode({ left: value })}
            onRight={(value) => onUpdateNode({ right: value })}
          />
        )}
      </div>
    );
  }

  if (node.type !== "if_else") {
    return null;
  }

  return (
    <div className="row">
      <div style={{ minWidth: 220 }}>
        <label>Cond Input</label>
        <InputSelector value={node.cond} options={nodeInputOptions} onChange={(value) => onUpdateNode({ cond: value })} />
      </div>
      <div style={{ minWidth: 220 }}>
        <label>Then Input</label>
        <InputSelector value={node.then_input} options={nodeInputOptions} onChange={(value) => onUpdateNode({ then_input: value })} />
      </div>
      <div style={{ minWidth: 220 }}>
        <label>Else Input</label>
        <InputSelector value={node.else_input} options={nodeInputOptions} onChange={(value) => onUpdateNode({ else_input: value })} />
      </div>
    </div>
  );
}
