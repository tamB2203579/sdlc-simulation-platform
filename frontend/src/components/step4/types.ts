/** Shared types and cross-pane intents for the report workspace. */

import type { ReactNode, RefObject } from "react";
import type { UIMessage } from "ai";

import type {
  Diagram,
  ReportRequirement,
  ReportSection,
  ReportStandard,
} from "@/api/report";
import type { GraphData, GraphNode } from "@/components/graph";
import type { Lang } from "@/lib/i18n";
import type { UseSrsReport } from "@/lib/report/use-srs-report";
import type { Project } from "@/lib/types";

/** The `t` returned by `useT()`. */
export type TranslateFn = (
  key: string,
  vars?: Record<string, string | number>,
) => string;

/** A message part read loosely: tool parts are typed per tool by the AI SDK. */
export interface LoosePart {
  type: string;
  toolCallId?: string;
  text?: string;
  state?: string;
  input?: unknown;
  output?: unknown;
  errorText?: string;
}

export interface ChatMessageProps {
  message: UIMessage;
  /** Replaces the Agora mark on assistant turns (a stakeholder's avatar). */
  avatar?: ReactNode;
  rejectedProposals?: ReadonlySet<string>;
  onRejectProposal?: (id: string) => void;
}

export type ToolState =
  | "input-streaming"
  | "input-available"
  | "output-available"
  | "output-error";

export interface ToolActivityProps {
  name: string;
  state: ToolState;
  output?: unknown;
}

export interface MarkdownTextProps {
  text: string;
  className?: string;
}

export interface ReportChatPaneProps {
  simulationId: string;
  projectId?: string;
  graphId?: string;
  className?: string;
  /** True while the pane is collapsed to zero width by a sibling view. */
  inert?: boolean;
  /** Show generated starter questions in an empty chat (default true). */
  suggestions?: boolean;
  /** Minimum number of ready proposals needed to offer Apply all. */
  minApplyAllProposals?: number;
}

export interface SuggestionContext {
  simulationId: string;
  projectId?: string;
  graphId?: string;
  lang: Lang;
}

export interface ChatSessionProps {
  threadId: string;
  simulationId: string;
  projectId?: string;
  graphId?: string;
  initialMessages: UIMessage[];
  suggestions: boolean;
  minApplyAllProposals: number;
  onBusyChange: (busy: boolean) => void;
  /** Called once the assistant answer has finished streaming. */
  onFinished: () => void;
}

// "fix" carries several requirement blocks (one proposal each); only phase 05 sends it.
export type SelectionIntent = "ask" | "proofread" | "rewrite" | "verify" | "fix";

/** A passage sent from the editor to the report agent. */
export interface SelectionPayload {
  text: string;
  reqIds: string[];
  intent: SelectionIntent;
  instruction?: string;
}

/** A message the chat pane should send on the user's behalf. */
export interface AgentInjection {
  id: string;
  prompt: string;
  selection: SelectionPayload;
}

export interface GraphFocusRequest {
  nodeIds: string[];
  /** Bumped on every request so repeating the same nodes re-triggers the zoom. */
  nonce: number;
}

export interface ClauseRequest {
  reqId: string;
  nonce: number;
}

export interface SectionRequest {
  anchor: string;
  nonce: number;
}

export interface SrsSyncContextValue {
  simulationId: string;
  report: UseSrsReport;
  /** Reverse index: graph node id → the requirements grounded in it. */
  nodeToReqs: Map<string, ReportRequirement[]>;
  focusNodeIds: string[];
  focusRequest: GraphFocusRequest;
  /** Zoom/pan the graph to these nodes and highlight them. */
  focusGraph: (nodeIds: string[]) => void;
  clauseRequest: ClauseRequest | null;
  /** Scroll the editor to a requirement and flash it. */
  openRequirement: (reqId: string) => void;
  clearClauseRequest: () => void;
  /** Scroll editor/preview to a chapter from the outline tree. */
  sectionRequest: SectionRequest | null;
  openSection: (anchor: string) => void;
  clearSectionRequest: () => void;
  /** The clause the editor caret currently sits in (drives graph highlight). */
  activeRequirementId: string | null;
  setActiveRequirementId: (reqId: string | null) => void;
  injectAgent: (message: AgentInjection) => void;
  /** Requests waiting for the chat pane, oldest first. */
  pendingAgent: AgentInjection[];
  consumeAgent: () => void;
  graphNodes: GraphNode[];
  setGraphNodes: (nodes: GraphNode[]) => void;
  resolveNodeIds: (reqId: string) => string[];
  /** Bumped when the agent saved a diagram, so the Design Models panel reloads. */
  diagramsRefresh: DiagramsRefresh;
  refreshDiagrams: (diagramId?: string) => void;
}

export interface DiagramsRefresh {
  nonce: number;
  /** Diagram to select after the reload, if known. */
  diagramId: string | null;
}

export interface SrsSyncProviderProps {
  simulationId: string;
  children: ReactNode;
}

export interface SelectionFloatingToolbarProps {
  container: RefObject<HTMLElement | null>;
  onAction: (intent: SelectionIntent, text: string, instruction?: string) => void;
  disabled?: boolean;
}

export interface ToolbarPosition {
  text: string;
  top: number;
  left: number;
}

export type EditorViewMode = "edit" | "preview";

export type SaveState = "idle" | "dirty" | "saving" | "saved" | "error" | "conflict";

/** Heading to scroll to (from the outline tree); `nonce` re-triggers a repeat. */
export interface EditorJumpTarget {
  title: string;
  nonce: number;
}

export type PendingScroll = { type: "anchor" | "req"; value: string };

export interface SrsMarkdownEditorProps {
  sections: ReportSection[];
  /** The part of a compiling document revealed so far. */
  streamText: string;
  /** True while the document is compiling or still being revealed. */
  streaming: boolean;
  /** True while compiling with everything received already shown: the next part is being written. */
  waiting: boolean;
  /** Shows the rest at once; set only while text is still being revealed. */
  onSkipReveal?: () => void;
}

export interface CodeMirrorEditorProps {
  value: string;
  readOnly: boolean;
  onChange: (value: string) => void;
  onReqClick?: (reqId: string) => void;
  jumpTo?: EditorJumpTarget | null;
}

export interface MdNode {
  type: string;
  value?: string;
  children?: MdNode[];
  data?: Record<string, unknown>;
}

export interface SrsMarkdownProps {
  markdown: string;
  sections: ReportSection[];
  /** Requirement highlighted after a graph node click. */
  activeReqId?: string | null;
  onReqClick?: (reqId: string) => void;
  className?: string;
}

export interface SrsOutlineTreeProps {
  sections: ReportSection[];
  activeAnchor?: string | null;
  generating?: boolean;
  onSelect: (anchor: string) => void;
  /** Trailing marker for a chapter row (e.g. its review status). */
  renderBadge?: (section: ReportSection) => ReactNode;
  className?: string;
}

export interface SrsTemplatePickerProps {
  mode?: "create" | "regenerate";
  initialStandard?: ReportStandard;
  pending?: boolean;
  /** `"meeting-not-finished"` or a raw backend message. */
  error?: string | null;
  onStart: (standard: ReportStandard) => void;
  onClearError?: () => void;
}

export type ReportView = "srs" | "diagram";

export interface ReportPaneProps {
  className?: string;
  /** True while the pane is collapsed to zero width by a sibling view. */
  inert?: boolean;
}

export type DesignModelsMode = "preview" | "edit";

export interface DesignModelsPanelProps {
  reportId: string | null;
  className?: string;
}

export interface PanelShellProps {
  children: ReactNode;
  className?: string;
}

export interface ZoomPanProps {
  children: ReactNode;
  className?: string;
}

export interface EmptyHintProps {
  icon: ReactNode;
  text: string;
}

export interface MermaidPreviewProps {
  diagram: Diagram;
  t: TranslateFn;
}

export interface DrawioEditorProps {
  diagram: Diagram;
  reportId: string;
  saving: boolean;
  setSaving: (v: boolean) => void;
  onSaved: () => void;
  onError: (message: string) => void;
  t: TranslateFn;
}

export interface SrsTemplateSwitcherProps {
  /** Open the compile dialog for a standard that has no report yet. */
  onCompile: (standard: ReportStandard) => void;
}

export interface ExportArtifactsDropdownProps {
  reportId: string | null;
  /** Saved version to export, such as the signed-off baseline; the current version when absent. */
  version?: number;
  /** Saved history uses the diagram files frozen with that version. */
  historical?: boolean;
  /** Button text in place of the default "Export". */
  label?: string;
  compactOnNarrowScreens?: boolean;
}

export interface KnowledgePaneProps {
  graph: GraphData;
  project?: Project | null;
  loading?: boolean;
  onRefresh?: () => void | Promise<unknown>;
  className?: string;
  /** True while the pane is collapsed to zero width by a sibling view. */
  inert?: boolean;
  hideLegend?: boolean;
  focusMaxZoom?: number;
}

export type Step4View = "split" | "graph" | "chat" | "report";

export type Step4Pane = "graph" | "chat" | "report";

export interface Step4WorkspaceProps {
  simulationId: string;
  initialProjectId?: string;
}
