import { type FeatureCard } from "../model/types";
import { parseOptionalFloat, parsePositiveInteger, parseRequiredFloat } from "./number-parsers";

export function buildFeaturePlanUiSpec(cards: FeatureCard[]) {
  if (cards.length === 0) {
    throw new Error("You must add at least one feature card.");
  }

  return {
    cards: cards.map((card) => {
      if (card.mode === "select") {
        return {
          card_id: card.id,
          mode: "select",
          builtin_key: card.builtinKey,
          builtin_params: card.builtinParams || {},
          builtin_output: card.builtinOutput || null,
          feature_name: card.featureName || card.builtinKey
        };
      }

      const featureName = card.featureName.trim();
      const cardLabel = `Card '${featureName || card.id}'`;
      if (!featureName) {
        throw new Error(`A feature name is required for ${cardLabel}.`);
      }
      if (card.nodes.length === 0) {
        throw new Error(`At least one node is required for ${cardLabel}.`);
      }

      const sourceNodeCount = card.nodes.filter((node) => node.type === "source").length;
      if (sourceNodeCount < 1) {
        throw new Error(`At least 1 source node is required for ${cardLabel}.`);
      }

      const operationNodeCount = card.nodes.filter((node) =>
        node.type === "window_op" ||
        node.type === "transform_op" ||
        node.type === "binary_op" ||
        node.type === "compare_op" ||
        node.type === "logic_op" ||
        node.type === "if_else"
      ).length;

      if (operationNodeCount < 1) {
        throw new Error(
          `At least 1 operation node is required for ${cardLabel} (window/transform/binary/compare/logic/if_else).`
        );
      }

      const rawNodeIds = card.nodes.map((node, index) => {
        const rawId = String(node.id || "").trim();
        if (!rawId) {
          throw new Error(`${cardLabel} - node[${index + 1}] is undefined. Please recreate the node.`);
        }
        return rawId;
      });

      const seenNodeIds = new Set<string>();
      rawNodeIds.forEach((rawId, index) => {
        if (seenNodeIds.has(rawId)) {
          throw new Error(`${cardLabel} - node[${index + 1}] has an invalid connection. Please recreate the node.`);
        }
        seenNodeIds.add(rawId);
      });

      const idRemap = new Map<string, string>();
      rawNodeIds.forEach((rawId, index) => {
        idRemap.set(rawId, `n${index + 1}`);
      });

      const withNodeUi = (payload: Record<string, unknown>, node: FeatureCard["nodes"][number]) => {
        const position = node.ui?.position;
        if (!position) {
          return payload;
        }
        return {
          ...payload,
          ui: {
            position: {
              x: Number(position.x) || 0,
              y: Number(position.y) || 0
            }
          }
        };
      };

      const mapNodeRef = (rawRef: unknown, fieldLabel: string, nodeLabel: string) => {
        const ref = String(rawRef || "").trim();
        if (!ref) {
          throw new Error(`${cardLabel} - ${nodeLabel} ${fieldLabel} is required.`);
        }
        const mapped = idRemap.get(ref);
        if (!mapped) {
          throw new Error(`${cardLabel} - ${nodeLabel} ${fieldLabel} connection not found.`);
        }
        return mapped;
      };

      const nodesPayload = card.nodes.map((node, index) => {
        const nodeLabel = `node[${index + 1}]`;
        const nodeId = `n${index + 1}`;

        if (node.type === "source") {
          const source = String(node.source || "").trim().toLowerCase();
          if (!source) {
            throw new Error(`${cardLabel} - ${nodeLabel} source must be selected.`);
          }
          return withNodeUi({
            id: nodeId,
            type: "source",
            source
          }, node);
        }

        if (node.type === "const") {
          return withNodeUi({
            id: nodeId,
            type: "const",
            value: parseRequiredFloat(node.value, "const.value", cardLabel)
          }, node);
        }

        if (node.type === "window_op") {
          const op = String(node.op || "").trim().toLowerCase();
          if (!op) {
            throw new Error(`${cardLabel} - ${nodeLabel} op is required.`);
          }
          const input = mapNodeRef(node.input, "input", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "window_op",
            op,
            input,
            window: parsePositiveInteger(node.window, "window", cardLabel)
          }, node);
        }

        if (node.type === "transform_op") {
          const op = String(node.op || "").trim().toLowerCase();
          if (!op) {
            throw new Error(`${cardLabel} - ${nodeLabel} op is required.`);
          }
          const input = mapNodeRef(node.input, "input", nodeLabel);
          const payload: Record<string, unknown> = {
            id: nodeId,
            type: "transform_op",
            op,
            input
          };
          if (op === "lag" || op === "diff" || op === "pct_change") {
            payload.periods = parsePositiveInteger(node.periods, "periods", cardLabel);
          }
          if (op === "zscore" || op === "minmax") {
            payload.window = parsePositiveInteger(node.window, "window", cardLabel);
          }
          if (op === "clip") {
            const minValue = parseOptionalFloat(node.min_value, "clip.min_value", cardLabel);
            const maxValue = parseOptionalFloat(node.max_value, "clip.max_value", cardLabel);
            if (minValue !== undefined) {
              payload.min_value = minValue;
            }
            if (maxValue !== undefined) {
              payload.max_value = maxValue;
            }
          }
          return withNodeUi(payload, node);
        }

        if (node.type === "binary_op") {
          const op = String(node.op || "").trim().toLowerCase();
          if (!op) {
            throw new Error(`${cardLabel} - ${nodeLabel} op is required.`);
          }
          const left = mapNodeRef(node.left, "left", nodeLabel);
          const right = mapNodeRef(node.right, "right", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "binary_op",
            op,
            left,
            right
          }, node);
        }

        if (node.type === "compare_op") {
          const op = String(node.op || "").trim().toLowerCase();
          if (!op) {
            throw new Error(`${cardLabel} - ${nodeLabel} compare op is required.`);
          }
          const left = mapNodeRef(node.left, "left", nodeLabel);
          const right = mapNodeRef(node.right, "right", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "compare_op",
            op,
            left,
            right
          }, node);
        }

        if (node.type === "logic_op") {
          const op = String(node.op || "").trim().toLowerCase();
          if (!op) {
            throw new Error(`${cardLabel} - ${nodeLabel} logic op is required.`);
          }
          if (op === "not") {
            const input = mapNodeRef(node.input, "input", nodeLabel);
            return withNodeUi({
              id: nodeId,
              type: "logic_op",
              op,
              input
            }, node);
          }
          const left = mapNodeRef(node.left, "left", nodeLabel);
          const right = mapNodeRef(node.right, "right", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "logic_op",
            op,
            left,
            right
          }, node);
        }

        if (node.type === "if_else") {
          const cond = mapNodeRef(node.cond, "cond", nodeLabel);
          const thenInput = mapNodeRef(node.then_input, "then", nodeLabel);
          const elseInput = mapNodeRef(node.else_input, "else", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "if_else",
            cond,
            then: thenInput,
            else: elseInput
          }, node);
        }

        if (node.type === "output") {
          const input = mapNodeRef(node.input, "input", nodeLabel);
          return withNodeUi({
            id: nodeId,
            type: "output",
            input
          }, node);
        }

        throw new Error(`${cardLabel} - ${nodeLabel} has an invalid type.`);
      });

      const outputCount = card.nodes.filter((node) => node.type === "output").length;
      const nodesWithFixedOutput = outputCount > 0
        ? nodesPayload
        : [
            ...nodesPayload,
            {
              id: `n${card.nodes.length + 1}`,
              type: "output",
              input: `n${card.nodes.length}`
            }
          ];

      return {
        card_id: card.id,
        mode: "create",
        feature_name: featureName,
        nodes: nodesWithFixedOutput,
        ui: card.ui
      };
    })
  };
}
