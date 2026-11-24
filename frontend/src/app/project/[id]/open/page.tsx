import { ProjectOpener } from "@/components/home/project-opener";

/** Opens a project at the step where its work stopped; a shareable direct link to any project. */
export default async function OpenProjectPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectOpener projectId={id} />;
}
