import { Step2Workspace } from "@/components/step2/step2-workspace";

/**
 * Step 2 — Setup & Review. Creates a simulation session for the project, prepares
 * the stakeholder personas + config, and lets the user review/edit before Step 3.
 */
export default async function Step2Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <Step2Workspace projectId={id} />;
}
