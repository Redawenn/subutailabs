import { NODE_TYPE_SHORT_LABEL } from "../constants";
import { type FeatureCard, type FeatureNode, type FeatureMode, type NodeType } from "../model/types";

function randomToken() {
  return Math.random().toString(36).slice(2, 8);
}

function makeNodeId(prefix: string) {
  return `${prefix}_${randomToken()}`;
}

export function buildNodeLabel(node: FeatureNode, index: number) {
  const typeLabel = NODE_TYPE_SHORT_LABEL[node.type] || node.type;
  return `N${index + 1} (${typeLabel})`;
}

export function buildCreateTemplateNodes(): FeatureNode[] {
  const sourceId = makeNodeId("src");
  const meanId = makeNodeId("mean20");
  const outputId = makeNodeId("out");
  return [
    {
      id: sourceId,
      type: "source",
      source: "price_close",
      ui: { position: { x: 80, y: 150 } }
    },
    {
      id: meanId,
      type: "window_op",
      op: "mean",
      input: sourceId,
      window: 20,
      ui: { position: { x: 330, y: 150 } }
    },
    {
      id: outputId,
      type: "output",
      input: meanId,
      ui: { position: { x: 590, y: 150 } }
    }
  ];
}

export function createCard(): FeatureCard {
  const randomId = randomToken();
  return {
    id: `card_${randomId}`,
    mode: "select",
    builtinKey: "rsi",
    builtinParams: { period: 14 },
    featureName: `feature_${randomId}`,
    nodes: buildCreateTemplateNodes(),
    createCompleted: false,
    createCollapsed: false
  };
}

export function deriveFeatureMode(cards: FeatureCard[]): FeatureMode {
  return cards.some((card) => card.mode === "create") ? "create" : "select";
}

export function buildDefaultNodeByType(type: NodeType, card: FeatureCard): FeatureNode {
  const availableIds = card.nodes.map((node) => node.id).filter(Boolean);
  const latestInput = availableIds[availableIds.length - 1] || "";

  if (type === "source") {
    return {
      id: makeNodeId("src"),
      type: "source",
      source: "price_close"
    };
  }

  if (type === "const") {
    return {
      id: makeNodeId("const"),
      type: "const",
      value: 0
    };
  }

  if (type === "window_op") {
    return {
      id: makeNodeId("win"),
      type: "window_op",
      op: "mean",
      input: latestInput,
      window: 20
    };
  }

  if (type === "transform_op") {
    return {
      id: makeNodeId("trf"),
      type: "transform_op",
      op: "lag",
      input: latestInput,
      periods: 1
    };
  }

  if (type === "binary_op") {
    return {
      id: makeNodeId("bin"),
      type: "binary_op",
      op: "sub",
      left: latestInput,
      right: latestInput
    };
  }

  if (type === "compare_op") {
    return {
      id: makeNodeId("cmp"),
      type: "compare_op",
      op: "gt",
      left: latestInput,
      right: latestInput
    };
  }

  if (type === "logic_op") {
    return {
      id: makeNodeId("logic"),
      type: "logic_op",
      op: "and",
      left: latestInput,
      right: latestInput
    };
  }

  if (type === "if_else") {
    return {
      id: makeNodeId("if"),
      type: "if_else",
      cond: latestInput,
      then_input: latestInput,
      else_input: latestInput
    };
  }

  if (type === "output") {
    return {
      id: makeNodeId("out"),
      type: "output",
      input: latestInput
    };
  }

  return {
    id: makeNodeId("src"),
    type: "source",
    source: "price_close"
  };
}
