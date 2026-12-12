import { EditFeatureSetPage } from "@/features/feature-sets";

export default async function Page({ params }: { params: Promise<{ featureSetId: string }> }) {
  const { featureSetId } = await params;
  return <EditFeatureSetPage featureSetId={featureSetId} />;
}
