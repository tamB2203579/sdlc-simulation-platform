"use client";

/**
 * Reveal a growing text gradually while it is being written.
 *
 * Text present when following starts (a page opened mid-compile) shows at
 * once; only what arrives afterwards flows in. A text that stops extending
 * the shown one (a regenerate, another version) replaces it immediately, and
 * users who prefer reduced motion always get the full text.
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { nextRevealCut, revealBudget } from "@/lib/report/progressive-reveal";

/** About 16 updates a second: smooth, without re-parsing markdown every frame. */
const TICK_MS = 60;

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
    const timer = setTimeout(() => {
      setState((current) => {
        const goal = targetRef.current;
        if (!goal.startsWith(current.shown)) return { ...current, shown: goal };
        const backlog = goal.length - current.shown.length;
        const shown = goal.slice(0, nextRevealCut(goal, current.shown.length, revealBudget(backlog, TICK_MS)));
        return { shown, following: liveRef.current || shown !== goal };
      });
    }, TICK_MS);
    return () => clearTimeout(timer);
  }, [state, target]);

  // Only a followed compile reveals; an edit swaps the text in on the next render.
  return { text: state.shown, revealing: state.following && state.shown !== target };
}
