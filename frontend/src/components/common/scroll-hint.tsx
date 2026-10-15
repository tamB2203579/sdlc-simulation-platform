"use client";

import { useEffect, useState } from "react";
import { ChevronDownIcon } from "lucide-react";
import { cn } from "@/lib/utils";

interface ScrollHintProps {
  /** id of the element to scroll to when clicked. */
  targetId: string;
}

/**
 * Faint "Scroll down" cue pinned to the bottom of the hero. Clicking it jumps
 * to the target; it fades out once the user starts scrolling.
 */
export function ScrollHint({ targetId }: ScrollHintProps) {
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const onScroll = () => setHidden(window.scrollY > 40);
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  function scrollToTarget() {
    document
      .getElementById(targetId)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <button
      type="button"
      onClick={scrollToTarget}
      aria-label="Scroll to workspace"
      className={cn(
        "absolute bottom-5 left-1/2 flex -translate-x-1/2 flex-col items-center gap-1 text-muted-foreground transition-opacity duration-500 hover:text-foreground",
        hidden ? "pointer-events-none opacity-0" : "opacity-60",
      )}
    >
      <span className="font-mono text-xs tracking-widest">Scroll down</span>
      <ChevronDownIcon className="size-4 animate-scroll-hint" />
    </button>
  );
}
