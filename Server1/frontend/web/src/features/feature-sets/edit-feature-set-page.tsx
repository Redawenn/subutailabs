import { FeatureSetBuilderScreen } from "./ui/feature-set-builder-screen";

export default function EditFeatureSetPage({ featureSetId }: { featureSetId: string }) {
  return <FeatureSetBuilderScreen featureSetId={featureSetId} />;
}
