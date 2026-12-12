import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  entitlementMeSchema,
  publicPlanListSchema,
  savedDatasetListSchema,
  savedFeatureSetListSchema,
  savedLabelSetListSchema,
  savedModelListSchema,
  savedStrategyListSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getMyEntitlement(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/entitlements/me", { schema: entitlementMeSchema });
}

export function getPublicPlans(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/plans/public", { schema: publicPlanListSchema });
}

export async function getEntityUsage(authedFetch: AuthedFetch) {
  const [datasets, featureSets, labelSets, models, strategies] = await Promise.all([
    authedFetch("/api/v1/datasets", { schema: savedDatasetListSchema }),
    authedFetch("/api/v1/feature-sets", { schema: savedFeatureSetListSchema }),
    authedFetch("/api/v1/label-sets", { schema: savedLabelSetListSchema }),
    authedFetch("/api/v1/models", { schema: savedModelListSchema }),
    authedFetch("/api/v1/strategies", { schema: savedStrategyListSchema })
  ]);
  return {
    datasets: datasets.length,
    feature_sets: featureSets.length,
    label_sets: labelSets.length,
    models: models.length,
    strategies: strategies.length
  };
}
