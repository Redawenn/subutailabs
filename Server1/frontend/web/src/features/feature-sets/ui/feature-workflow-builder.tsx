"use client";

import {
  Background,
  Controls,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node
} from "@xyflow/react";
import { Check, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { buildDefaultNodeByType } from "../lib/card-factory";
import { getErrorMessage } from "../lib/card-errors";
import {
  featureCardToReactFlow,
  type WorkflowEdge,
  type WorkflowNode,
  type WorkflowNodeData
} from "../lib/feature-card-to-reactflow";
import { describeFeatureFormula, targetHandleForNode, wouldCreateCycle } from "../lib/feature-validation";
import { reactFlowToFeatureCard } from "../lib/reactflow-to-feature-card";
import { type FeatureCard, type FeatureNode, type NodeType } from "../model/types";
import { NodeInspector } from "./node-inspector";
import { NodePalette } from "./node-palette";
import { WorkflowNodeView } from "./workflow-node";

type Props = {
  card: FeatureCard;
  onSave: (card: FeatureCard) => Promise<void>;
  onClose: () => void;
};

function toCard(nodes: Array<Node<WorkflowNodeData>>): FeatureCard {
  return {
    id: "draft",
    mode: "create",
    builtinKey: "rsi",
    featureName: "draft",
    nodes: nodes.map((node) => ({ ...node.data, id: node.id, type: node.data.type })),
    createCompleted: true,
    createCollapsed: true
  };
}

function withLabel(node: FeatureNode): WorkflowNodeData {
  const label = node.type === "source" ? String(node.source || "source") : String(node.op || node.type);
  return { ...node, label };
}

export function FeatureWorkflowBuilder({ card, onSave, onClose }: Props) {
  const initial = useMemo(() => featureCardToReactFlow(card), [card]);
  const [nodes, setNodes, onNodesChange] = useNodesState<WorkflowNode>(initial.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<WorkflowEdge>(initial.edges);
  const [featureName, setFeatureName] = useState(card.featureName || "");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [errorText, setErrorText] = useState("");
  const nodeTypes = useMemo(() => ({ workflowNode: WorkflowNodeView }), []);
  const fitViewOptions = useMemo(() => ({ padding: 0.45, maxZoom: 0.78 }), []);
  const selectedNode = nodes.find((node) => node.id === selectedId) || null;

  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  const addNode = (type: NodeType) => {
    if (type === "output" && nodes.some((node) => node.data.type === "output")) return;
    const draft = buildDefaultNodeByType(type, toCard(nodes));
    const nextNode: WorkflowNode = {
      id: draft.id,
      type: "workflowNode",
      position: { x: 120 + nodes.length * 24, y: 120 + nodes.length * 18 },
      data: withLabel(draft)
    };
    setNodes((current) => [...current, nextNode]);
    setSelectedId(nextNode.id);
  };

  const patchSelected = (patch: Partial<FeatureNode>) => {
    if (!selectedId) return;
    setNodes((current) => current.map((node) => {
      if (node.id !== selectedId) return node;
      const nextData = withLabel({ ...node.data, ...patch, id: node.id, type: node.data.type });
      return { ...node, data: nextData };
    }));
  };

  const deleteSelected = () => {
    if (!selectedId) return;
    setNodes((current) => current.filter((node) => node.id !== selectedId));
    setEdges((current) => current.filter((edge) => edge.source !== selectedId && edge.target !== selectedId));
    setSelectedId(null);
  };

  const connect = (connection: Connection) => {
    if (!connection.source || !connection.target || connection.source === connection.target) return;
    if (wouldCreateCycle(edges, connection.source, connection.target)) return;
    const target = nodes.find((node) => node.id === connection.target);
    if (!target) return;
    const handle = connection.targetHandle || targetHandleForNode(target, edges);
    if (!handle) return;
    setEdges((current) => {
      const withoutTargetHandle = current.filter(
        (edge) => !(edge.target === connection.target && edge.targetHandle === handle)
      );
      return addEdge({ ...connection, targetHandle: handle, type: "smoothstep" }, withoutTargetHandle);
    });
  };

  const saveWorkflow = async () => {
    setSaving(true);
    setErrorText("");
    try {
      await onSave({ ...reactFlowToFeatureCard(card, nodes, edges as Edge[]), featureName: featureName.trim() || card.featureName });
    } catch (error) {
      setErrorText(getErrorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="workflow-workspace-overlay" role="dialog" aria-modal="true">
      <div className="workflow-workspace">
        <div className="workflow-workspace__topbar">
          <div>
            <span className="eyebrow">Workflow Builder</span>
            <h3>{featureName || "custom_feature"}</h3>
            <label style={{ marginTop: 6, display: "block" }}>
              <span className="muted">Feature Name</span>
              <input value={featureName} onChange={(event) => setFeatureName(event.target.value)} placeholder="custom_feature" />
            </label>
            <p className="muted">{describeFeatureFormula(nodes)}</p>
          </div>
          <div className="row">
            <button type="button" className="secondary" onClick={onClose} disabled={saving}><X size={16} /> Cancel</button>
            <button type="button" className="primary" onClick={saveWorkflow} disabled={saving}>
              <Check size={16} /> {saving ? "Saving..." : "Save Workflow"}
            </button>
          </div>
        </div>
        {errorText ? <div className="workflow-workspace__error">{errorText}</div> : null}
        <div className="workflow-workspace__grid">
          <NodePalette onAdd={addNode} />
          <div className="workflow-canvas">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={connect}
              onNodeClick={(_, node) => setSelectedId(node.id)}
              fitView
              fitViewOptions={fitViewOptions}
            >
              <Background />
              <Controls />
            </ReactFlow>
          </div>
          <NodeInspector node={selectedNode?.data || null} onPatch={patchSelected} onDelete={deleteSelected} />
        </div>
      </div>
    </section>
  );
}
