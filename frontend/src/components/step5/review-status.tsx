"use client";

/** Review status pill: the shared phase badge colours with review wording. */

import { PhaseStatusBadge, type PhaseStepStatus } from "@/components/common/phase-stepper";
import type { SectionReviewStatus } from "@/lib/report/review";
import { useT } from "@/lib/i18n";

const PHASE_OF: Record<SectionReviewStatus, PhaseStepStatus> = {
  approved: "completed",
  in_review: "in_progress",
  needs_change: "in_progress",
  pending: "pending",
  rejected: "failed",
};

export function ReviewStatusBadge({
  status,
  plain = false,
}: {
  status: SectionReviewStatus;
  plain?: boolean;
}) {
  const { t } = useT();
  return (
    <PhaseStatusBadge
      status={PHASE_OF[status]}
      plain={plain}
      label={t(`step5.status.${status}`)}
    />
  );
}
