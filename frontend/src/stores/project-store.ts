/**
 * Global project/session state (Zustand).
 * Holds the active project so screens across the workflow can read it
 * without prop-drilling. Keep this UI-agnostic — no React imports.
 */

import { create } from "zustand";
import type { Project } from "@/lib/types";

export interface PendingUpload {
  files: File[];
  description: string;
  isPending: boolean;
}

const EMPTY_PENDING: PendingUpload = {
  files: [],
  description: "",
  isPending: false,
};

interface ProjectState {
  /** The project the user is currently working on, if any. */
  currentProject: Project | null;
  /** Transient files & brief held in memory when navigating from Home to the knowledge base. */
  pendingUpload: PendingUpload;
  /** Stash files and description before navigating to /project/new. */
  setPendingUpload: (files: File[], description: string) => void;
  /** Retrieve the current pending upload snapshot. */
  getPendingUpload: () => PendingUpload;
  /** Clear transient upload state once the project has been created. */
  clearPendingUpload: () => void;
  /** Set / replace the active project. */
  setCurrentProject: (project: Project | null) => void;
  /** Clear the active project (e.g. when starting over). */
  reset: () => void;
}

export const useProjectStore = create<ProjectState>((set, get) => ({
  currentProject: null,
  pendingUpload: EMPTY_PENDING,
  setPendingUpload: (files, description) =>
    set({
      pendingUpload: {
        files,
        description,
        isPending: true,
      },
    }),
  getPendingUpload: () => get().pendingUpload,
  clearPendingUpload: () => set({ pendingUpload: EMPTY_PENDING }),
  setCurrentProject: (project) => set({ currentProject: project }),
  reset: () => set({ currentProject: null, pendingUpload: EMPTY_PENDING }),
}));
