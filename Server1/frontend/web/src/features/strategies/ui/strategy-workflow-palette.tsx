import { Plus } from "lucide-react";
import { type StrategyWorkflowLimits } from "../lib/strategy-workflow-limits";

type Props = {
  onAddEntryRule: () => void;
  onAddExitRule: () => void;
  onAddOperatorToRule: () => void;
  onAddFeatureOperand: () => void;
  onAddConstOperand: () => void;
  canAddEntryRule: boolean;
  canAddExitRule: boolean;
  canAddOperatorToRule: boolean;
  entryRuleCount: number;
  exitRuleCount: number;
  selectedRuleConditionCount: number;
  totalConditionCount: number;
  limits: StrategyWorkflowLimits;
};

export function StrategyWorkflowPalette({
  onAddEntryRule,
  onAddExitRule,
  onAddOperatorToRule,
  onAddFeatureOperand,
  onAddConstOperand,
  canAddEntryRule,
  canAddExitRule,
  canAddOperatorToRule,
  entryRuleCount,
  exitRuleCount,
  selectedRuleConditionCount,
  totalConditionCount,
  limits
}: Props) {
  return (
    <aside className="workflow-side-panel">
      <h4>Palette</h4>
      <div className="palette-group">
        <span>Rules</span>
        <button type="button" className="palette-button" onClick={onAddEntryRule} disabled={!canAddEntryRule}><Plus size={14} /> Entry Rule</button>
        <button type="button" className="palette-button" onClick={onAddExitRule} disabled={!canAddExitRule}><Plus size={14} /> Exit Rule</button>
        <button type="button" className="palette-button" onClick={onAddOperatorToRule} disabled={!canAddOperatorToRule}><Plus size={14} /> Operator to Rule</button>
      </div>
      <div className="palette-group">
        <span>Operands</span>
        <button type="button" className="palette-button" onClick={onAddFeatureOperand}><Plus size={14} /> Feature Operand</button>
        <button type="button" className="palette-button" onClick={onAddConstOperand}><Plus size={14} /> Const Operand</button>
      </div>
      <div className="summary-list" style={{ marginTop: 12 }}>
        <div className="summary-row"><span>Entry</span><strong>{entryRuleCount}/{limits.maxEntryRules}</strong></div>
        <div className="summary-row"><span>Exit</span><strong>{exitRuleCount}/{limits.maxExitRules}</strong></div>
        <div className="summary-row"><span>Rule Conditions</span><strong>{selectedRuleConditionCount}/{limits.maxConditionsPerRule}</strong></div>
        <div className="summary-row"><span>Total Conditions</span><strong>{totalConditionCount}/{limits.maxTotalConditions}</strong></div>
      </div>
      <p className="muted">Adding an operator does not add operands automatically. Connection rules: root-&gt;rule, rule-&gt;operator, operand-&gt;operator(left/right).</p>
    </aside>
  );
}
