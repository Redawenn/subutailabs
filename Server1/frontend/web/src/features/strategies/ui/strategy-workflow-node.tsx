import { Handle, Position, type NodeProps } from "@xyflow/react";
import { type StrategyGraphNode } from "../lib/strategy-workflow-graph";

function nodeTone(kind: StrategyGraphNode["data"]["kind"]) {
  if (kind.endsWith("root")) return "strategy-section";
  if (kind === "rule") return "strategy-rule";
  if (kind === "operator") return "strategy-operator";
  if (kind === "operand-feature") return "strategy-feature";
  return "strategy-const";
}

function eyebrowText(data: StrategyGraphNode["data"]) {
  if (data.kind === "entry-root") return "entry";
  if (data.kind === "exit-root") return "exit";
  if (data.kind === "rule") return `${data.scope || "rule"} rule`;
  if (data.kind === "operator") return "operator";
  if (data.kind === "operand-feature") return "feature operand";
  return "const operand";
}

function titleText(data: StrategyGraphNode["data"]) {
  if (data.kind === "entry-root") return "ENTRY RULES";
  if (data.kind === "exit-root") return "EXIT RULES";
  if (data.kind === "rule") return data.scope === "entry" ? (data.action || "LONG") : "EXIT";
  if (data.kind === "operator") return data.operator || "<";
  if (data.kind === "operand-feature") return data.feature || "Select feature";
  return data.constValue || "0";
}

function detailText(data: StrategyGraphNode["data"]) {
  if (data.kind === "rule") {
    const logic = data.logic === "or" ? "OR" : "AND";
    return `logic: ${logic}`;
  }
  if (data.kind === "operator") return "left/right operands required";
  if (data.kind === "operand-feature") return "pick from the feature set columns";
  if (data.kind === "operand-const") return "numeric value";
  return "rule connections";
}

export function StrategyWorkflowNode({ data, selected }: NodeProps<StrategyGraphNode>) {
  const rootSourcePos = data.kind.endsWith("root") ? Position.Left : Position.Right;
  const ruleTargetPos = data.kind === "rule" ? Position.Right : Position.Left;
  const ruleSourcePos = data.kind === "rule" ? Position.Left : Position.Right;

  return (
    <div className={`workflow-node workflow-node--${nodeTone(data.kind)}${selected ? " is-selected" : ""}`}>
      {data.kind === "rule" ? <Handle id="in" type="target" position={ruleTargetPos} /> : null}
      {data.kind === "operator" ? <Handle id="rule_in" type="target" position={Position.Right} style={{ top: "32%" }} /> : null}
      {data.kind === "operator" ? <Handle id="left_in" type="target" position={Position.Left} style={{ top: "58%" }} /> : null}
      {data.kind === "operator" ? <Handle id="right_in" type="target" position={Position.Left} style={{ top: "79%" }} /> : null}
      <div className="workflow-node__eyebrow">{eyebrowText(data)}</div>
      <strong>{titleText(data)}</strong>
      <span>{detailText(data)}</span>
      {data.kind !== "operator" ? <Handle id="out" type="source" position={data.kind.endsWith("root") ? rootSourcePos : ruleSourcePos} /> : null}
    </div>
  );
}
