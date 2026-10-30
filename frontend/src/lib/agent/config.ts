/**
 * Server-only tunables and identifier guards for the Step 4 report agent.
 * Kept in one place so the chat route, the tools and the prompts agree.
 */

/** Request and context limits — the agent never sees an unbounded payload. */
export const AGENT_LIMITS = {
  /** Longest conversation history accepted by the chat route. */
  maxMessages: 40,
  /** Hard cap on the raw JSON body of a chat request (history + the editor's SRS). */
  maxBodyChars: 500_000,
  /** Longest editor SRS accepted with a request; a longer one falls back to the compiled copy. */
  maxSrsChars: 280_000,
  /** Tool-call rounds before the stream is ended. */
  maxSteps: 20,
  /** Character budget per tool result (context stays predictable). */
  toolOutputChars: {
    graph: 6_000,
    insight: 9_000,
    panorama: 9_000,
    transcript: 8_000,
    requirements: 6_000,
    overview: 4_000,
    srs: 8_000,
    diagram: 3_000,
  },
} as const;

/** Backend simulation ids: sim_ + 12 hex characters. */
export const SIMULATION_ID_PATTERN = /^sim_[0-9a-f]{12}$/;

/** Backend project ids: proj_ + 12 hex characters. */
export const PROJECT_ID_PATTERN = /^proj_[0-9a-f]{12}$/;

/** Backend report ids: report_ + 12 hex characters. */
export const REPORT_ID_PATTERN = /^report_[0-9a-f]{12}$/;

/** Zep graph ids are opaque, but must stay URL- and header-safe. */
export const GRAPH_ID_PATTERN = /^[A-Za-z0-9_-]{1,80}$/;
