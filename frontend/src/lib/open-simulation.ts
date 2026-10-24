/**
 * Session hand-off from Step 1 (knowledge base) to Step 2 (environment setup).
 *
 * Going back to Step 1 and continuing again must not leave orphan sessions
 * behind, so an existing session is reused while it is still usable: same
 * project, same knowledge graph, and not yet run. READY wins over PREPARING
 * over CREATED, and newer sessions win ties.
 */

import {
  createSimulation,
  listSimulations,
  type SimulationState,
  type SimulationStatus,
} from "@/api/simulation";

/** Reusable statuses, best first — anything already run (or failed) starts fresh. */
const REUSABLE: Partial<Record<SimulationStatus, number>> = {
  ready: 0,
  preparing: 1,
  created: 2,
};

function reuseRank(status: SimulationStatus): number | null {
  return REUSABLE[status] ?? null;
}

/**
 * Resume the project's usable session, or create a new one when none is left.
 * Pass the project's current `graph_id` so a session built on an older graph is
 * not resumed after the knowledge base was rebuilt.
 */
export async function openSimulation(
  projectId: string,
  graphId?: string | null,
): Promise<SimulationState> {
  const sessions = await listSimulations().catch(() => []);

  const reusable = sessions
    .map((session) => ({ session, rank: reuseRank(session.status) }))
    .filter(
      ({ session, rank }) =>
        rank !== null &&
        session.project_id === projectId &&
        // A session without a graph id predates graph tracking; keep it.
        (!graphId || !session.graph_id || session.graph_id === graphId),
    )
    .sort(
      (a, b) =>
        (a.rank as number) - (b.rank as number) ||
        (b.session.created_at ?? "").localeCompare(a.session.created_at ?? ""),
    );

  if (reusable.length > 0) return reusable[0].session;
  return createSimulation(projectId, graphId);
}
