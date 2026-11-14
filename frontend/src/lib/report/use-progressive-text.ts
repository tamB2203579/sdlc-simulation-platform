"use client";

/** Reveal a growing text gradually; existing text, replacements and reduced motion show at once. */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { nextRevealCut, revealBudget } from "@/lib/report/progressive-reveal";

/** About 30 updates a second, on animation frames; only the growing paragraph re-parses. */
const FRAME_MS = 32;
/** A frame gap longer than this (a hidden tab) counts as this, so returning does not dump text. */
const MAX_FRAME_MS = 100;

function motionAllowed(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return true;
  return !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

interface RevealState {
  shown: string;
  /** True while new text should flow in rather than appear at once. */
  following: boolean;
}

export interface ProgressiveText {
  text: string;
  /** True while part of the text is still hidden. */
  revealing: boolean;
  /** Show everything now; text that arrives later in this compile also shows at once. */
  skip: () => void;
}

export function useProgressiveText(target: string, live: boolean): ProgressiveText {
  const [state, setState] = useState<RevealState>(() => ({
    shown: target,
    following: live && motionAllowed(),
  }));
  const targetRef = useRef(target);
  const liveRef = useRef(live);
  const wasLiveRef = useRef(live);
  useLayoutEffect(() => {
    targetRef.current = target;
    liveRef.current = live;
  });

  useEffect(() => {
    const started = live && !wasLiveRef.current;
    wasLiveRef.current = live;
    setState((current) => {
      if (started) return { shown: target, following: motionAllowed() };
      if (!current.following || !target.startsWith(current.shown)) {
        return { shown: target, following: current.following && live };
      }
      if (!live && current.shown === target) return { shown: target, following: false };
      return current;
    });
  }, [live, target]);

  useEffect(() => {
    if (!state.following || state.shown === target) return;
    const since = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const elapsed = now - since;
      if (elapsed < FRAME_MS) {
        frame = requestAnimationFrame(step);
        return;
      }
      setState((current) => {
        const goal = targetRef.current;
        if (!goal.startsWith(current.shown)) return { ...current, shown: goal };
        const backlog = goal.length - current.shown.length;
        const budget = revealBudget(backlog, Math.min(elapsed, MAX_FRAME_MS));
        const shown = goal.slice(0, nextRevealCut(goal, current.shown.length, budget));
        return { shown, following: liveRef.current || shown !== goal };
      });
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [state, target]);

  const skip = useCallback(() => setState({ shown: targetRef.current, following: false }), []);

  // Only a followed compile reveals; an edit swaps the text in on the next render.
  return { text: state.shown, revealing: state.following && state.shown !== target, skip };
}
