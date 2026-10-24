import { Step2Workspace } from "@/components/step2/step2-workspace";

/**
 * Simulation session — Step 2 (Setup & Review). The URL carries the session id
 * (`/simulation/sim_…`), so refreshing resumes this session instead of creating
 * a new one under the project.
 */
export default async function SimulationPage({
  params,
}: {
  params: Promise<{ simId: string }>;
}) {
  const { simId } = await params;
  return <Step2Workspace simulationId={simId} />;
}
