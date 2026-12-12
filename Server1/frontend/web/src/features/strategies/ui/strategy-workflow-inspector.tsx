import { Plus, Trash2 } from "lucide-react";
import { STRATEGY_OPERATOR_OPTIONS } from "../lib/strategy-draft";
import { type StrategyGraphNode } from "../lib/strategy-workflow-graph";

type Props = {
  selectedNode: StrategyGraphNode | null;
  ruleConditionCount: number;
  featureOptions: string[];
  onPatch: (patch: Partial<StrategyGraphNode["data"]>) => void;
  onDelete: () => void;
  onAddEntryRule: () => void;
  onAddExitRule: () => void;
};

export function StrategyWorkflowInspector({
  selectedNode,
  ruleConditionCount,
  featureOptions,
  onPatch,
  onDelete,
  onAddEntryRule,
  onAddExitRule
}: Props) {
  return (
    <aside className="workflow-side-panel">
      <h4>Inspector</h4>
      {!selectedNode ? <p className="muted">Select a node.</p> : null}
      {selectedNode?.data.kind === "rule" ? (
        <div className="inspector-stack">
          <div className="status-badge status-badge--neutral">{selectedNode.data.scope}</div>
          {selectedNode.data.scope === "entry" ? (
            <label>
              Entry Action
              <select value={selectedNode.data.action || "LONG"} onChange={(event) => onPatch({ action: event.target.value as "LONG" | "SHORT" })}>
                <option value="LONG">LONG</option>
                <option value="SHORT">SHORT</option>
              </select>
            </label>
          ) : null}
          <label>
            Logic
            <select
              value={selectedNode.data.logic || "and"}
              onChange={(event) => onPatch({ logic: event.target.value as "and" | "or" })}
              disabled={ruleConditionCount <= 1}
            >
              <option value="and">AND (all conditions true)</option>
              <option value="or">OR (any condition true)</option>
            </select>
          </label>
          {ruleConditionCount <= 1 ? <p className="muted">With a single condition, AND/OR does not change the result.</p> : null}
          <button type="button" className="secondary" onClick={onDelete}><Trash2 size={14} /> Delete Rule</button>
        </div>
      ) : null}
      {selectedNode?.data.kind === "operator" ? (
        <div className="inspector-stack">
          <label>
            Operator
            <select value={selectedNode.data.operator || "<"} onChange={(event) => onPatch({ operator: event.target.value })}>
              {STRATEGY_OPERATOR_OPTIONS.map((operator) => <option key={operator} value={operator}>{operator}</option>)}
            </select>
          </label>
          <button type="button" className="secondary" onClick={onDelete}><Trash2 size={14} /> Delete Operator</button>
        </div>
      ) : null}
      {selectedNode?.data.kind === "operand-feature" ? (
        <div className="inspector-stack">
          <label>
            Feature
            <select value={selectedNode.data.feature || ""} onChange={(event) => onPatch({ feature: event.target.value })}>
              <option value="">Select...</option>
              {featureOptions.map((feature) => <option key={feature} value={feature}>{feature}</option>)}
            </select>
          </label>
          <button type="button" className="secondary" onClick={onDelete}><Trash2 size={14} /> Delete Operand</button>
        </div>
      ) : null}
      {selectedNode?.data.kind === "operand-const" ? (
        <div className="inspector-stack">
          <label>
            Const Value
            <input value={selectedNode.data.constValue || ""} onChange={(event) => onPatch({ constValue: event.target.value })} />
          </label>
          <button type="button" className="secondary" onClick={onDelete}><Trash2 size={14} /> Delete Operand</button>
        </div>
      ) : null}
      {selectedNode?.data.kind === "entry-root" ? (
        <button type="button" className="secondary" onClick={onAddEntryRule}><Plus size={14} /> Entry Rule</button>
      ) : null}
      {selectedNode?.data.kind === "exit-root" ? (
        <button type="button" className="secondary" onClick={onAddExitRule}><Plus size={14} /> Exit Rule</button>
      ) : null}
    </aside>
  );
}
