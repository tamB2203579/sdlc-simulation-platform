import type { PhaseStepStatus } from "@/components/common/phase-stepper";
import type { Ontology, OntologyType } from "@/lib/types";

export type BuildState = "idle" | "building" | "done" | "error";

/** One knowledge base step card: its ordinal (also the i18n key) and status. */
export interface PhaseStep {
  index: string;
  status: PhaseStepStatus;
}

export interface SelectedOntologyItem extends OntologyType {
  itemType: "entity" | "relation";
}

export interface KnowledgeBasePanelProps {
  steps: PhaseStep[];
  ontology?: Ontology | null;
  entityTypes: string[];
  relationTypes: string[];
  stats: { nodes: number; edges: number; schemaTypes: number };
  isGeneratingOntology?: boolean;
  buildState: BuildState;
  buildProgress: number;
  buildMessage?: string;
  canBuild: boolean;
  onBuild: () => void;
  onProceed: () => void;
  /** True while the next step's session is being opened. */
  proceeding?: boolean;
  className?: string;
}
