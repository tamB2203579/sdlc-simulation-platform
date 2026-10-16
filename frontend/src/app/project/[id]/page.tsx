import { SiteHeader } from "@/components/common/site-header";
import { PageShell } from "@/components/common/page-shell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

/**
 * Placeholder project workspace. The project is created by the intake screen
 * (Step 1); the Step 2→5 simulation UI lands in later tasks. For now this
 * confirms the project id and keeps the post-submit navigation from 404-ing.
 */
export default async function ProjectPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;

  return (
    <>
      <SiteHeader />
      <PageShell>
        <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 text-center">
          <Badge variant="secondary" className="font-mono">
            Project created
          </Badge>
          <Card className="w-full max-w-md text-left">
            <CardHeader>
              <CardTitle className="text-base">Simulation workspace</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p>
                Project <code className="font-mono text-foreground">{id}</code>{" "}
                is ready.
              </p>
              <p>
                The Step 2–5 workspace (environment setup, negotiation, temporal
                graph, artifacts) will render here in upcoming tasks.
              </p>
            </CardContent>
          </Card>
        </div>
      </PageShell>
    </>
  );
}
