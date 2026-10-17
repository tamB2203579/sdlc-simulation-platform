"use client";

import { DiamondIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { WORKFLOW_STEPS } from "@/lib/workflow-steps";
import { useT } from "@/lib/i18n";

/**
 * Left panel listing the 5-step workflow. Fills its grid cell; the step list
 * scrolls internally if the viewport is short. Renders from WORKFLOW_STEPS.
 */
export function WorkflowPanel() {
  const { t } = useT();
  return (
    <Card className="flex flex-col gap-0 p-6">
      <div className="flex items-center gap-2">
        <DiamondIcon className="size-4 text-brand-secondary" />
        <h2 className="font-heading text-base font-bold text-foreground">
          {t("workflow.title")}
        </h2>
      </div>

      <ol className="mt-4 flex flex-1 flex-col justify-between gap-2">
        {WORKFLOW_STEPS.map((step) => (
          <li
            key={step.order}
            className="group flex items-center gap-4 rounded-xl p-2.5 transition-colors hover:bg-accent/60"
          >
            {/* Bare number, sized to span both rows (title + description). */}
            <span className="text-gradient-brand w-9 shrink-0 text-center font-heading text-3xl font-extrabold tabular-nums">
              {step.order}
            </span>
            <div>
              <h3 className="font-heading font-bold leading-tight text-foreground">
                {t(`workflow.steps.${step.order}.title`)}
              </h3>
              <p className="text-sm leading-snug text-muted-foreground">
                {t(`workflow.steps.${step.order}.description`)}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}
