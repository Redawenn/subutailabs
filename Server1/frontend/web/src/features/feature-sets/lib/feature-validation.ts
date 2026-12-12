import { type Edge, type Node } from "@xyflow/react";
import { type WorkflowNodeData } from "./feature-card-to-reactflow";

export function wouldCreateCycle(edges: Edge[], source: string, target: string): boolean {
  const next = [...edges, { id: "candidate", source, target }];
  const forward = new Map<string, string[]>();
  next.forEach((edge) => {
    const list = forward.get(edge.source) || [];
    list.push(edge.target);
    forward.set(edge.source, list);
  });
  const seen = new Set<string>();
  const stack = [target];
  while (stack.length > 0) {
    const current = stack.pop() || "";
    if (current === source) return true;
    if (seen.has(current)) continue;
    seen.add(current);
    stack.push(...(forward.get(current) || []));
  }
  return false;
}

export function targetHandleForNode(node: Node<WorkflowNodeData>, existingEdges: Edge[]): string | null {
  const type = node.data.type;
  const used = new Set(existingEdges.filter((edge) => edge.target === node.id).map((edge) => edge.targetHandle));
  if (type === "source" || type === "const") return null;
  if (type === "window_op" || type === "transform_op" || type === "output") {
    return used.has("input") ? null : "input";
  }
  if (type === "binary_op" || type === "compare_op") {
    return !used.has("left") ? "left" : used.has("right") ? null : "right";
  }
  if (type === "logic_op") {
    if (node.data.op === "not") return used.has("input") ? null : "input";
    return !used.has("left") ? "left" : used.has("right") ? null : "right";
  }
  if (type === "if_else") {
    if (!used.has("cond")) return "cond";
    if (!used.has("then_input")) return "then_input";
    return used.has("else_input") ? null : "else_input";
  }
  return null;
}

export function describeFeatureFormula(nodes: Array<Node<WorkflowNodeData>>): string {
  const output = nodes.find((node) => node.data.type === "output");
  const feature = output?.data.input ? `output <- ${output.data.input}` : "output not connected";
  return `${nodes.length} nodes, ${feature}`;
}
