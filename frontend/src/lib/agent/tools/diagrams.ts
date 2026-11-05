/**
 * Tool: generate a new design diagram from the compiled SRS.
 *
 * This is the agent's one tool with a side effect: it starts the same backend
 * job as the Design Models panel, which adds a diagram beside the existing
 * ones. It waits for the job so the agent can describe the result; a job that
 * outlives the wait is reported as still running rather than as a failure.
 */

import { tool } from "ai";
import { z } from "zod";

import { callBackend } from "../backend";
import { truncateText } from "../budget";
import { AGENT_LIMITS } from "../config";
import type { AgentContext } from "../context";
import { currentReportId, type Diagram, type DiagramTask } from "../srs-document";
import { describeError } from "./shared";

const POLL_MS = 2_000;
const WAIT_MS = 90_000;

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const onAbort = () => {
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export function generateDiagramTool(context: AgentContext) {
  return tool({
    description:
      "Generate a design diagram from the compiled SRS requirements and save it to the Design Models panel, " +
      "keeping the existing diagrams. Types: use_case (PlantUML actors and use cases), " +
      "architecture (Mermaid components, external systems, data stores), sequence (Mermaid main functional " +
      "flow), class (PlantUML domain classes), activity (PlantUML workflow), state (PlantUML object " +
      "lifecycle), component (PlantUML components and dependencies), deployment (PlantUML nodes and " +
      "artifacts), er (PlantUML data model). Only call it when the user asks for a diagram; it takes up to a minute.",
    inputSchema: z.object({
      type: z
        .enum([
          "use_case",
          "architecture",
          "sequence",
          "class",
          "activity",
          "state",
          "component",
          "deployment",
          "er",
        ])
        .describe("Which diagram to generate."),
    }),
    execute: async ({ type }, options) => {
      const signal = options?.abortSignal;
      try {
        const reportId = await currentReportId(context);
        const { task_id: taskId } = await callBackend<{ task_id: string }>(
          `/api/report/${reportId}/diagrams/generate`,
          { method: "POST", json: { type } },
        );

        const deadline = Date.now() + WAIT_MS;
        while (Date.now() < deadline && !signal?.aborted) {
          await sleep(POLL_MS, signal);
          const task = await callBackend<DiagramTask>(
            `/api/report/${reportId}/diagrams/generate/status`,
            { method: "POST", json: { task_id: taskId } },
          );
          if (task.status === "failed") {
            return { error: task.error || "Diagram generation failed" };
          }
          if (task.status !== "completed") continue;

          const diagrams = await callBackend<Diagram[]>(`/api/report/${reportId}/diagrams`);
          const diagram =
            diagrams.find((d) => d.diagram_id === task.result?.diagram_id) ??
            diagrams.find((d) => d.type === type);
          if (!diagram) return { error: "The diagram finished but could not be found" };

          return {
            status: "completed",
            diagram_id: diagram.diagram_id,
            type: diagram.type,
            format: diagram.format ?? "mermaid",
            title: diagram.title,
            linked_req_ids: diagram.linked_req_ids,
            source: truncateText(diagram.mermaid ?? "", AGENT_LIMITS.toolOutputChars.diagram),
          };
        }

        return {
          status: "processing",
          type,
          report_id: reportId,
          task_id: taskId,
          note: "Still generating; it will appear in the Design Models panel when done.",
        };
      } catch (error) {
        return { error: describeError(error, "Diagram generation failed") };
      }
    },
  });
}
