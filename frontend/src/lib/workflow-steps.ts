/**
 * The 5-step user-facing workflow shown on the home screen's Workflow panel.
 * Mirrors the platform's module decomposition (SRS §2.2). Single source — the
 * panel renders straight from this list.
 */

export interface WorkflowStep {
  /** Two-digit order label, e.g. "01". */
  order: string;
  title: string;
  description: string;
}

export const WORKFLOW_STEPS: readonly WorkflowStep[] = [
  {
    order: "01",
    title: "Prior Knowledge Base Build",
    description: "Seed extraction, domain ontology & assemble GraphRAG",
  },
  {
    order: "02",
    title: "Env Setup",
    description: "Stakeholder personas, Agent simulation configuration",
  },
  {
    order: "03",
    title: "Multi-agent negotiation",
    description: "Autonomous multi-agent debate with temporal memory",
  },
  {
    order: "04",
    title: "Report & Artifacts Synthesis",
    description:
      "Interactive AI markdown editor synthesizing SRS artifacts and models.",
  },
  {
    order: "05",
    title: "Review & Baseline Sign-off",
    description: "Review each requirement with its evidence, then baseline the SRS",
  },
];
