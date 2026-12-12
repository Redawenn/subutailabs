import { type ConditionDraft, type EntryRuleDraft, type ExitRuleDraft } from "./strategy-draft";
import { asLimitOrMax } from "./strategy-workflow-limits";
import {
  ENTRY_ROOT_ID,
  EXIT_ROOT_ID,
  STRATEGY_GRAPH_OPERATORS,
  isOperand,
  type StrategyGraphEdge,
  type StrategyGraphNode
} from "./strategy-workflow-graph-types";

type ParseIssue = { message: string };

type StrategyGraphValidationLimits = {
  maxEntryRules?: number;
  maxExitRules?: number;
  maxConditionsPerRule?: number;
  maxTotalConditions?: number;
};

type OperandValue =
  | { kind: "feature"; feature: string }
  | { kind: "const"; value: number };

type ParseRule = {
  id: string;
  scope: "entry" | "exit";
  action: "LONG" | "SHORT";
  logic: "and" | "or";
  y: number;
  operators: Array<{
    id: string;
    y: number;
    operator: string;
    left: OperandValue;
    right: OperandValue;
  }>;
};

const SWAP_OPERATOR_MAP: Record<string, string> = {
  "<": ">",
  "<=": ">=",
  ">": "<",
  ">=": "<=",
  "==": "==",
  "!=": "!="
};

function sortByYThenId<T extends { id: string; y: number }>(list: T[]): T[] {
  return [...list].sort((a, b) => (a.y === b.y ? a.id.localeCompare(b.id) : a.y - b.y));
}

function parseFiniteNumber(raw: string): number | null {
  const value = Number(String(raw || "").trim());
  return Number.isFinite(value) ? value : null;
}

function edgeListByTarget(edges: StrategyGraphEdge[]) {
  const map = new Map<string, StrategyGraphEdge[]>();
  edges.forEach((edge) => {
    const list = map.get(edge.target) || [];
    list.push(edge);
    map.set(edge.target, list);
  });
  return map;
}

function edgeListBySource(edges: StrategyGraphEdge[]) {
  const map = new Map<string, StrategyGraphEdge[]>();
  edges.forEach((edge) => {
    const list = map.get(edge.source) || [];
    list.push(edge);
    map.set(edge.source, list);
  });
  return map;
}

function parseOperand(node: StrategyGraphNode): OperandValue | null {
  if (node.data.kind === "operand-feature") {
    const feature = String(node.data.feature || "").trim();
    if (!feature) return null;
    return { kind: "feature", feature };
  }
  if (node.data.kind === "operand-const") {
    const value = parseFiniteNumber(String(node.data.constValue || ""));
    if (value === null) return null;
    return { kind: "const", value };
  }
  return null;
}

function normalizeCondition(
  operator: string,
  left: OperandValue,
  right: OperandValue
): { operator: string; leftFeature: string; right: { kind: "feature"; feature: string } | { kind: "const"; value: number } } | null {
  if (left.kind === "feature") {
    return {
      operator,
      leftFeature: left.feature,
      right: right.kind === "feature" ? { kind: "feature", feature: right.feature } : { kind: "const", value: right.value }
    };
  }
  if (right.kind !== "feature") return null;
  if (!(operator in SWAP_OPERATOR_MAP)) return null;
  return {
    operator: SWAP_OPERATOR_MAP[operator],
    leftFeature: right.feature,
    right: { kind: "const", value: left.value }
  };
}

function pushIssue(issues: ParseIssue[], message: string) {
  issues.push({ message });
}

export function validateAndBuildRulesFromGraph(
  nodes: StrategyGraphNode[],
  edges: StrategyGraphEdge[],
  featureOptions: string[],
  limits?: StrategyGraphValidationLimits
): { entryRules: EntryRuleDraft[]; exitRules: ExitRuleDraft[]; errorText: string } {
  const issues: ParseIssue[] = [];
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const targetMap = edgeListByTarget(edges);
  const sourceMap = edgeListBySource(edges);
  const featureSet = new Set(featureOptions.map((item) => item.trim()).filter(Boolean));

  edges.forEach((edge) => {
    const source = nodeById.get(edge.source);
    const target = nodeById.get(edge.target);
    if (!source || !target) {
      pushIssue(issues, "Some connections point to missing nodes.");
      return;
    }
    const handle = String(edge.targetHandle || "");
    const valid =
      (source.data.kind.endsWith("root") && target.data.kind === "rule" && handle === "in") ||
      (source.data.kind === "rule" && target.data.kind === "operator" && handle === "rule_in") ||
      (isOperand(source.data.kind) && target.data.kind === "operator" && (handle === "left_in" || handle === "right_in"));
    if (!valid) {
      pushIssue(issues, "There is a meaningless connection. Only root->rule, rule->operator and operand->operator connections are valid.");
    }
  });

  const parsedRules: ParseRule[] = [];
  nodes.filter((node) => node.data.kind === "rule").forEach((ruleNode) => {
    const incoming = (targetMap.get(ruleNode.id) || []).filter((edge) => edge.targetHandle === "in");
    if (incoming.length !== 1) {
      pushIssue(issues, "Every rule must be connected to exactly one root.");
      return;
    }
    const scope = incoming[0].source === ENTRY_ROOT_ID ? "entry" : incoming[0].source === EXIT_ROOT_ID ? "exit" : null;
    if (!scope) {
      pushIssue(issues, "A rule can only connect to the Entry/Exit root.");
      return;
    }
    const operatorEdges = (sourceMap.get(ruleNode.id) || []).filter((edge) => edge.targetHandle === "rule_in");
    if (operatorEdges.length < 1) {
      pushIssue(issues, "Every rule must contain at least one operator.");
      return;
    }

    const parsedRule: ParseRule = {
      id: ruleNode.id,
      scope,
      action: scope === "entry" ? (ruleNode.data.action === "SHORT" ? "SHORT" : "LONG") : "LONG",
      logic: ruleNode.data.logic === "or" ? "or" : "and",
      y: ruleNode.position.y,
      operators: []
    };

    operatorEdges.forEach((operatorEdge) => {
      const operatorNode = nodeById.get(operatorEdge.target);
      if (!operatorNode || operatorNode.data.kind !== "operator") {
        pushIssue(issues, "Operator connected from the rule not found.");
        return;
      }
      const operator = String(operatorNode.data.operator || "").trim();
      if (!STRATEGY_GRAPH_OPERATORS.has(operator)) {
        pushIssue(issues, "The operator selection is not valid.");
        return;
      }

      const operatorIncoming = targetMap.get(operatorNode.id) || [];
      const leftEdge = operatorIncoming.find((edge) => edge.targetHandle === "left_in");
      const rightEdge = operatorIncoming.find((edge) => edge.targetHandle === "right_in");
      if (!leftEdge || !rightEdge) {
        pushIssue(issues, "Left and right operands are required for every operator.");
        return;
      }
      const leftNode = nodeById.get(leftEdge.source);
      const rightNode = nodeById.get(rightEdge.source);
      if (!leftNode || !rightNode) {
        pushIssue(issues, "Operator operand node not found.");
        return;
      }

      const left = parseOperand(leftNode);
      const right = parseOperand(rightNode);
      if (!left || !right) {
        pushIssue(issues, "Invalid operand value. Check the feature selection or the number value.");
        return;
      }

      if (left.kind === "feature" && !featureSet.has(left.feature)) {
        pushIssue(issues, `The left feature is not in the feature set: ${left.feature}`);
        return;
      }
      if (right.kind === "feature" && !featureSet.has(right.feature)) {
        pushIssue(issues, `The right feature is not in the feature set: ${right.feature}`);
        return;
      }

      const normalized = normalizeCondition(operator, left, right);
      if (!normalized) {
        pushIssue(issues, "The condition could not be converted to the backend format. The left side must be a feature, or the comparison must be swappable with a feature.");
        return;
      }

      parsedRule.operators.push({
        id: operatorNode.id,
        y: operatorNode.position.y,
        operator: normalized.operator,
        left: { kind: "feature", feature: normalized.leftFeature },
        right: normalized.right
      });
    });

    parsedRules.push(parsedRule);
  });

  nodes.forEach((node) => {
    if (node.data.kind === "entry-root" || node.data.kind === "exit-root") return;
    const incomingCount = (targetMap.get(node.id) || []).length;
    const outgoingCount = (sourceMap.get(node.id) || []).length;
    if (incomingCount + outgoingCount === 0) {
      pushIssue(issues, "A disconnected node was found. Complete its connections or delete it before saving.");
    }
  });

  if (issues.length > 0) {
    const uniqueMessages = Array.from(new Set(issues.map((item) => item.message)));
    return { entryRules: [], exitRules: [], errorText: uniqueMessages.join(" ") };
  }

  const sortedRules = sortByYThenId(parsedRules);
  const entryRules: EntryRuleDraft[] = [];
  const exitRules: ExitRuleDraft[] = [];
  sortedRules.forEach((rule) => {
    const conditions: ConditionDraft[] = sortByYThenId(rule.operators).map((item) => ({
      left: item.left.kind === "feature" ? item.left.feature : "",
      operator: item.operator,
      rightKind: item.right.kind === "feature" ? "feature" : "const",
      rightValue: item.right.kind === "const" ? String(item.right.value) : "0",
      rightFeature: item.right.kind === "feature" ? item.right.feature : ""
    }));
    if (rule.scope === "entry") {
      entryRules.push({
        action: rule.action,
        logic: rule.logic,
        conditions
      });
    } else {
      exitRules.push({
        logic: rule.logic,
        conditions
      });
    }
  });

  if (entryRules.length < 1) {
    return { entryRules: [], exitRules: [], errorText: "At least one entry rule is required." };
  }
  const maxEntryRules = asLimitOrMax(limits?.maxEntryRules);
  const maxExitRules = asLimitOrMax(limits?.maxExitRules);
  const maxConditionsPerRule = asLimitOrMax(limits?.maxConditionsPerRule);
  const maxTotalConditions = asLimitOrMax(limits?.maxTotalConditions);

  if (entryRules.length > maxEntryRules) {
    return { entryRules: [], exitRules: [], errorText: `Entry rule limit exceeded (${entryRules.length}/${maxEntryRules}).` };
  }
  if (exitRules.length > maxExitRules) {
    return { entryRules: [], exitRules: [], errorText: `Exit rule limit exceeded (${exitRules.length}/${maxExitRules}).` };
  }
  const allRules = [...entryRules, ...exitRules];
  let totalConditions = 0;
  for (const rule of allRules) {
    const conditionCount = Array.isArray(rule.conditions) ? rule.conditions.length : 0;
    if (conditionCount > maxConditionsPerRule) {
      return { entryRules: [], exitRules: [], errorText: `Rule condition limit exceeded (${conditionCount}/${maxConditionsPerRule}).` };
    }
    totalConditions += conditionCount;
  }
  if (totalConditions > maxTotalConditions) {
    return { entryRules: [], exitRules: [], errorText: `Total condition limit exceeded (${totalConditions}/${maxTotalConditions}).` };
  }
  return { entryRules, exitRules, errorText: "" };
}
