import { type FeatureCard } from "../model/types";
import { buildFeaturePlanUiSpec } from "./build-feature-plan-ui-spec";
import { validateCreateCard } from "./card-errors";

export type CompileValidationResult = {
  cardErrors: Record<string, string>;
  resolvedFeaturePlanUiSpec: ReturnType<typeof buildFeaturePlanUiSpec> | null;
};

export function validateCardsForCompileStep(cards: FeatureCard[]): CompileValidationResult {
  const nextErrors: Record<string, string> = {};

  const addCardError = (cardId: string, message: string) => {
    const existing = nextErrors[cardId];
    nextErrors[cardId] = existing ? `${existing} | ${message}` : message;
  };

  cards.forEach((card) => {
    if (card.mode !== "create") {
      return;
    }
    const validationError = validateCreateCard(card);
    if (validationError) {
      addCardError(card.id, validationError);
      return;
    }
    if (!card.createCompleted) {
      addCardError(card.id, "You must complete this card with 'Done'.");
    }
  });

  if (Object.keys(nextErrors).length > 0) {
    return {
      cardErrors: nextErrors,
      resolvedFeaturePlanUiSpec: null
    };
  }

  const featurePlanUiSpec = buildFeaturePlanUiSpec(cards);
  const payloadCards = Array.isArray(featurePlanUiSpec.cards)
    ? (featurePlanUiSpec.cards as Array<Record<string, unknown>>)
    : [];

  const nameToCardIds = new Map<string, string[]>();
  payloadCards.forEach((payloadCard) => {
    const featureName = String(payloadCard.feature_name || "").trim();
    const cardId = String(payloadCard.card_id || "").trim();
    if (!featureName || !cardId) {
      return;
    }
    const current = nameToCardIds.get(featureName) || [];
    current.push(cardId);
    nameToCardIds.set(featureName, current);
  });

  nameToCardIds.forEach((cardIds, featureName) => {
    if (cardIds.length <= 1) {
      return;
    }
    cardIds.forEach((cardId) => {
      addCardError(cardId, `The same feature name cannot be used in more than one card: ${featureName}`);
    });
  });

  const createFingerprintMap = new Map<string, Array<{ cardId: string; featureName: string }>>();
  payloadCards.forEach((payloadCard) => {
    const mode = String(payloadCard.mode || "").trim().toLowerCase();
    if (mode !== "create") {
      return;
    }
    const featureName = String(payloadCard.feature_name || "").trim();
    const cardId = String(payloadCard.card_id || "").trim();
    const nodes = Array.isArray(payloadCard.nodes) ? payloadCard.nodes : [];
    if (!featureName || !cardId || nodes.length === 0) {
      return;
    }
    const fingerprint = JSON.stringify(nodes);
    const current = createFingerprintMap.get(fingerprint) || [];
    current.push({ cardId, featureName });
    createFingerprintMap.set(fingerprint, current);
  });

  createFingerprintMap.forEach((entries) => {
    if (entries.length <= 1) {
      return;
    }
    const uniqueNames = Array.from(new Set(entries.map((entry) => entry.featureName)));
    if (uniqueNames.length <= 1) {
      return;
    }
    const namesLabel = uniqueNames.join(", ");
    entries.forEach((entry) => {
      addCardError(
        entry.cardId,
        `Create cards with identical content cannot be used under different names. Names: ${namesLabel}`
      );
    });
  });

  if (Object.keys(nextErrors).length > 0) {
    return {
      cardErrors: nextErrors,
      resolvedFeaturePlanUiSpec: null
    };
  }

  return {
    cardErrors: {},
    resolvedFeaturePlanUiSpec: featurePlanUiSpec
  };
}
