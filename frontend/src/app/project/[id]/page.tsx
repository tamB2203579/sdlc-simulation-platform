import { Step1Workspace } from "@/components/step1/step1-workspace";

/** Project workspace: knowledge base build for the project the intake screen created. */
export default async function ProjectPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <Step1Workspace projectId={id} />;
}
