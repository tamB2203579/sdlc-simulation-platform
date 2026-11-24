/** Reuse a usable session (same project and graph, not yet run) so going back does not orphan sessions. */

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

/** Resume the project's usable session for `graph_id`, or create a new one. */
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
        // A simulation with its own brief or lineage was started on purpose; leave it to its owner.
        !session.simulation_requirement &&
        !session.parent_simulation_id &&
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
