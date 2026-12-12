import { EditStrategyPage } from "@/features/strategies";

export default async function Page({ params }: { params: Promise<{ strategyId: string }> }) {
  const { strategyId } = await params;
  return <EditStrategyPage strategyId={strategyId} />;
}
