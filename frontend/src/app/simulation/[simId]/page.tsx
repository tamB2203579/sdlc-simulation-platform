import { Step2Workspace } from "@/components/step2/step2-workspace";

/** Simulation setup & review; the URL carries the session id so a refresh resumes it. */
export default async function SimulationPage({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step2Workspace simulationId={simId} />;
}
