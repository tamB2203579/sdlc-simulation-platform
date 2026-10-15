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
 * to the workspace; it fades out once the user starts scrolling.
 */
export function ScrollHint({ targetId }: ScrollHintProps) {
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const scroller = document.scrollingElement ?? document.documentElement;
    const onScroll = () => setHidden((scroller.scrollTop ?? 0) > 40);
    // the snap container is the nearest scrollable ancestor (document here)
    const el = document.querySelector<HTMLElement>(".snap-y");
    const target = el ?? window;
    const handler = () =>
      setHidden((el ? el.scrollTop : window.scrollY) > 40);
    target.addEventListener("scroll", handler, { passive: true });
    onScroll();
    return () => target.removeEventListener("scroll", handler);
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
