import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

interface PageShellProps {
  children: ReactNode;
  className?: string;
}

/**
 * Centered, width-constrained page container with consistent gutters.
 * Wrap screen-level content in this so spacing stays uniform app-wide.
 */
export function PageShell({ children, className }: PageShellProps) {
  return (
    <div className={cn("mx-auto w-full max-w-5xl px-4 py-8 sm:px-6", className)}>
      {children}
    </div>
  );
}
