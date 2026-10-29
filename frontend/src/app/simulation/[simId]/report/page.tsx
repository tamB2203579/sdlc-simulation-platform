import { Step4Workspace } from "@/components/step4/step4-workspace";

/**
 * Step 4 — Report & Artifacts. The URL carries the simulation id so refreshing
 * reopens the same meeting; the report agent reads it through the chat route.
 */
export default async function ReportPage({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step4Workspace simulationId={simId} />;
}
