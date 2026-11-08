import type { Dispatch, SetStateAction } from "react";
import type { AgentProfile } from "@/api/simulation";

// Wall-clock seconds per meeting round, everything included (seeding, the three turns, closing,
// graph ingestion and normalization spread over the rounds). Measured on three runs of 13, 15 and
// 20 rounds: 384 s, 473 s and 603 s in total, about 30 s per round; one round alone averages 22 s.
export const SECONDS_PER_ROUND = 30;
// Allowed round bounds — mirrors backend SIMULATION_MIN/MAX_ROUNDS.
export const ALLOWED_MIN_ROUNDS = 10;
export const ALLOWED_MAX_ROUNDS = 50;

export type Phase = "creating" | "preparing" | "ready" | "failed";

export interface DraftPost {
  post_id: string;
  content: string;
  poster_agent_id: number;
}

/** Editable seed script + round count, seeded from the session config. */
export interface Draft {
  recommendedRounds: number;
  convergenceRounds: number;
  convergenceEpsilon: number;
  extraRounds: number;
  narrative: string;
  // Kept as a list: a topic may itself contain commas.
  hotTopics: string[];
  posts: DraftPost[];
}

export interface SetupPanelProps {
  phase: Phase;
  stage: string | null;
  profiles: AgentProfile[];
  draft: Draft | null;
  setDraft: Dispatch<SetStateAction<Draft | null>>;
  errorText: string | null;
  saving: boolean;
  /** Effective round count (`draft.recommendedRounds` or the config estimate). */
  rounds: number;
  /** The system's original round estimate, highlighted as "recommended". */
  recommended: number | null;
  /** Owner project, used by the button that returns to the knowledge base. */
  projectId: string;
  onStart: () => void;
}
