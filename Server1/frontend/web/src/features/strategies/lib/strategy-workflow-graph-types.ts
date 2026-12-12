import { type Edge, type Node } from "@xyflow/react";
import { STRATEGY_OPERATOR_OPTIONS, type EntryRuleDraft, type ExitRuleDraft } from "./strategy-draft";

export type StrategyGraphScope = "entry" | "exit";
export type StrategyGraphNodeKind =
  | "entry-root"
  | "exit-root"
  | "rule"
  | "operator"
  | "operand-feature"
  | "operand-const";

export type StrategyGraphNodeData = {
  kind: StrategyGraphNodeKind;
  scope?: StrategyGraphScope;
  action?: "LONG" | "SHORT";
  logic?: "and" | "or";
  operator?: string;
  feature?: string;
  constValue?: string;
};

export type StrategyGraphNode = Node<StrategyGraphNodeData>;
export type StrategyGraphEdge = Edge;

export type StrategyWorkflowRules = {
  entryRules: EntryRuleDraft[];
  exitRules: ExitRuleDraft[];
};

export const STRATEGY_GRAPH_OPERATORS = new Set<string>([...STRATEGY_OPERATOR_OPTIONS]);

export const ENTRY_ROOT_ID = "entry-root";
export const EXIT_ROOT_ID = "exit-root";

export function isOperand(kind: StrategyGraphNodeKind) {
  return kind === "operand-feature" || kind === "operand-const";
}

