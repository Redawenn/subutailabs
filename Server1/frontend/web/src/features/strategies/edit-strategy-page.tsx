import { StrategyBuilderScreen } from "./ui/strategy-builder-screen";

export default function EditStrategyPage({ strategyId }: { strategyId: string }) {
  return <StrategyBuilderScreen strategyId={strategyId} />;
}
