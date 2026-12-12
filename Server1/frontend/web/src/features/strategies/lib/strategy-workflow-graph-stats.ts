import { type StrategyGraphEdge } from "./strategy-workflow-graph";

export function countRulesForScope(edges: StrategyGraphEdge[], scope: "entry" | "exit") {
  const rootId = scope === "entry" ? "entry-root" : "exit-root";
  return edges.filter((edge) => edge.source === rootId && edge.targetHandle === "in").length;
}

export function countOperatorsForRule(edges: StrategyGraphEdge[], ruleId: string) {
  return edges.filter((edge) => edge.source === ruleId && edge.targetHandle === "rule_in").length;
}

export function countTotalConnectedConditions(edges: StrategyGraphEdge[]) {
  return edges.filter((edge) => edge.targetHandle === "rule_in").length;
}
