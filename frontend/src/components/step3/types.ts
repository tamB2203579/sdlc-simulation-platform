/** Types and styling for the meeting timeline (Customer, BA, Domain Expert). */

import type { EndReason, MeetingStage, OpenMeetingWork, RoundMetrics, RunStatus } from "@/api/simulation";

export type SrsActionType =
  | "propose_requirement"
  | "clarify_question"
  | "elaborate_detail"
  | "assert_constraint"
  | "challenge_assumption"
  | "synthesize_spec"
  | "confirm_spec";

export type MeetingPhase =
  | "customer"
  | "ba"
  | "domain_expert"
  | "closing"
  | "closing_review"
  | "graph_ingestion"
  | "normalizing";

export interface MeetingUtterance {
  id: string;
  round_num: number;
  turn_num: number;
  phase: MeetingPhase;
  agent_id: number;
  agent_name: string;
  agent_role: string;
  action: SrsActionType;
  post_id?: number;
  target_req_label?: string;
  content: string;
  evidence?: string;
  evidence_verified?: boolean;
  timestamp: string;
}

export interface MeetingStats {
  total_rounds: number;
  current_round: number;
  completed_rounds: number;
  recommended_rounds: number;
  round_limit: number;
  status?: RunStatus;
  stage?: MeetingStage | null;
  open_work?: OpenMeetingWork[];
  normalization_error?: string | null;
  phase: MeetingPhase;
  total_acts: number;
  requirements_count: number;
  specifications_count: number;
  active_speakers_count: number;
  is_running: boolean;
  consensus_index?: number;
  open_item_count?: number;
  current_speaker?: string | null;
  raw_phase?: string | null;
  is_starting?: boolean;
  end_reason?: EndReason | null;
  metrics_history?: RoundMetrics[];
}

/** Initial clean empty stats before meeting simulation begins or status is fetched. */
export const EMPTY_MEETING_STATS: MeetingStats = {
  total_rounds: 0,
  current_round: 0,
  completed_rounds: 0,
  recommended_rounds: 0,
  round_limit: 0,
  phase: "customer",
  total_acts: 0,
  requirements_count: 0,
  specifications_count: 0,
  active_speakers_count: 0,
  is_running: false,
  consensus_index: 0,
  current_speaker: null,
  raw_phase: null,
  is_starting: false,
};

/** Badge styling per action; the label itself comes from i18n. */
export const ACTION_CONFIG: Record<SrsActionType, { badgeClass: string }> = {
  propose_requirement: {
    badgeClass: "border-chart-3/30 bg-chart-3/10 text-emerald-700 dark:text-emerald-400",
  },
  clarify_question: {
    badgeClass:
      "border-brand-secondary/30 bg-brand-secondary/10 text-cyan-700 dark:text-cyan-300",
  },
  elaborate_detail: {
    badgeClass: "border-border bg-muted/60 text-muted-foreground",
  },
  assert_constraint: {
    badgeClass:
      "border-amber-400/40 bg-amber-400/10 text-amber-700 dark:text-amber-400",
  },
  challenge_assumption: {
    badgeClass:
      "border-destructive/30 bg-destructive/10 text-red-700 dark:text-red-400",
  },
  synthesize_spec: {
    badgeClass: "border-primary/30 bg-primary/10 text-primary",
  },
  confirm_spec: {
    badgeClass:
      "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  },
};

/** i18n key of each action's display label (step3 actions block in locales/). */
export const ACTION_LABEL_KEY: Record<SrsActionType, string> = {
  propose_requirement: "step3.actions.proposeRequirement",
  clarify_question: "step3.actions.clarifyQuestion",
  elaborate_detail: "step3.actions.elaborateDetail",
  assert_constraint: "step3.actions.assertConstraint",
  challenge_assumption: "step3.actions.challengeAssumption",
  synthesize_spec: "step3.actions.synthesizeSpec",
  confirm_spec: "step3.actions.confirmSpec",
};

export interface RoleStyle {
  /** Avatar circle: tinted background + readable initials. */
  avatar: string;
  text: string;
  /** Status dot that repeats the role color. */
  dot: string;
}

/** Meeting roles map onto the three brand colours so the meeting matches the setup workspace. */
export const ROLE_CONFIG: Record<string, RoleStyle> = {
  "Product Manager": {
    avatar: "bg-brand-primary/15 text-primary ring-brand-primary/25",
    text: "text-primary",
    dot: "bg-brand-primary",
  },
  "Software Architect": {
    avatar:
      "bg-brand-secondary/15 text-cyan-700 ring-brand-secondary/25 dark:text-cyan-300",
    text: "text-cyan-700 dark:text-cyan-300",
    dot: "bg-brand-secondary",
  },
  "QA Lead": {
    avatar:
      "bg-chart-3/15 text-emerald-700 ring-chart-3/25 dark:text-emerald-400",
    text: "text-emerald-700 dark:text-emerald-400",
    dot: "bg-chart-3",
  },
  "Customer": {
    avatar: "bg-brand-primary/15 text-primary ring-brand-primary/25",
    text: "text-primary",
    dot: "bg-brand-primary",
  },
  "Business Analyst": {
    avatar:
      "bg-brand-secondary/15 text-cyan-700 ring-brand-secondary/25 dark:text-cyan-300",
    text: "text-cyan-700 dark:text-cyan-300",
    dot: "bg-brand-secondary",
  },
  "BA": {
    avatar:
      "bg-brand-secondary/15 text-cyan-700 ring-brand-secondary/25 dark:text-cyan-300",
    text: "text-cyan-700 dark:text-cyan-300",
    dot: "bg-brand-secondary",
  },
  "Domain Expert": {
    avatar:
      "bg-chart-3/15 text-emerald-700 ring-chart-3/25 dark:text-emerald-400",
    text: "text-emerald-700 dark:text-emerald-400",
    dot: "bg-chart-3",
  },
};

const FALLBACK_ROLE_STYLES: RoleStyle[] = [
  ROLE_CONFIG["Customer"],
  ROLE_CONFIG["Business Analyst"],
  ROLE_CONFIG["Domain Expert"],
  {
    avatar: "bg-muted text-muted-foreground ring-border",
    text: "text-muted-foreground",
    dot: "bg-muted-foreground",
  },
];

/** Role colours; unknown roles fall back to a stable palette slot by agent id. */
export function roleStyle(role: string, agentId: number): RoleStyle {
  return (
    ROLE_CONFIG[role] ??
    FALLBACK_ROLE_STYLES[Math.abs(agentId) % FALLBACK_ROLE_STYLES.length]
  );
}
