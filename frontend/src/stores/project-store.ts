/**
 * Global project/session state (Zustand).
 * Holds the active project so screens across the Step 1→5 flow can read it
 * without prop-drilling. Keep this UI-agnostic — no React imports.
 */

import { create } from "zustand";
import type { Project } from "@/lib/types";

interface ProjectState {
  /** The project the user is currently working on, if any. */
  currentProject: Project | null;
  /** Set / replace the active project. */
  setCurrentProject: (project: Project | null) => void;
  /** Clear the active project (e.g. when starting over). */
  reset: () => void;
}

export const useProjectStore = create<ProjectState>((set) => ({
  currentProject: null,
  setCurrentProject: (project) => set({ currentProject: project }),
  reset: () => set({ currentProject: null }),
}));
