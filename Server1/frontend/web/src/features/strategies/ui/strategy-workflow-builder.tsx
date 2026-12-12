"use client";

import { Background, Controls, ReactFlow } from "@xyflow/react";
import { Check, X } from "lucide-react";
import { useEffect, useMemo } from "react";
import { useStrategyWorkflowEditor } from "../hooks/use-strategy-workflow-editor";
import { type EntryRuleDraft, type ExitRuleDraft } from "../lib/strategy-draft";
import { type StrategyWorkflowLimits } from "../lib/strategy-workflow-limits";
import { StrategyWorkflowInspector } from "./strategy-workflow-inspector";
import { StrategyWorkflowNode } from "./strategy-workflow-node";
import { StrategyWorkflowPalette } from "./strategy-workflow-palette";

type Props = {
  entryRules: EntryRuleDraft[];
  exitRules: ExitRuleDraft[];
  featureOptions: string[];
  limits: StrategyWorkflowLimits;
  onApply: (entryRules: EntryRuleDraft[], exitRules: ExitRuleDraft[]) => void;
  onClose: () => void;
};

export function StrategyWorkflowBuilder({
  entryRules,
  exitRules,
  featureOptions,
  limits,
  onApply,
  onClose
}: Props) {
  const nodeTypes = useMemo(() => ({ strategyNode: StrategyWorkflowNode }), []);
  const fitViewOptions = useMemo(() => ({ padding: 0.5, maxZoom: 0.72 }), []);
  const editor = useStrategyWorkflowEditor({
    entryRules,
    exitRules,
    featureOptions,
    limits,
    onApply,
    onClose
  });

  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  return (
    <section className="workflow-workspace-overlay" role="dialog" aria-modal="true">
      <div className="workflow-workspace strategy-workflow-workspace">
        <div className="workflow-workspace__topbar">
          <div>
            <span className="eyebrow">Rule Workflow</span>
            <h3>Strategy Builder</h3>
            <p className="muted">
              Entry {editor.entryRuleCount}/{editor.resolvedLimits.maxEntryRules} | Exit {editor.exitRuleCount}/{editor.resolvedLimits.maxExitRules} | Conditions {editor.totalConditionCount}/{editor.resolvedLimits.maxTotalConditions}
            </p>
          </div>
          <div className="row">
            <button type="button" className="secondary" onClick={onClose}><X size={16} /> Cancel</button>
            <button type="button" className="primary" onClick={editor.saveWorkflow}><Check size={16} /> Save Workflow</button>
          </div>
        </div>
        {editor.errorText ? <div className="workflow-workspace__error">{editor.errorText}</div> : null}
        <div className="workflow-workspace__grid">
          <StrategyWorkflowPalette
            onAddEntryRule={() => editor.addRule("entry")}
            onAddExitRule={() => editor.addRule("exit")}
            onAddOperatorToRule={editor.addOperatorToRule}
            onAddFeatureOperand={() => editor.addFreeOperand("operand-feature")}
            onAddConstOperand={() => editor.addFreeOperand("operand-const")}
            canAddEntryRule={editor.canAddEntryRule}
            canAddExitRule={editor.canAddExitRule}
            canAddOperatorToRule={editor.canAddOperatorToSelectedRule}
            entryRuleCount={editor.entryRuleCount}
            exitRuleCount={editor.exitRuleCount}
            selectedRuleConditionCount={editor.selectedRuleConditionCount}
            totalConditionCount={editor.totalConditionCount}
            limits={editor.resolvedLimits}
          />

          <div className="workflow-canvas strategy-workflow-canvas">
            <ReactFlow
              nodes={editor.nodes}
              edges={editor.edges}
              nodeTypes={nodeTypes}
              onNodesChange={editor.onNodesChange}
              onEdgesChange={editor.onEdgesChange}
              onConnect={editor.onConnect}
              onNodeClick={(_, node) => editor.setSelectedId(node.id)}
              onPaneClick={() => editor.setSelectedId(null)}
              fitView
              fitViewOptions={fitViewOptions}
            >
              <Background />
              <Controls />
            </ReactFlow>
          </div>

          <StrategyWorkflowInspector
            selectedNode={editor.selectedNode}
            ruleConditionCount={editor.selectedNode?.data.kind === "rule" ? editor.selectedRuleConditionCount : 0}
            featureOptions={featureOptions}
            onPatch={editor.patchSelected}
            onDelete={editor.removeSelected}
            onAddEntryRule={() => editor.addRule("entry")}
            onAddExitRule={() => editor.addRule("exit")}
          />
        </div>
      </div>
    </section>
  );
}
