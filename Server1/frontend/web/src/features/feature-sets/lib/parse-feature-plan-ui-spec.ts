import {
  type BinaryOp,
  type BuiltinFeature,
  type CompareOp,
  type FeatureCard,
  type FeatureNode,
  type LogicOp,
  type NodeType,
  type SourceField,
  type TransformOp,
  type WindowOp
} from "../model/types";
import { SOURCE_OPTIONS } from "../constants";
import { buildCreateTemplateNodes } from "./card-factory";

type ParseResult =
  | { ok: true; cards: FeatureCard[] }
  | { ok: false; message: string };

const SOURCE_FIELDS = new Set<SourceField>(SOURCE_OPTIONS.map((item) => item.value));
const NODE_TYPES = new Set<NodeType>([
  "source",
  "const",
  "window_op",
  "transform_op",
  "binary_op",
  "compare_op",
  "logic_op",
  "if_else",
  "output"
]);

const WINDOW_OPS = new Set<WindowOp>(["mean", "min", "max", "std", "sum"]);
const TRANSFORM_OPS = new Set<TransformOp>(["log", "abs", "clip", "zscore", "minmax", "lag", "diff", "pct_change"]);
const BINARY_OPS = new Set<BinaryOp>(["add", "sub", "mul", "div"]);
const COMPARE_OPS = new Set<CompareOp>(["gt", "gte", "lt", "lte", "eq", "neq"]);
const LOGIC_OPS = new Set<LogicOp>(["and", "or", "not"]);

function asRecord(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return null;
  }
  return value as Record<string, unknown>;
}

function asNodeType(value: unknown): NodeType | null {
  const normalized = String(value || "").trim().toLowerCase();
  return NODE_TYPES.has(normalized as NodeType) ? (normalized as NodeType) : null;
}

function asString(value: unknown): string {
  return String(value || "").trim();
}

function asScalar(value: unknown): string | number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed ? trimmed : undefined;
  }
  return undefined;
}

function withUiPosition(node: FeatureNode, rawNode: Record<string, unknown>, index: number): FeatureNode {
  const rawUi = asRecord(rawNode.ui);
  const rawPosition = rawUi ? asRecord(rawUi.position) : null;
  const fallback = { x: 120 + (index % 4) * 210, y: 120 + Math.floor(index / 4) * 140 };
  if (!rawPosition) {
    return { ...node, ui: { position: fallback } };
  }
  const x = Number(rawPosition.x);
  const y = Number(rawPosition.y);
  return {
    ...node,
    ui: {
      position: {
        x: Number.isFinite(x) ? x : fallback.x,
        y: Number.isFinite(y) ? y : fallback.y
      }
    }
  };
}

function parseSelectCard(card: Record<string, unknown>, cardId: string): FeatureCard {
  const builtin = (asString(card.builtin_key || card.feature_name || "rsi") || "rsi") as BuiltinFeature;
  const featureName = asString(card.feature_name) || builtin;
  const builtinParams = asRecord(card.builtin_params) || {};
  const builtinOutput = asString(card.builtin_output) || undefined;
  const normalizedBuiltinParams: Record<string, string | number | boolean> = {};
  Object.entries(builtinParams).forEach(([key, value]) => {
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
      normalizedBuiltinParams[key] = value;
    }
  });
  return {
    id: cardId,
    mode: "select",
    builtinKey: builtin,
    builtinParams: normalizedBuiltinParams,
    builtinOutput,
    featureName,
    nodes: buildCreateTemplateNodes(),
    createCompleted: false,
    createCollapsed: false
  };
}

function parseNode(rawNode: Record<string, unknown>, index: number): FeatureNode | null {
  const type = asNodeType(rawNode.type);
  if (!type) {
    return null;
  }
  const id = asString(rawNode.id) || `n${index + 1}`;

  if (type === "source") {
    const source = asString(rawNode.source).toLowerCase();
    if (!SOURCE_FIELDS.has(source as SourceField)) {
      return null;
    }
    return withUiPosition({ id, type, source: source as SourceField }, rawNode, index);
  }

  if (type === "const") {
    return withUiPosition({ id, type, value: asScalar(rawNode.value) }, rawNode, index);
  }

  if (type === "window_op") {
    const op = asString(rawNode.op).toLowerCase();
    if (!WINDOW_OPS.has(op as WindowOp)) {
      return null;
    }
    return withUiPosition(
      { id, type, op: op as WindowOp, input: asString(rawNode.input), window: asScalar(rawNode.window) },
      rawNode,
      index
    );
  }

  if (type === "transform_op") {
    const op = asString(rawNode.op).toLowerCase();
    if (!TRANSFORM_OPS.has(op as TransformOp)) {
      return null;
    }
    return withUiPosition({
      id,
      type,
      op: op as TransformOp,
      input: asString(rawNode.input),
      periods: asScalar(rawNode.periods),
      window: asScalar(rawNode.window),
      min_value: asScalar(rawNode.min_value),
      max_value: asScalar(rawNode.max_value)
    }, rawNode, index);
  }

  if (type === "binary_op") {
    const op = asString(rawNode.op).toLowerCase();
    if (!BINARY_OPS.has(op as BinaryOp)) {
      return null;
    }
    return withUiPosition(
      { id, type, op: op as BinaryOp, left: asString(rawNode.left), right: asString(rawNode.right) },
      rawNode,
      index
    );
  }

  if (type === "compare_op") {
    const op = asString(rawNode.op).toLowerCase();
    if (!COMPARE_OPS.has(op as CompareOp)) {
      return null;
    }
    return withUiPosition(
      { id, type, op: op as CompareOp, left: asString(rawNode.left), right: asString(rawNode.right) },
      rawNode,
      index
    );
  }

  if (type === "logic_op") {
    const op = asString(rawNode.op).toLowerCase();
    if (!LOGIC_OPS.has(op as LogicOp)) {
      return null;
    }
    return withUiPosition({
      id,
      type,
      op: op as LogicOp,
      input: asString(rawNode.input),
      left: asString(rawNode.left),
      right: asString(rawNode.right)
    }, rawNode, index);
  }

  if (type === "output") {
    return withUiPosition({ id, type, input: asString(rawNode.input) }, rawNode, index);
  }

  return withUiPosition({
    id,
    type,
    cond: asString(rawNode.cond),
    then_input: asString(rawNode.then_input || rawNode.then),
    else_input: asString(rawNode.else_input || rawNode.else)
  }, rawNode, index);
}

function parseCreateCard(card: Record<string, unknown>, cardId: string): ParseResult {
  const featureName = asString(card.feature_name);
  if (!featureName) {
    return { ok: false, message: "feature_name must not be empty in a create card." };
  }
  const rawNodes = Array.isArray(card.nodes) ? card.nodes : [];
  const parsedRawNodes = rawNodes
    .map((item) => asRecord(item))
    .filter((node): node is Record<string, unknown> => Boolean(node));
  if (parsedRawNodes.length === 0) {
    return { ok: false, message: `The create card (${featureName}) contains no nodes.` };
  }

  const nodes: FeatureNode[] = [];
  for (let index = 0; index < parsedRawNodes.length; index += 1) {
    const parsedNode = parseNode(parsedRawNodes[index], index);
    if (!parsedNode) {
      return { ok: false, message: `The create card (${featureName}) contains an invalid node.` };
    }
    nodes.push(parsedNode);
  }

  return {
    ok: true,
    cards: [
      {
        id: cardId,
        mode: "create",
        builtinKey: "rsi",
        featureName,
        nodes,
        createCompleted: true,
        createCollapsed: true
      }
    ]
  };
}

export function parseFeaturePlanUiSpecToCards(input: unknown): ParseResult {
  const root = asRecord(input);
  if (!root) {
    return { ok: false, message: "feature_plan_ui_spec must be an object." };
  }
  if (!Array.isArray(root.cards) || root.cards.length === 0) {
    return { ok: false, message: "feature_plan_ui_spec.cards is empty or invalid." };
  }

  const parsedCards: FeatureCard[] = [];

  for (let index = 0; index < root.cards.length; index += 1) {
    const rawCard = asRecord(root.cards[index]);
    if (!rawCard) {
      return { ok: false, message: `cards[${index}] must be an object.` };
    }
    const mode = asString(rawCard.mode).toLowerCase();
    const cardId = asString(rawCard.card_id) || `card_${index + 1}`;

    if (mode === "select") {
      parsedCards.push(parseSelectCard(rawCard, cardId));
      continue;
    }
    if (mode === "create") {
      const createResult = parseCreateCard(rawCard, cardId);
      if (!createResult.ok) {
        return createResult;
      }
      parsedCards.push(...createResult.cards);
      continue;
    }
    return { ok: false, message: `cards[${index}] has an invalid mode: ${mode || "empty"}` };
  }

  return { ok: true, cards: parsedCards };
}
