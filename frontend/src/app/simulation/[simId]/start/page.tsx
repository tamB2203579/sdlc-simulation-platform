import { Step3Workspace } from "@/components/step3/step3-workspace";

/** Multi-Agent Negotiation & Meeting Timeline. */
export default async function Step3Page({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step3Workspace simulationId={simId} />;
}
