import { Step5Workspace } from "@/components/step5/step5-workspace";

/** Review & Baseline Sign-off for the simulation's SRS. */
export default async function ReviewPage({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step5Workspace simulationId={simId} />;
}
