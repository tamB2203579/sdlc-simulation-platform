import { Step4Workspace } from "@/components/step4/step4-workspace";

/** Report & Artifacts; the URL carries the simulation id so a refresh reopens the same meeting. */
export default async function ReportPage({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step4Workspace simulationId={simId} />;
}
