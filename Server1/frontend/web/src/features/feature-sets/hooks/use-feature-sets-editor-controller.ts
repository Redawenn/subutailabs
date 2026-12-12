import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useMemo, useState } from "react";
import { compilePreview, createFeatureSet, listFeatureSets, patchFeatureSet, type AuthedFetch } from "../api/feature-sets-api";
import { buildFeaturePlanUiSpec } from "../lib/build-feature-plan-ui-spec";
import { extractBackendCompileErrors, getErrorMessage, validateCreateCard } from "../lib/card-errors";
import { buildCreateTemplateNodes, buildDefaultNodeByType, createCard, deriveFeatureMode } from "../lib/card-factory";
import { parseFeaturePlanUiSpecToCards } from "../lib/parse-feature-plan-ui-spec";
import { validateCardsForCompileStep } from "../lib/compile-step";
import { type FeatureCard, type FeatureNode, type NodeType } from "../model/types";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

const DEFAULT_FORM = {
  name: "",
  description: ""
};

const DEFAULT_CARDS: FeatureCard[] = [createCard()];

export function useFeatureSetsEditorController({ authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState(DEFAULT_FORM.name);
  const [description, setDescription] = useState(DEFAULT_FORM.description);
  const [cards, setCards] = useState<FeatureCard[]>(DEFAULT_CARDS);
  const [cardErrors, setCardErrors] = useState<Record<string, string>>({});
  const [statusText, setStatusText] = useState("");

  const listQuery = useQuery({
    queryKey: ["saved-feature-sets"],
    queryFn: () => listFeatureSets(authedFetch),
    enabled: isLoaded && isSignedIn
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      const validation = validateCardsForCompileStep(cards);
      if (Object.keys(validation.cardErrors).length > 0 || !validation.resolvedFeaturePlanUiSpec) {
        setCardErrors(validation.cardErrors);
        throw new Error("Feature card validation failed.");
      }
      const resolvedFeatureMode = deriveFeatureMode(cards);
      await compilePreview(authedFetch, {
        feature_mode: resolvedFeatureMode,
        feature_plan_ui_spec: validation.resolvedFeaturePlanUiSpec
      });
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        feature_mode: resolvedFeatureMode,
        feature_plan_ui_spec: validation.resolvedFeaturePlanUiSpec
      };
      if (editingId) {
        return patchFeatureSet(authedFetch, editingId, payload);
      }
      return createFeatureSet(authedFetch, payload);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-feature-sets"] });
      setStatusText(editingId ? "Feature set updated" : "Feature set created");
      if (!editingId) {
        resetForm();
      }
      setEditingId(null);
    },
    onError: (error) => {
      const extracted = extractBackendCompileErrors(error, cards);
      if (Object.keys(extracted).length > 0) {
        setCardErrors(extracted);
      }
      setStatusText(getErrorMessage(error));
    }
  });

  const completeCardMutation = useMutation({
    mutationFn: async (card: FeatureCard) => {
      const singleSpec = buildFeaturePlanUiSpec([card]);
      return compilePreview(authedFetch, {
        feature_mode: "create",
        feature_plan_ui_spec: singleSpec
      });
    }
  });

  const loading = saveMutation.isPending || completeCardMutation.isPending;
  const featureSets = listQuery.data || [];
  const derivedMode = useMemo(() => deriveFeatureMode(cards), [cards]);

  const clearErrors = () => setCardErrors({});

  const resetForm = () => {
    setName(DEFAULT_FORM.name);
    setDescription(DEFAULT_FORM.description);
    setCards([createCard()]);
    setCardErrors({});
  };

  const updateCard = (cardId: string, mutator: (card: FeatureCard) => FeatureCard) => {
    clearErrors();
    setCards((prev) =>
      prev.map((card) => {
        if (card.id !== cardId) {
          return card;
        }
        const next = mutator(card);
        return {
          ...next,
          createCompleted: false,
          createCollapsed: false
        };
      })
    );
  };

  const onAddCard = () => {
    clearErrors();
    setCards((prev) => [...prev, createCard()]);
  };

  const onDeleteCard = (cardId: string) => {
    clearErrors();
    setCards((prev) => (prev.length <= 1 ? prev : prev.filter((card) => card.id !== cardId)));
    setCardErrors((prev) => {
      const next = { ...prev };
      delete next[cardId];
      return next;
    });
  };

  const addNode = (cardId: string, nodeType: NodeType) => {
    updateCard(cardId, (card) => ({ ...card, nodes: [...card.nodes, buildDefaultNodeByType(nodeType, card)] }));
  };

  const deleteNode = (cardId: string, nodeId: string) => {
    updateCard(cardId, (card) => ({ ...card, nodes: card.nodes.filter((node) => node.id !== nodeId) }));
  };

  const updateNode = (cardId: string, nodeId: string, patch: Partial<FeatureNode>) => {
    updateCard(cardId, (card) => ({
      ...card,
      nodes: card.nodes.map((node) => (node.id === nodeId ? { ...node, ...patch } : node))
    }));
  };

  const changeNodeType = (cardId: string, nodeId: string, nextType: NodeType) => {
    updateCard(cardId, (card) => ({
      ...card,
      nodes: card.nodes.map((node) => {
        if (node.id !== nodeId) {
          return node;
        }
        const base = buildDefaultNodeByType(nextType, card);
        return { ...base, id: node.id || base.id };
      })
    }));
  };

  const resetCreateTemplate = (cardId: string) => {
    updateCard(cardId, (card) => ({ ...card, nodes: buildCreateTemplateNodes() }));
  };

  const onEditCreateCard = (cardId: string) => {
    clearErrors();
    setCards((prev) =>
      prev.map((card) => (card.id === cardId ? { ...card, createCompleted: false, createCollapsed: false } : card))
    );
  };

  const onCompleteCreateCard = async (cardId: string) => {
    clearErrors();
    const targetCard = cards.find((card) => card.id === cardId);
    if (!targetCard || targetCard.mode !== "create") {
      return;
    }
    const validationError = validateCreateCard(targetCard);
    if (validationError) {
      setCardErrors((prev) => ({ ...prev, [cardId]: validationError }));
      return;
    }
    if (!isLoaded || !isSignedIn) {
      setCardErrors((prev) => ({ ...prev, [cardId]: "Sign in required." }));
      return;
    }
    try {
      await completeCardMutation.mutateAsync(targetCard);
      setCards((prev) =>
        prev.map((card) =>
          card.id === cardId ? { ...card, createCompleted: true, createCollapsed: true } : card
        )
      );
      setCardErrors((prev) => {
        const next = { ...prev };
        delete next[cardId];
        return next;
      });
    } catch (error) {
      const extracted = extractBackendCompileErrors(error, [targetCard]);
      const message = extracted[targetCard.id] || getErrorMessage(error);
      setCardErrors((prev) => ({ ...prev, [cardId]: message }));
    }
  };

  const onEdit = (featureSetId: string) => {
    const target = featureSets.find((item) => item.id === featureSetId);
    if (!target) {
      return;
    }
    clearErrors();
    setEditingId(featureSetId);
    setName(target.name);
    setDescription(target.description || "");
    const parsed = parseFeaturePlanUiSpecToCards(target.feature_plan_ui_spec);
    if (!parsed.ok) {
      setCards([createCard()]);
      setStatusText(`The saved feature set could not be converted to the node UI: ${parsed.message}. The cards were reset.`);
      return;
    }
    setCards(parsed.cards);
  };

  const onReset = () => {
    setEditingId(null);
    setStatusText("");
    resetForm();
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setStatusText("");
    await saveMutation.mutateAsync();
  };

  return {
    editingId,
    name,
    setName,
    description,
    setDescription,
    cards,
    cardErrors,
    statusText,
    loading,
    listError: listQuery.error ? String(listQuery.error) : "",
    listLoading: listQuery.isLoading,
    featureSets,
    derivedMode,
    onAddCard,
    onDeleteCard,
    updateCard,
    addNode,
    deleteNode,
    updateNode,
    changeNodeType,
    resetCreateTemplate,
    onEditCreateCard,
    onCompleteCreateCard,
    onEdit,
    onReset,
    onSubmit
  };
}
