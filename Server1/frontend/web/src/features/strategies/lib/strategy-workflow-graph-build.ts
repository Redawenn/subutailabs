import { type EntryRuleDraft, type ExitRuleDraft } from "./strategy-draft";
import {
  ENTRY_ROOT_ID,
  EXIT_ROOT_ID,
  type StrategyGraphEdge,
  type StrategyGraphNode,
  type StrategyGraphScope
} from "./strategy-workflow-graph-types";

const ROOT_X = 1080;
const RULE_X = 850;
const OPERATOR_X = 560;
const OPERAND_X = 260;
const ENTRY_ROOT_Y = 118;
const RULE_Y_STEP = 330;
const SECTION_GAP = 170;
const CONDITION_Y_STEP = 164;

function rootNode(kind: "entry-root" | "exit-root", y: number): StrategyGraphNode {
  return {
    id: kind,
    type: "strategyNode",
    position: { x: ROOT_X, y },
    data: { kind }
  };
}

function ruleNode(
  id: string,
  scope: StrategyGraphScope,
  action: "LONG" | "SHORT",
  logic: "and" | "or",
  y: number
): StrategyGraphNode {
  return {
    id,
    type: "strategyNode",
    position: { x: RULE_X, y },
    data: { kind: "rule", scope, action, logic }
  };
}

function operatorNode(id: string, operator: string, y: number): StrategyGraphNode {
  return {
    id,
    type: "strategyNode",
    position: { x: OPERATOR_X, y },
    data: { kind: "operator", operator }
  };
}

function featureOperandNode(id: string, feature: string, y: number): StrategyGraphNode {
  return {
    id,
    type: "strategyNode",
    position: { x: OPERAND_X, y },
    data: { kind: "operand-feature", feature }
  };
}

function constOperandNode(id: string, value: string, y: number): StrategyGraphNode {
  return {
    id,
    type: "strategyNode",
    position: { x: OPERAND_X, y },
    data: { kind: "operand-const", constValue: value }
  };
}

export function buildGraphFromRules(entryRules: EntryRuleDraft[], exitRules: ExitRuleDraft[]): {
  nodes: StrategyGraphNode[];
  edges: StrategyGraphEdge[];
} {
  const nodes: StrategyGraphNode[] = [];
  const edges: StrategyGraphEdge[] = [];

  const entryHeight = Math.max(1, entryRules.length) * RULE_Y_STEP;
  const exitRootY = ENTRY_ROOT_Y + entryHeight + SECTION_GAP;
  nodes.push(rootNode("entry-root", ENTRY_ROOT_Y));
  nodes.push(rootNode("exit-root", exitRootY));

  const scopeRules: Array<{ scope: StrategyGraphScope; rules: Array<EntryRuleDraft | ExitRuleDraft>; rootY: number }> = [
    { scope: "entry", rules: entryRules, rootY: ENTRY_ROOT_Y },
    { scope: "exit", rules: exitRules, rootY: exitRootY }
  ];

  scopeRules.forEach(({ scope, rules, rootY }) => {
    const safeRules = rules.length > 0
      ? rules
      : [scope === "entry" ? { action: "LONG", logic: "and", conditions: [] } : { logic: "or", conditions: [] }];
    safeRules.forEach((rule, ruleIndex) => {
      const ruleId = `${scope}-rule-${ruleIndex + 1}`;
      const ruleY = rootY - 24 + ruleIndex * RULE_Y_STEP;
      const action = "action" in rule && rule.action === "SHORT" ? "SHORT" : "LONG";
      const logic = rule.logic === "or" ? "or" : "and";
      nodes.push(ruleNode(ruleId, scope, action, logic, ruleY));
      edges.push({
        id: `${scope}-root-to-${ruleId}`,
        source: scope === "entry" ? ENTRY_ROOT_ID : EXIT_ROOT_ID,
        target: ruleId,
        targetHandle: "in",
        type: "smoothstep"
      });

      const conditions = Array.isArray(rule.conditions) ? rule.conditions : [];
      conditions.forEach((condition, condIndex) => {
        const operatorId = `${scope}-rule-${ruleIndex + 1}-operator-${condIndex + 1}`;
        const operatorY = ruleY - ((conditions.length - 1) * CONDITION_Y_STEP) / 2 + condIndex * CONDITION_Y_STEP;
        const leftOperandId = `${operatorId}-left`;
        const rightOperandId = `${operatorId}-right`;
        nodes.push(operatorNode(operatorId, condition.operator || "<", operatorY));
        nodes.push(featureOperandNode(leftOperandId, condition.left || "", operatorY - 42));
        if (condition.rightKind === "feature") {
          nodes.push(featureOperandNode(rightOperandId, condition.rightFeature || "", operatorY + 42));
        } else {
          nodes.push(constOperandNode(rightOperandId, condition.rightValue || "0", operatorY + 42));
        }
        edges.push({
          id: `${ruleId}-to-${operatorId}`,
          source: ruleId,
          target: operatorId,
          targetHandle: "rule_in",
          type: "smoothstep"
        });
        edges.push({
          id: `${leftOperandId}-to-${operatorId}`,
          source: leftOperandId,
          target: operatorId,
          targetHandle: "left_in",
          type: "smoothstep"
        });
        edges.push({
          id: `${rightOperandId}-to-${operatorId}`,
          source: rightOperandId,
          target: operatorId,
          targetHandle: "right_in",
          type: "smoothstep"
        });
      });
    });
  });

  return { nodes, edges };
}
