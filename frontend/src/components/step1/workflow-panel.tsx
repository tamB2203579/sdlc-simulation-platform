import { DiamondIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { WORKFLOW_STEPS } from "@/lib/workflow-steps";

/**
 * Left panel listing the 5-step workflow. Renders straight from
 * WORKFLOW_STEPS — add/edit steps there, not here.
 */
export function WorkflowPanel() {
  return (
    <Card className="h-full gap-0 p-6">
      <div className="flex items-center gap-2 text-muted-foreground">
        <DiamondIcon className="size-4" />
        <span className="font-mono text-sm tracking-wide">Workflow</span>
      </div>
      <Separator className="my-4" />

      <ol className="space-y-6">
        {WORKFLOW_STEPS.map((step) => (
          <li key={step.order} className="flex gap-4">
            <span className="font-mono text-sm font-medium text-muted-foreground/70">
              {step.order}
            </span>
            <div className="space-y-1">
              <h3 className="font-heading font-bold leading-tight text-foreground">
                {step.title}
              </h3>
              <p className="text-sm text-muted-foreground">
                {step.description}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}
