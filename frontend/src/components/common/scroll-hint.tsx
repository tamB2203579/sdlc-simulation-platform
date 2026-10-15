"use client";

import { useEffect, useState } from "react";
import { ChevronDownIcon } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Faint "Scroll down" cue shown under the hero. Fades out once the user starts
 * scrolling, so it only nudges them on first load.
 */
export function ScrollHint() {
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const onScroll = () => setHidden(window.scrollY > 40);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div
      aria-hidden
      className={cn(
        "pointer-events-none flex flex-col items-center gap-1 py-4 text-muted-foreground transition-opacity duration-500",
        hidden ? "opacity-0" : "opacity-60",
      )}
    >
      <span className="font-mono text-xs tracking-widest">Scroll down</span>
      <ChevronDownIcon className="size-4 animate-scroll-hint" />
    </div>
  );
}
