import { addEdge, useEdgesState, useNodesState, type Connection, type Edge } from "@xyflow/react";
import { useMemo, useState } from "react";
import {
  countOperatorsForRule,
  countRulesForScope,
  countTotalConnectedConditions
} from "../lib/strategy-workflow-graph-stats";
import {
  normalizeStrategyWorkflowLimits,
  type StrategyWorkflowLimits
} from "../lib/strategy-workflow-limits";
import { type EntryRuleDraft, type ExitRuleDraft } from "../lib/strategy-draft";
import {
  buildGraphFromRules,
  type StrategyGraphEdge,
  type StrategyGraphNode,
  validateAndBuildRulesFromGraph
} from "../lib/strategy-workflow-graph";

const RULE_X = 850;
const OPERAND_X = 260;
const OPERATOR_X = 560;

type Params = {
  entryRules: EntryRuleDraft[];
  exitRules: ExitRuleDraft[];
  featureOptions: string[];
  limits: StrategyWorkflowLimits;
  onApply: (entryRules: EntryRuleDraft[], exitRules: ExitRuleDraft[]) => void;
  onClose: () => void;
};

function nextId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1_000_000)}`;
}

function isOperand(kind: StrategyGraphNode["data"]["kind"]) {
  return kind === "operand-feature" || kind === "operand-const";
}

export function useStrategyWorkflowEditor({
  entryRules,
  exitRules,
  featureOptions,
  limits,
  onApply,
  onClose
}: Params) {
  const resolvedLimits = useMemo(() => normalizeStrategyWorkflowLimits(limits), [limits]);
  const initial = useMemo(() => buildGraphFromRules(entryRules, exitRules), [entryRules, exitRules]);
  const [nodes, setNodes, onNodesChange] = useNodesState<StrategyGraphNode>(initial.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<StrategyGraphEdge>(initial.edges);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [errorText, setErrorText] = useState("");
  const selectedNode = nodes.find((node) => node.id === selectedId) || null;

  const selectedRuleId = useMemo(() => {
    if (!selectedNode) return null;
    if (selectedNode.data.kind === "rule") return selectedNode.id;
    if (selectedNode.data.kind !== "operator") return null;
    const ownerEdge = edges.find((edge) => edge.target === selectedNode.id && edge.targetHandle === "rule_in");
    return ownerEdge?.source || null;
  }, [selectedNode, edges]);

  const entryRuleCount = useMemo(() => countRulesForScope(edges, "entry"), [edges]);
  const exitRuleCount = useMemo(() => countRulesForScope(edges, "exit"), [edges]);
  const totalConditionCount = useMemo(() => countTotalConnectedConditions(edges), [edges]);
  const selectedRuleConditionCount = useMemo(() => {
    if (!selectedRuleId) return 0;
    return countOperatorsForRule(edges, selectedRuleId);
  }, [edges, selectedRuleId]);
  const canAddEntryRule = entryRuleCount < resolvedLimits.maxEntryRules;
  const canAddExitRule = exitRuleCount < resolvedLimits.maxExitRules;
  const canAddOperatorToSelectedRule = Boolean(
    selectedRuleId &&
    selectedRuleConditionCount < resolvedLimits.maxConditionsPerRule &&
    totalConditionCount < resolvedLimits.maxTotalConditions
  );

  const patchSelected = (patch: Partial<StrategyGraphNode["data"]>) => {
    if (!selectedId) return;
    setNodes((current) => current.map((node) => (
      node.id === selectedId ? { ...node, data: { ...node.data, ...patch } } : node
    )));
    setErrorText("");
  };

  const removeSelected = () => {
    if (!selectedNode) return;
    if (selectedNode.data.kind.endsWith("root")) return;
    setNodes((current) => current.filter((node) => node.id !== selectedNode.id));
    setEdges((current) => current.filter((edge) => edge.source !== selectedNode.id && edge.target !== selectedNode.id));
    setSelectedId(null);
    setErrorText("");
  };

  const addRule = (scope: "entry" | "exit") => {
    const currentCount = countRulesForScope(edges, scope);
    const scopeLimit = scope === "entry" ? resolvedLimits.maxEntryRules : resolvedLimits.maxExitRules;
    if (currentCount >= scopeLimit) {
      setErrorText(`${scope.toUpperCase()} rule limit reached (${currentCount}/${scopeLimit}).`);
      return;
    }
    const id = nextId(`${scope}-rule`);
    const y = 140 + nodes.filter((node) => node.data.kind === "rule").length * 130;
    setNodes((current) => [
      ...current,
      {
        id,
        type: "strategyNode",
        position: { x: RULE_X, y },
        data: {
          kind: "rule",
          scope,
          action: scope === "entry" ? "LONG" : "LONG",
          logic: scope === "entry" ? "and" : "or"
        }
      }
    ]);
    setEdges((current) => [
      ...current,
      {
        id: nextId("edge-root-rule"),
        source: scope === "entry" ? "entry-root" : "exit-root",
        target: id,
        targetHandle: "in",
        type: "smoothstep"
      }
    ]);
    setSelectedId(id);
    setErrorText("");
  };

  const addFreeOperand = (kind: "operand-feature" | "operand-const") => {
    const id = nextId(kind === "operand-feature" ? "feature" : "const");
    const y = 200 + nodes.filter((node) => isOperand(node.data.kind)).length * 52;
    setNodes((current) => [
      ...current,
      {
        id,
        type: "strategyNode",
        position: { x: OPERAND_X, y },
        data: kind === "operand-feature"
          ? { kind, feature: featureOptions[0] || "" }
          : { kind, constValue: "0" }
      }
    ]);
    setSelectedId(id);
    setErrorText("");
  };

  const addOperatorToRule = () => {
    if (!selectedRuleId) {
      setErrorText("Select a rule node first to add an operator.");
      return;
    }
    const ruleNode = nodes.find((node) => node.id === selectedRuleId);
    if (!ruleNode) {
      setErrorText("Selected rule not found.");
      return;
    }
    const perRuleCount = countOperatorsForRule(edges, selectedRuleId);
    if (perRuleCount >= resolvedLimits.maxConditionsPerRule) {
      setErrorText(`Condition limit reached for this rule (${perRuleCount}/${resolvedLimits.maxConditionsPerRule}).`);
      return;
    }
    const connectedConditions = countTotalConnectedConditions(edges);
    if (connectedConditions >= resolvedLimits.maxTotalConditions) {
      setErrorText(`Total condition limit reached (${connectedConditions}/${resolvedLimits.maxTotalConditions}).`);
      return;
    }
    const operatorId = nextId("operator");
    const siblingCount = edges.filter((edge) => edge.source === selectedRuleId && edge.targetHandle === "rule_in").length;
    const y = ruleNode.position.y + siblingCount * 120;
    setNodes((current) => [
      ...current,
      { id: operatorId, type: "strategyNode", position: { x: OPERATOR_X, y }, data: { kind: "operator", operator: "<" } }
    ]);
    setEdges((current) => [
      ...current,
      { id: nextId("edge-rule-operator"), source: selectedRuleId, target: operatorId, targetHandle: "rule_in", type: "smoothstep" }
    ]);
    setSelectedId(operatorId);
    setErrorText("");
  };

  const onConnect = (connection: Connection) => {
    const sourceId = String(connection.source || "");
    const targetId = String(connection.target || "");
    if (!sourceId || !targetId || sourceId === targetId) return;
    const source = nodes.find((node) => node.id === sourceId);
    const target = nodes.find((node) => node.id === targetId);
    if (!source || !target) return;
    const sourceKind = source.data.kind;
    const targetKind = target.data.kind;
    const handle = String(connection.targetHandle || "");
    const isValid =
      (sourceKind.endsWith("root") && targetKind === "rule" && handle === "in") ||
      (sourceKind === "rule" && targetKind === "operator" && handle === "rule_in") ||
      (isOperand(sourceKind) && targetKind === "operator" && (handle === "left_in" || handle === "right_in"));
    if (!isValid) {
      setErrorText("Invalid connection. Only Root->Rule, Rule->Operator and Operand->Operator connections are allowed.");
      return;
    }
    if (handle === "in") {
      const scope: "entry" | "exit" | null =
        sourceId === "entry-root" ? "entry" :
          sourceId === "exit-root" ? "exit" : null;
      if (!scope) {
        setErrorText("A rule can only connect to the Entry/Exit root.");
        return;
      }
      const existingRootEdge = edges.find((edge) => edge.target === targetId && edge.targetHandle === "in");
      const currentScopeCount = countRulesForScope(edges, scope);
      const nextScopeCount = existingRootEdge
        ? (existingRootEdge.source === sourceId ? currentScopeCount : currentScopeCount + 1)
        : currentScopeCount + 1;
      const scopeLimit = scope === "entry" ? resolvedLimits.maxEntryRules : resolvedLimits.maxExitRules;
      if (nextScopeCount > scopeLimit) {
        setErrorText(`This would exceed the ${scope.toUpperCase()} rule limit (${currentScopeCount}/${scopeLimit}).`);
        return;
      }
    }
    if (handle === "rule_in") {
      const existingRuleEdge = edges.find((edge) => edge.target === targetId && edge.targetHandle === "rule_in");
      const currentRuleConditionCount = countOperatorsForRule(edges, sourceId);
      const nextRuleConditionCount = existingRuleEdge
        ? (existingRuleEdge.source === sourceId ? currentRuleConditionCount : currentRuleConditionCount + 1)
        : currentRuleConditionCount + 1;
      if (nextRuleConditionCount > resolvedLimits.maxConditionsPerRule) {
        setErrorText(`This would exceed the condition limit for this rule (${currentRuleConditionCount}/${resolvedLimits.maxConditionsPerRule}).`);
        return;
      }
      const currentTotalConditions = countTotalConnectedConditions(edges);
      const nextTotalConditions = existingRuleEdge ? currentTotalConditions : currentTotalConditions + 1;
      if (nextTotalConditions > resolvedLimits.maxTotalConditions) {
        setErrorText(`This would exceed the total condition limit (${currentTotalConditions}/${resolvedLimits.maxTotalConditions}).`);
        return;
      }
    }

    setEdges((current) => {
      const filtered = current.filter((edge) => {
        if (edge.target !== targetId) return true;
        if (handle === "in" && edge.targetHandle === "in") return false;
        if (edge.targetHandle === handle && (handle === "rule_in" || handle === "left_in" || handle === "right_in")) return false;
        return true;
      });
      return addEdge({ ...connection, targetHandle: handle, type: "smoothstep" }, filtered as Edge[]);
    });
    setErrorText("");
  };

  const saveWorkflow = () => {
    const parsed = validateAndBuildRulesFromGraph(nodes, edges, featureOptions, resolvedLimits);
    if (parsed.errorText) {
      setErrorText(parsed.errorText);
      return;
    }
    onApply(parsed.entryRules, parsed.exitRules);
    onClose();
  };

  return {
    nodes,
    edges,
    selectedNode,
    errorText,
    resolvedLimits,
    entryRuleCount,
    exitRuleCount,
    totalConditionCount,
    selectedRuleConditionCount,
    canAddEntryRule,
    canAddExitRule,
    canAddOperatorToSelectedRule,
    onNodesChange,
    onEdgesChange,
    setSelectedId,
    addRule,
    addFreeOperand,
    addOperatorToRule,
    patchSelected,
    removeSelected,
    onConnect,
    saveWorkflow
  };
}
