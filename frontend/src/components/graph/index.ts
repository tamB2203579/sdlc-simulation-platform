/**
 * Reusable knowledge-graph view. Import the panel/renderer and shared types
 * from here so any phase can drop in a graph:
 *
 *   import { GraphPanel, colorForType, type GraphData } from "@/components/graph";
 *
 * (Import `@/components/graph/types` directly from server/lib code that only
 * needs the types, to avoid pulling in the client components.)
 */

export { ForceGraph } from "./force-graph";
export { GraphPanel } from "./graph-panel";
export * from "./types";
