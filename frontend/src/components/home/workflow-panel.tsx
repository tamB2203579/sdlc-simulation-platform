import { DiamondIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { WORKFLOW_STEPS } from "@/lib/workflow-steps";

/**
 * Left panel listing the 5-step workflow. Fills its grid cell; the step list
 * scrolls internally if the viewport is short. Renders from WORKFLOW_STEPS.
 */
export function WorkflowPanel() {
  return (
    <Card className="flex h-full flex-col gap-0 overflow-hidden p-6">
      <div className="flex items-center gap-2 text-muted-foreground">
        <DiamondIcon className="size-4 text-brand-secondary" />
        <span className="font-mono text-sm uppercase tracking-widest">
          Workflow
        </span>
      </div>

      <ol className="mt-5 flex-1 space-y-1 overflow-y-auto pr-1">
        {WORKFLOW_STEPS.map((step, index) => (
          <li
            key={step.order}
            className="group relative flex gap-4 rounded-xl p-3 transition-colors hover:bg-accent/60"
          >
            <div className="flex flex-col items-center">
              <span className="bg-gradient-brand flex size-8 shrink-0 items-center justify-center rounded-lg font-mono text-xs font-semibold text-white shadow-sm">
                {step.order}
              </span>
              {index < WORKFLOW_STEPS.length - 1 && (
                <span className="mt-1 w-px flex-1 bg-border" />
              )}
            </div>
            <div className="space-y-1 pb-2">
              <h3 className="font-heading font-bold leading-tight text-foreground">
                {step.title}
              </h3>
              <p className="text-sm leading-snug text-muted-foreground">
                {step.description}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}
