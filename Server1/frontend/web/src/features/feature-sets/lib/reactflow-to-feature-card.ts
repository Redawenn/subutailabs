import type { Edge, Node } from "@xyflow/react";
import { type FeatureCard, type FeatureNode } from "../model/types";
import { type WorkflowNodeData } from "./feature-card-to-reactflow";

function incoming(edges: Edge[], nodeId: string, handle: string): string {
  const edge = edges.find((item) => item.target === nodeId && item.targetHandle === handle);
  return edge?.source || "";
}

function nodeFromFlow(node: Node<WorkflowNodeData>, edges: Edge[]): FeatureNode {
  const base: FeatureNode = {
    ...node.data,
    id: node.id,
    type: node.data.type,
    ui: { position: { x: node.position.x, y: node.position.y } }
  };
  delete (base as { label?: string }).label;

  if (base.type === "window_op" || base.type === "transform_op" || base.type === "output") {
    base.input = incoming(edges, node.id, "input") || base.input || "";
  }
  if (base.type === "binary_op" || base.type === "compare_op") {
    base.left = incoming(edges, node.id, "left") || base.left || "";
    base.right = incoming(edges, node.id, "right") || base.right || "";
  }
  if (base.type === "logic_op") {
    if (base.op === "not") {
      base.input = incoming(edges, node.id, "input") || base.input || "";
      base.left = "";
      base.right = "";
    } else {
      base.left = incoming(edges, node.id, "left") || base.left || "";
      base.right = incoming(edges, node.id, "right") || base.right || "";
      base.input = "";
    }
  }
  if (base.type === "if_else") {
    base.cond = incoming(edges, node.id, "cond") || base.cond || "";
    base.then_input = incoming(edges, node.id, "then_input") || base.then_input || "";
    base.else_input = incoming(edges, node.id, "else_input") || base.else_input || "";
  }
  return base;
}

export function reactFlowToFeatureCard(
  card: FeatureCard,
  nodes: Array<Node<WorkflowNodeData>>,
  edges: Edge[]
): FeatureCard {
  return {
    ...card,
    nodes: nodes.map((node) => nodeFromFlow(node, edges)),
    createCompleted: true,
    createCollapsed: true
  };
}
