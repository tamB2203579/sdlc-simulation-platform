"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRightIcon, FastForwardIcon, HistoryIcon, Loader2Icon, PlusIcon, RotateCwIcon, Trash2Icon } from "lucide-react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { deleteProject, listProjects } from "@/api/projects";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { NewSimulationDialog } from "@/components/common/new-simulation-dialog";
import { PhaseStatusBadge, type PhaseStepStatus } from "@/components/common/phase-stepper";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useT } from "@/lib/i18n";
import type { Project } from "@/lib/types";

/** Home table of past projects; an unfinished one continues at the step where it stopped. */
export function ProjectHistory() {
  const { t, lang } = useT();
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [starting, setStarting] = useState<{ project: Project; continueFrom?: string } | null>(null);
  const [confirming, setConfirming] = useState<Project | null>(null);

  const load = useCallback(() => {
    listProjects()
      .then(setProjects)
      .catch(() => setFailed(true));
  }, []);

  useEffect(load, [load]);

  const retry = () => {
    setFailed(false);
    setProjects(null);
    load();
  };

  async function handleDelete(project: Project) {
    setDeleting(project.project_id);
    try {
      await deleteProject(project.project_id);
      setProjects((prev) => prev?.filter((p) => p.project_id !== project.project_id) ?? null);
      setConfirming(null);
      toast.success(t("history.deleted"));
    } catch (error) {
      toast.error(error instanceof ApiError && error.status === 409 ? t("history.busy") : t("history.deleteFailed"));
    } finally {
      setDeleting(null);
    }
  }

  const formatDate = (iso?: string) =>
    iso ? new Date(iso).toLocaleDateString(lang === "vi" ? "vi-VN" : "en-US", { dateStyle: "medium" }) : "–";

  const formatFullDate = (iso?: string) =>
    iso
      ? new Date(iso).toLocaleString(lang === "vi" ? "vi-VN" : "en-US", { dateStyle: "medium", timeStyle: "short" })
      : undefined;

  return (
    <Card className="gap-0 p-6">
      <div className="flex items-center gap-2">
        <HistoryIcon className="size-4 text-brand-secondary" />
        <h2 className="font-heading text-base font-bold text-foreground">{t("history.title")}</h2>
      </div>

      {failed ? (
        <div className="mt-4 flex items-center gap-3">
          <p className="text-sm text-destructive" role="alert">{t("history.loadFailed")}</p>
          <Button size="sm" variant="outline" onClick={retry}>
            <RotateCwIcon />
            {t("history.retry")}
          </Button>
        </div>
      ) : projects === null ? (
        <p className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2Icon className="size-4 animate-spin" /> {t("history.loading")}
        </p>
      ) : projects.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">{t("history.empty")}</p>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead className="border-b border-border text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="py-2.5 pr-3 whitespace-nowrap">{t("history.columns.name")}</th>
                <th className="px-2 py-2.5 whitespace-nowrap">{t("history.columns.files")}</th>
                <th className="px-2 py-2.5 whitespace-nowrap">{t("history.columns.step")}</th>
                <th className="px-2 py-2.5 whitespace-nowrap">{t("history.columns.status")}</th>
                <th className="px-2 py-2.5 whitespace-nowrap">{t("history.columns.updated")}</th>
                <th className="py-2.5 pl-3 text-right whitespace-nowrap">{t("history.columns.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((project) => {
                const resume = project.resume;
                const step = String(resume?.step ?? 1).padStart(2, "0");
                const status: PhaseStepStatus = resume?.done ? "completed" : resume?.failed ? "failed" : "in_progress";
                const statusKey = resume?.done ? "done" : resume?.failed ? "failed" : "inProgress";
                const openHref = `/project/${project.project_id}/open`;
                return (
                  <tr key={project.project_id} className="border-b border-border/60 last:border-0 hover:bg-accent/40">
                    <td className="max-w-44 py-3.5 pr-3">
                      <Link
                        href={openHref}
                        className="block truncate font-semibold text-foreground transition-colors hover:text-primary"
                      >
                        {project.name}
                      </Link>
                      <p className="truncate font-mono text-[11px] text-muted-foreground">{project.project_id}</p>
                    </td>
                    <td className="px-2 py-3.5 tabular-nums text-muted-foreground">
                      {project.files?.length ?? 0}
                    </td>
                    <td className="px-2 py-3.5 whitespace-nowrap">
                      <span className="font-heading font-bold text-foreground/80">{step}</span>{" "}
                      <span className="text-muted-foreground">{t(`workflow.steps.${step}.title`)}</span>
                    </td>
                    <td className="px-2 py-3.5 whitespace-nowrap">
                      <PhaseStatusBadge status={status} label={t(`history.status.${statusKey}`)} />
                    </td>
                    <td
                      className="px-2 py-3.5 whitespace-nowrap text-muted-foreground"
                      title={formatFullDate(project.updated_at)}
                    >
                      {formatDate(project.updated_at)}
                    </td>
                    <td className="py-3.5 pl-3">
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          size="sm"
                          variant={resume?.done ? "outline" : "default"}
                          onClick={() => router.push(openHref)}
                        >
                          {resume?.done ? t("history.open") : t("history.continue")}
                          <ArrowRightIcon />
                        </Button>
                        {resume?.continuable && resume.simulation_id && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="px-2 text-xs text-muted-foreground hover:text-foreground"
                            title={t("history.continueSimulation")}
                            onClick={() => setStarting({ project, continueFrom: resume.simulation_id ?? undefined })}
                          >
                            <FastForwardIcon />
                            {t("history.followUpShort")}
                          </Button>
                        )}
                        {project.status === "graph_completed" && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="px-2 text-xs text-muted-foreground hover:text-foreground"
                            title={t("history.newSimulation")}
                            onClick={() => setStarting({ project })}
                          >
                            <PlusIcon />
                            {t("history.newSimShort")}
                          </Button>
                        )}
                        <span className="mx-0.5 h-4 w-px bg-border" aria-hidden />
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                          aria-label={t("history.delete")}
                          title={t("history.delete")}
                          disabled={deleting === project.project_id}
                          onClick={() => setConfirming(project)}
                        >
                          {deleting === project.project_id ? <Loader2Icon className="animate-spin" /> : <Trash2Icon />}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {starting && (
        <NewSimulationDialog
          projectId={starting.project.project_id}
          projectBrief={starting.project.simulation_requirement}
          continueFrom={starting.continueFrom}
          onClose={() => setStarting(null)}
        />
      )}
      {confirming && (
        <ConfirmDialog
          title={t("history.deleteTitle")}
          confirmLabel={t("history.deleteConfirm")}
          cancelLabel={t("history.cancel")}
          busy={deleting === confirming.project_id}
          onConfirm={() => handleDelete(confirming)}
          onClose={() => setConfirming(null)}
        >
          {t("history.deleteWarning")}
        </ConfirmDialog>
      )}
    </Card>
  );
}
