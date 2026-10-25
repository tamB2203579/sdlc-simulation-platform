import { Step3Workspace } from "@/components/step3/step3-workspace";

/**
 * Step 3: Multi-Agent Negotiation & Meeting Timeline.
 * Route: /simulation/[simId]/start
 */
export default async function Step3Page({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step3Workspace simulationId={simId} />;
}
