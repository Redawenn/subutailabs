import { type FeatureCard } from "../model/types";
import { buildFeaturePlanUiSpec } from "./build-feature-plan-ui-spec";

export function extractBackendCompileErrors(error: unknown, cards: FeatureCard[]): Record<string, string> {
  const text = String(error || "");
  const out: Record<string, string> = {};
  const jsonStart = text.indexOf("{");
  if (jsonStart < 0) {
    return out;
  }

  try {
    const parsed = JSON.parse(text.slice(jsonStart));
    const detail = (parsed?.detail || {}) as Record<string, unknown>;
    const details = detail?.details;
    if (!Array.isArray(details)) {
      return out;
    }

    details.forEach((item) => {
      if (!item || typeof item !== "object") {
        return;
      }
      const cardIndex = Number((item as { card_index?: number }).card_index);
      const card = Number.isFinite(cardIndex) ? cards[cardIndex] : undefined;
      if (!card) {
        return;
      }
      const message = String((item as { error?: string }).error || "Unknown compile error");
      out[card.id] = message;
    });

    return out;
  } catch {
    return out;
  }
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

export function validateCreateCard(card: FeatureCard): string | null {
  if (card.mode !== "create") {
    return null;
  }
  try {
    buildFeaturePlanUiSpec([card]);
    return null;
  } catch (error) {
    return getErrorMessage(error);
  }
}
