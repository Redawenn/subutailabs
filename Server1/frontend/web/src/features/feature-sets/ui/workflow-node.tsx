import { Handle, Position, type NodeProps } from "@xyflow/react";
import { type WorkflowNode } from "../lib/feature-card-to-reactflow";

const SINGLE_INPUT = new Set(["window_op", "transform_op", "output"]);

function targetHandles(type: string, op?: string) {
  if (SINGLE_INPUT.has(type)) return ["input"];
  if (type === "binary_op" || type === "compare_op") return ["left", "right"];
  if (type === "logic_op") return op === "not" ? ["input"] : ["left", "right"];
  if (type === "if_else") return ["cond", "then_input", "else_input"];
  return [];
}

function nodeTone(type: string) {
  if (type === "source") return "source";
  if (type === "output") return "output";
  if (type === "const") return "const";
  return "op";
}

export function WorkflowNodeView({ data, selected }: NodeProps<WorkflowNode>) {
  const inputs = targetHandles(data.type, String(data.op || ""));
  return (
    <div className={`workflow-node workflow-node--${nodeTone(data.type)}${selected ? " is-selected" : ""}`}>
      {inputs.map((handle, index) => (
        <Handle
          key={handle}
          id={handle}
          type="target"
          position={Position.Left}
          style={{ top: `${28 + index * 18}px` }}
        />
      ))}
      <div className="workflow-node__eyebrow">{data.type.replace("_", " ")}</div>
      <strong>{data.label}</strong>
      {data.type === "window_op" && data.window ? <span>w={data.window}</span> : null}
      {data.type === "transform_op" && data.periods ? <span>p={data.periods}</span> : null}
      {data.type === "output" ? <span>feature output</span> : null}
      {data.type !== "output" ? <Handle id="out" type="source" position={Position.Right} /> : null}
    </div>
  );
}
