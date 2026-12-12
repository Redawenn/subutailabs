import type { Edge, Node } from "@xyflow/react";
import { type FeatureCard, type FeatureNode } from "../model/types";

export type WorkflowNodeData = FeatureNode & { label: string };
export type WorkflowNode = Node<WorkflowNodeData>;
export type WorkflowEdge = Edge;

const DEP_FIELDS = ["input", "left", "right", "cond", "then_input", "else_input"] as const;

function nodeLabel(node: FeatureNode): string {
  if (node.type === "source") return String(node.source || "source");
  if (node.type === "output") return "output";
  return String(node.op || node.type);
}

export function featureCardToReactFlow(card: FeatureCard): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } {
  const nodes: WorkflowNode[] = card.nodes.map((node, index) => ({
    id: node.id,
    type: "workflowNode",
    position: node.ui?.position || { x: 80 + (index % 4) * 240, y: 120 + Math.floor(index / 4) * 150 },
    data: { ...node, label: nodeLabel(node) }
  }));
  const nodeIds = new Set(nodes.map((node) => node.id));
  const edges: WorkflowEdge[] = [];

  card.nodes.forEach((node) => {
    DEP_FIELDS.forEach((field) => {
      const source = node[field];
      if (!source || !nodeIds.has(String(source))) return;
      edges.push({
        id: `${source}-${node.id}-${field}`,
        source: String(source),
        target: node.id,
        targetHandle: field,
        type: "smoothstep"
      });
    });
  });

  return { nodes, edges };
}
