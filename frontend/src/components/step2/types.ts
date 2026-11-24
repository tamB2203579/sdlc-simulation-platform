import type { Dispatch, SetStateAction } from "react";
import type { AgentProfile, CustomPersonaInput } from "@/api/simulation";

// Wall-clock seconds per meeting round, everything included; measured at about 30 s over three runs.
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
  saving: boolean;
  /** Effective round count (`draft.recommendedRounds` or the config estimate). */
  rounds: number;
  /** The system's original round estimate, highlighted as "recommended". */
  recommended: number | null;
  /** Owner project, used by the button that returns to the knowledge base. */
  projectId: string;
  onStart: () => void;
  /** Personas are ready and the meeting has not started, so the roster may grow. */
  canAddPersona: boolean;
  /** Generates and appends the persona; rejects so the form can stay open for a retry. */
  onAddPersona: (input: CustomPersonaInput) => Promise<void>;
}
