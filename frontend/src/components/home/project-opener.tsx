"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2Icon, RotateCwIcon, SearchXIcon, TriangleAlertIcon } from "lucide-react";

import { ApiError } from "@/api/client";
import { getProject } from "@/api/projects";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useT } from "@/lib/i18n";

/** Loads a project and sends the user to the step where its work stopped, or to its final review when done. */
export function ProjectOpener({ projectId }: { projectId: string }) {
  const { t } = useT();
  const router = useRouter();
  const [state, setState] = useState<"loading" | "notFound" | "failed">("loading");

  const open = useCallback(() => {
    getProject(projectId)
      .then((project) => router.replace(project.resume?.path ?? `/project/${project.project_id}`))
      .catch((error) => setState(error instanceof ApiError && error.status === 404 ? "notFound" : "failed"));
  }, [projectId, router]);

  useEffect(open, [open]);

  const retry = () => {
    setState("loading");
    open();
  };

  return (
    <div className="bg-app-surface flex min-h-dvh items-center justify-center p-4">
      <Card className="w-full max-w-md items-center gap-3 p-6 text-center">
        {state === "loading" ? (
          <>
            <Loader2Icon className="size-6 animate-spin text-primary" aria-hidden />
            <p className="text-sm text-muted-foreground" role="status">{t("openProject.loading")}</p>
          </>
        ) : (
          <>
            {state === "notFound" ? (
              <SearchXIcon className="size-6 text-muted-foreground" aria-hidden />
            ) : (
              <TriangleAlertIcon className="size-6 text-destructive" aria-hidden />
            )}
            <h1 className="font-heading text-base font-bold">{t(`openProject.${state}.title`)}</h1>
            <p className="text-sm text-muted-foreground" role="alert">{t(`openProject.${state}.description`)}</p>
            <div className="mt-2 flex gap-2">
              <Link href="/" className={buttonVariants({ variant: "outline" })}>
                {t("openProject.home")}
              </Link>
              {state === "failed" && (
                <Button onClick={retry}>
                  <RotateCwIcon />
                  {t("openProject.retry")}
                </Button>
              )}
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
