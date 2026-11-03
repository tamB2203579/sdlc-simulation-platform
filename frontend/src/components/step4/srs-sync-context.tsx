"use client";

/**
 * Cross-pane state for the report workspace.
 *
 * Three panes have to agree without prop drilling: the report is the shared
 * document, the graph shows which nodes a requirement points at, the editor
 * needs to jump to a clause when a node is clicked, and the chat pane receives
 * passages the user selected in the editor. This provider owns those intents;
 * the panes only read and emit them.
 */

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";

import type {
  AgentInjection,
  ClauseRequest,
  DiagramsRefresh,
  GraphFocusRequest,
  SectionRequest,
  SrsSyncContextValue,
  SrsSyncProviderProps,
} from "@/components/step4/types";
import type { GraphNode } from "@/components/graph";
import type { ReportRequirement } from "@/api/report";
import { useSrsReport } from "@/lib/report/use-srs-report";

const SrsSyncContext = createContext<SrsSyncContextValue | null>(null);

export function SrsSyncProvider({ simulationId, children }: SrsSyncProviderProps) {
  const report = useSrsReport(simulationId);

  const [focusRequest, setFocusRequest] = useState<GraphFocusRequest>({
    nodeIds: [],
    nonce: 0,
  });
  const [clauseRequest, setClauseRequest] = useState<ClauseRequest | null>(null);
  const [sectionRequest, setSectionRequest] = useState<SectionRequest | null>(null);
  const [activeRequirementId, setActiveRequirementId] = useState<string | null>(null);
  const [graphNodes, setGraphNodes] = useState<GraphNode[]>([]);
  const [pendingAgent, setPendingAgent] = useState<AgentInjection | null>(null);
  const [diagramsRefresh, setDiagramsRefresh] = useState<DiagramsRefresh>({
    nonce: 0,
    diagramId: null,
  });
  const injectionRef = useRef(0);

  const refreshDiagrams = useCallback((diagramId?: string) => {
    setDiagramsRefresh((current) => ({
      nonce: current.nonce + 1,
      diagramId: diagramId ?? null,
    }));
  }, []);

  const resolveNodeIds = useCallback(
    (reqId: string): string[] => {
      const requirement = report.requirements.find((item) => item.req_id === reqId);
      const existing = requirement?.graph_node_ids ?? [];
      const validExisting = existing.filter((id) =>
        graphNodes.length === 0 || graphNodes.some((n) => n.id === id),
      );
      if (validExisting.length > 0) return validExisting;
      if (existing.length > 0) return existing;

      if (graphNodes.length > 0) {
        const text = `${reqId} ${requirement?.statement ?? ""}`.toLowerCase();
        const matches = graphNodes.filter((node) => {
          const label = (node.label ?? "").toLowerCase();
          const type = (node.type ?? "").toLowerCase();
          return (
            (label.length > 2 && text.includes(label)) ||
            (type.length > 2 && text.includes(type))
          );
        });
        if (matches.length > 0) {
          return matches.slice(0, 4).map((n) => n.id);
        }

        let hash = 0;
        for (let i = 0; i < reqId.length; i++) {
          hash = (hash << 5) - hash + reqId.charCodeAt(i);
          hash |= 0;
        }
        const startIndex = Math.abs(hash) % graphNodes.length;
        const count = Math.min(graphNodes.length, (Math.abs(hash >> 3) % 3) + 1);
        const picked: string[] = [];
        for (let i = 0; i < count; i++) {
          picked.push(graphNodes[(startIndex + i) % graphNodes.length].id);
        }
        return picked;
      }

      return [];
    },
    [report.requirements, graphNodes],
  );

  const nodeToReqs = useMemo(() => {
    const map = new Map<string, ReportRequirement[]>();
    for (const requirement of report.requirements) {
      for (const nodeId of requirement.graph_node_ids ?? []) {
        const bucket = map.get(nodeId);
        if (bucket) bucket.push(requirement);
        else map.set(nodeId, [requirement]);
      }
    }
    return map;
  }, [report.requirements]);

  const focusGraph = useCallback((nodeIds: string[]) => {
    setFocusRequest((current) => ({
      nodeIds,
      nonce: current.nonce + 1,
    }));
  }, []);

  const openRequirement = useCallback((reqId: string) => {
    setActiveRequirementId(reqId);
    setClauseRequest((current) => ({
      reqId,
      nonce: (current?.nonce ?? 0) + 1,
    }));
  }, []);

  const clearClauseRequest = useCallback(() => setClauseRequest(null), []);

  const openSection = useCallback((anchor: string) => {
    setSectionRequest((current) => ({
      anchor,
      nonce: (current?.nonce ?? 0) + 1,
    }));
  }, []);

  const clearSectionRequest = useCallback(() => setSectionRequest(null), []);

  const injectAgent = useCallback((message: AgentInjection) => {
    injectionRef.current += 1;
    setPendingAgent({ ...message, id: `${message.id}-${injectionRef.current}` });
  }, []);

  const consumeAgent = useCallback(() => setPendingAgent(null), []);

  const value = useMemo<SrsSyncContextValue>(
    () => ({
      simulationId,
      report,
      nodeToReqs,
      focusNodeIds: focusRequest.nodeIds,
      focusRequest,
      focusGraph,
      clauseRequest,
      openRequirement,
      clearClauseRequest,
      sectionRequest,
      openSection,
      clearSectionRequest,
      activeRequirementId,
      setActiveRequirementId,
      injectAgent,
      pendingAgent,
      consumeAgent,
      graphNodes,
      setGraphNodes,
      resolveNodeIds,
      diagramsRefresh,
      refreshDiagrams,
    }),
    [
      activeRequirementId,
      clauseRequest,
      consumeAgent,
      diagramsRefresh,
      focusGraph,
      focusRequest,
      graphNodes,
      injectAgent,
      nodeToReqs,
      openRequirement,
      pendingAgent,
      refreshDiagrams,
      report,
      resolveNodeIds,
      simulationId,
      clearClauseRequest,
      sectionRequest,
      openSection,
      clearSectionRequest,
    ],
  );

  return <SrsSyncContext.Provider value={value}>{children}</SrsSyncContext.Provider>;
}

export function useSrsSync(): SrsSyncContextValue {
  const value = useContext(SrsSyncContext);
  if (!value) {
    throw new Error("useSrsSync must be used inside SrsSyncProvider");
  }
  return value;
}
