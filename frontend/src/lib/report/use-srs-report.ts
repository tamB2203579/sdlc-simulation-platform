"use client";

/** SRS report hook: loads and polls the report and keeps the shared working copy that `save()` turns into a version. */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import {
  generateReport,
  getReport,
  getReportAgentLog,
  getReportBySimulation,
  getReportRealtime,
  getReportVersion,
  listReportVersions,
  listSimulationReports,
  saveReport,
  type ReportAgentStep,
  type ReportDocument,
  type ReportRealtime,
  type ReportRequirement,
  type ReportSection,
  type ReportStandard,
  type ReportStatus,
  type ReportSummary,
  type ReportVersionInfo,
} from "@/api/report";

export type SrsPhase = "loading" | "idle" | "generating" | "completed" | "failed";

/** The newer version someone else saved while this copy was being edited. */
export interface SaveConflict {
  markdown: string;
  sections: ReportSection[];
  version: number;
  document: ReportDocument;
}

export type SaveOutcome = "saved" | "conflict" | "readonly" | "error";

/** Why the last save failed; `at` distinguishes two failures with the same message. */
export interface SaveFailure {
  message: string;
  at: number;
}

export const SRS_STANDARDS: ReportStandard[] = ["nasa", "ieee", "agile"];
const STANDARD_STORAGE_KEY = "srs.standard";
/** Only backend reports can be saved (a locally started one has no id yet). */
const REPORT_ID_PATTERN = /^report_[0-9a-f]{12}$/;
const NO_SECTIONS: ReportSection[] = [];
const NO_REQUIREMENTS: ReportRequirement[] = [];
/** Poll interval while a report compiles. */
const COMPILE_POLL_MS = 1500;
/** Consecutive failed polls before compilation is reported as lost. */
const COMPILE_POLL_RETRIES = 5;

function storedStandard(): ReportStandard {
  if (typeof window === "undefined") return "nasa";
  const saved = window.localStorage.getItem(STANDARD_STORAGE_KEY);
  return SRS_STANDARDS.includes(saved as ReportStandard)
    ? (saved as ReportStandard)
    : "nasa";
}

/** The document written so far, shaped like a full report. */
function liveDocument(live: ReportRealtime): ReportDocument {
  return {
    report_id: live.report_id,
    simulation_id: live.simulation_id,
    standard: live.standard,
    status: live.status,
    version: live.version,
    markdown_content: live.markdown_content ?? "",
    sections: live.sections ?? [],
    requirements: live.requirements ?? [],
    rtm: [],
    error: live.error,
  };
}

/** `current_version` from a 409 save response, or null for any other failure. */
function conflictVersion(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const details = error.details as { data?: { current_version?: unknown } } | null;
  const version = details?.data?.current_version;
  return typeof version === "number" ? version : null;
}

export interface UseSrsReport {
  phase: SrsPhase;
  reportId: string | null;
  /** The current saved version as the backend returned it. */
  document: ReportDocument | null;
  /** Working copy: what the editor shows, including unsaved edits. */
  markdown: string;
  savedMarkdown: string;
  /** True when the working copy differs from the current saved version. */
  dirty: boolean;
  /** True when the working copy differs from the version it was opened from. */
  modified: boolean;
  sections: ReportSection[];
  requirements: ReportRequirement[];
  progress: number;
  currentStage: string | null;
  /** Every step the chapter writer logged in the running compile, oldest first. */
  writerSteps: ReportAgentStep[];
  version: number;
  /** An older version loaded into the working copy, or null. */
  openedVersion: number | null;
  /** Saved versions, newest first (filled by `refreshVersions`). */
  versions: ReportVersionInfo[];
  /** One report per SRS standard for this simulation, most recently active first. */
  reports: ReportSummary[];
  standard: ReportStandard;
  error: string | null;
  startError: string | null;
  startPending: boolean;
  conflict: SaveConflict | null;
  /** The last failed save, cleared by the next successful one. */
  saveFailure: SaveFailure | null;
  /** Compile a new report with `standard`; resolves false when it could not start. */
  startSynthesis: (standard: ReportStandard) => Promise<boolean>;
  /** Replace the working copy; nothing is sent to the backend. */
  edit: (markdown: string) => void;
  /** Save the working copy (or `markdown`) as a new version. */
  save: (markdown?: string) => Promise<SaveOutcome>;
  /** Load a saved version into the working copy; the current one discards edits. */
  openVersion: (version: number) => Promise<boolean>;
  refreshVersions: () => Promise<void>;
  refreshReports: () => Promise<void>;
  /** Open this simulation's report for `standard`; resolves false when there is none. */
  switchReport: (standard: ReportStandard) => Promise<boolean>;
  acceptLatest: () => void;
  keepMine: (markdown: string) => Promise<SaveOutcome>;
  reload: () => void;
  clearStartError: () => void;
}

export function useSrsReport(simulationId: string): UseSrsReport {
  const initialStandard = storedStandard();

  const [standard, setStandard] = useState<ReportStandard>(initialStandard);
  const [phase, setPhase] = useState<SrsPhase>("loading");
  const [reportId, setReportId] = useState<string | null>(null);
  const [document, setDocument] = useState<ReportDocument | null>(null);
  const [markdown, setMarkdown] = useState<string>("");
  const [opened, setOpened] = useState<ReportDocument | null>(null);
  const [versions, setVersions] = useState<ReportVersionInfo[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [conflict, setConflict] = useState<SaveConflict | null>(null);
  const [saveFailure, setSaveFailure] = useState<SaveFailure | null>(null);

  const [progress, setProgress] = useState(100);
  const [currentStage, setCurrentStage] = useState<string | null>(null);
  const [writerSteps, setWriterSteps] = useState<ReportAgentStep[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [startPending, setStartPending] = useState(false);
  /** Report being compiled and polled, or null. */
  const [compilingId, setCompilingId] = useState<string | null>(null);

  const markdownRef = useRef(markdown);
  useLayoutEffect(() => {
    markdownRef.current = markdown;
  });

  const adopt = useCallback((doc: ReportDocument) => {
    setDocument(doc);
    setMarkdown(doc.markdown_content ?? "");
    setOpened(null);
    setConflict(null);
    if (doc.standard) setStandard(doc.standard);
  }, []);

  // Show a loaded report in the phase its backend status implies.
  const enter = useCallback(
    (doc: ReportDocument) => {
      adopt(doc);
      if (doc.status === "generating") {
        setPhase("generating");
        setCompilingId(doc.report_id);
      } else if (doc.status === "failed") {
        setError(doc.error ?? null);
        setPhase("failed");
      } else {
        setPhase("completed");
      }
    },
    [adopt],
  );

  const refreshReports = useCallback(async () => {
    if (!simulationId) return;
    try {
      setReports(await listSimulationReports(simulationId));
    } catch {
      /* keep the previous list; the switcher retries when reopened */
    }
  }, [simulationId]);

  // Stream a compiling report until it completes or fails.
  useEffect(() => {
    if (!compilingId) return;
    let cancelled = false;
    let failures = 0;
    let logLine = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      try {
        const [live, log] = await Promise.all([
          getReportRealtime(compilingId),
          // The step log only decorates the stream; a failed read must not end it.
          getReportAgentLog(compilingId, logLine).catch(() => null),
        ]);
        if (cancelled) return;
        failures = 0;
        setProgress(live.progress);
        setCurrentStage(live.current_stage ?? null);
        if (log && log.total_lines < logLine) {
          // The backend started a fresh log (a recompile): read it again from the top.
          logLine = 0;
          setWriterSteps([]);
        } else if (log) {
          logLine = log.total_lines;
          if (log.logs.length > 0) setWriterSteps((steps) => [...steps, ...log.logs]);
        }
        if (live.status === "generating") {
          adopt(liveDocument(live));
        } else {
          const doc = live.status === "completed" ? await getReport(compilingId) : liveDocument(live);
          if (cancelled) return;
          setWriterSteps([]);
          setCompilingId(null);
          enter(doc);
          void refreshReports();
          return;
        }
      } catch (err) {
        if (cancelled) return;
        failures += 1;
        if (failures >= COMPILE_POLL_RETRIES) {
          setCompilingId(null);
          setError(err instanceof Error ? err.message : "notifications.compileStatusFailed");
          setPhase("failed");
          return;
        }
      }
      timer = setTimeout(() => void tick(), COMPILE_POLL_MS);
    };

    void tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [adopt, compilingId, enter, refreshReports]);

  const refreshVersions = useCallback(async () => {
    if (!reportId || !REPORT_ID_PATTERN.test(reportId)) {
      setVersions([]);
      return;
    }
    try {
      setVersions(await listReportVersions(reportId));
    } catch {
      /* keep the previous list; the dropdown retries when reopened */
    }
  }, [reportId]);

  // Load the report for this simulation from the backend.
  useEffect(() => {
    let cancelled = false;

    if (!simulationId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- the phase reflects this load's outcome.
      setPhase("idle");
      return;
    }

    setPhase("loading");
    setVersions([]);
    void refreshReports();
    getReportBySimulation(simulationId)
      .then(async (summary) => {
        if (cancelled) return;
        if (summary?.report_id) {
          setReportId(summary.report_id);
          try {
            const doc = await getReport(summary.report_id);
            if (!cancelled && doc) {
              enter(doc);
              return;
            }
          } catch {
            setDocument((cur) => (cur ? { ...cur, report_id: summary.report_id } : null));
          }
        }
        if (!cancelled) {
          setPhase("idle");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setPhase("idle");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [enter, refreshReports, simulationId]);

  const startSynthesis = useCallback(
    async (next: ReportStandard): Promise<boolean> => {
      if (!simulationId) return false;
      setStartPending(true);
      setStartError(null);
      try {
        const started = await generateReport(simulationId, next);
        try {
          window.localStorage.setItem(STANDARD_STORAGE_KEY, next);
        } catch {
          /* storage is a convenience only */
        }
        setReportId(started.report_id);
        setVersions([]);
        setSaveFailure(null);
        setError(null);
        setProgress(0);
        setCurrentStage(null);
        setWriterSteps([]);
        adopt({
          report_id: started.report_id,
          simulation_id: simulationId,
          standard: next,
          status: "generating",
          version: started.version ?? 1,
          markdown_content: "",
          sections: [],
          requirements: [],
          rtm: [],
        });
        setPhase("generating");
        setCompilingId(started.report_id);
        void refreshReports();
        return true;
      } catch (err) {
        console.error("SRS synthesis start failed", err);
        // 409 also means "already compiling"; only the unfinished-meeting case has its own message.
        setStartError(
          err instanceof ApiError && err.status === 409 && /meeting/i.test(err.message)
            ? "meeting-not-finished"
            : err instanceof Error
              ? err.message
              : "notifications.synthesisStartFailed",
        );
        return false;
      } finally {
        setStartPending(false);
      }
    },
    [adopt, refreshReports, simulationId],
  );

  const switchReport = useCallback(
    async (target: ReportStandard): Promise<boolean> => {
      if (!simulationId) return false;
      const summary =
        reports.find((item) => item.standard === target) ??
        (await getReportBySimulation(simulationId).catch(() => null));
      if (!summary || summary.standard !== target) return false;
      try {
        const doc = await getReport(summary.report_id);
        setCompilingId(null);
        setReportId(summary.report_id);
        setVersions([]);
        setSaveFailure(null);
        setError(null);
        setProgress(doc.status === "generating" ? 0 : 100);
        setCurrentStage(null);
        enter(doc);
        return true;
      } catch {
        return false;
      }
    },
    [enter, reports, simulationId],
  );

  const edit = useCallback((text: string) => setMarkdown(text), []);

  // Send `text` as the successor of `baseVersion`; a stale base becomes a conflict.
  const persist = useCallback(
    async (text: string, baseVersion: number): Promise<SaveOutcome> => {
      const fail = (message: string): SaveOutcome => {
        setSaveFailure({ message, at: Date.now() });
        return "error";
      };
      if (!reportId || !REPORT_ID_PATTERN.test(reportId)) {
        setSaveFailure({ message: "notifications.notCompiled", at: Date.now() });
        return "readonly";
      }
      try {
        const doc = await saveReport(reportId, text, baseVersion);
        setDocument(doc);
        setOpened(null);
        setConflict(null);
        setSaveFailure(null);
        void refreshReports();
        // Keep anything typed while the request was in flight.
        setMarkdown((current) => (current === text ? (doc.markdown_content ?? text) : current));
        void refreshVersions();
        return "saved";
      } catch (err) {
        if (conflictVersion(err) === null) {
          return fail(err instanceof Error ? err.message : "notifications.saveFailed");
        }
        const latest = await getReport(reportId).catch(() => null);
        if (!latest) return fail("notifications.latestLoadFailed");
        setConflict({
          markdown: latest.markdown_content ?? "",
          sections: latest.sections ?? [],
          version: latest.version,
          document: latest,
        });
        return "conflict";
      }
    },
    [refreshReports, refreshVersions, reportId],
  );

  const save = useCallback(
    async (text?: string): Promise<SaveOutcome> => {
      const next = text ?? markdownRef.current;
      setMarkdown(next);
      if (!document) return "readonly";
      if (next === (document.markdown_content ?? "")) {
        setOpened(null);
        return "saved";
      }
      return persist(next, document.version);
    },
    [document, persist],
  );

  const openVersion = useCallback(
    async (target: number): Promise<boolean> => {
      if (!document) return false;
      if (target === document.version) {
        setMarkdown(document.markdown_content ?? "");
        setOpened(null);
        return true;
      }
      if (!reportId || !REPORT_ID_PATTERN.test(reportId)) return false;
      try {
        const doc = await getReportVersion(reportId, target);
        setOpened(doc);
        setMarkdown(doc.markdown_content ?? "");
        return true;
      } catch {
        return false;
      }
    },
    [document, reportId],
  );

  const acceptLatest = useCallback(() => {
    if (!conflict) return;
    adopt(conflict.document);
    void refreshVersions();
  }, [adopt, conflict, refreshVersions]);

  const keepMine = useCallback(
    async (text: string): Promise<SaveOutcome> =>
      conflict ? persist(text, conflict.version) : save(text),
    [conflict, persist, save],
  );

  const reload = useCallback(() => {
    if (!simulationId) return;
    setPhase("loading");
    getReportBySimulation(simulationId)
      .then(async (summary) => {
        if (summary?.report_id) {
          setReportId(summary.report_id);
          const doc = await getReport(summary.report_id);
          if (doc) {
            enter(doc);
            return;
          }
        }
        setPhase("idle");
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "notifications.loadFailed");
        setPhase("failed");
      });
  }, [enter, simulationId]);

  const clearStartError = useCallback(() => setStartError(null), []);

  const savedMarkdown = document?.markdown_content ?? "";
  const dirty = markdown !== savedMarkdown;
  const modified = markdown !== (opened ? (opened.markdown_content ?? "") : savedMarkdown);
  const sections = opened?.sections ?? document?.sections ?? NO_SECTIONS;
  const requirements = document?.requirements ?? NO_REQUIREMENTS;
  const version = document?.version ?? 1;
  const openedVersion = opened?.version ?? null;

  return useMemo(
    () => ({
      phase,
      reportId,
      document,
      markdown,
      savedMarkdown,
      dirty,
      modified,
      sections,
      requirements,
      progress,
      currentStage,
      writerSteps,
      version,
      openedVersion,
      versions,
      reports,
      standard,
      error,
      startError,
      startPending,
      conflict,
      saveFailure,
      startSynthesis,
      edit,
      save,
      openVersion,
      refreshVersions,
      refreshReports,
      switchReport,
      acceptLatest,
      keepMine,
      reload,
      clearStartError,
    }),
    [
      acceptLatest,
      clearStartError,
      conflict,
      currentStage,
      dirty,
      document,
      edit,
      error,
      keepMine,
      markdown,
      modified,
      openVersion,
      openedVersion,
      phase,
      progress,
      refreshReports,
      refreshVersions,
      reload,
      reports,
      reportId,
      requirements,
      save,
      saveFailure,
      savedMarkdown,
      sections,
      standard,
      startError,
      startPending,
      startSynthesis,
      switchReport,
      version,
      versions,
      writerSteps,
    ],
  );
}

/** Narrow helper used by the header pill. */
export function statusOf(phase: SrsPhase): ReportStatus | null {
  if (phase === "generating") return "generating";
  if (phase === "completed") return "completed";
  if (phase === "failed") return "failed";
  return null;
}
