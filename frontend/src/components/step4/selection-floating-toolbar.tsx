"use client";

/**
 * Floating actions for a selected passage.
 *
 * Provides quick actions ("Proofread", "Comment", "Verify") and an inline
 * AI input box allowing users to type custom instructions to rewrite the selected text.
 * Styled as an elegant floating card popover placed directly relative to the text selection.
 */

import { useEffect, useRef, useState } from "react";
import { ArrowUp, Eye, MessageSquare, ShieldCheck, type LucideIcon } from "lucide-react";

import type {
  SelectionFloatingToolbarProps,
  SelectionIntent,
  ToolbarPosition,
} from "@/components/step4/types";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const ACTIONS: { intent: SelectionIntent; Icon: LucideIcon; key: string }[] = [
  { intent: "rewrite", Icon: Eye, key: "rewrite" },
  { intent: "ask", Icon: MessageSquare, key: "ask" },
  { intent: "verify", Icon: ShieldCheck, key: "verify" },
];

const CARD_WIDTH = 280;
const CARD_HEIGHT = 185;
const GAP = 8;

export function SelectionFloatingToolbar({
  container,
  onAction,
  disabled = false,
}: SelectionFloatingToolbarProps) {
  const { t } = useT();
  const [position, setPosition] = useState<ToolbarPosition | null>(null);
  const [instruction, setInstruction] = useState("");
  const isInteractingRef = useRef(false);
  const toolbarRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const node = container.current;
    if (!node) return;

    const update = () => {
      // If user is currently typing in the toolbar input or interacting with it,
      // preserve position and do not dismiss.
      if (
        isInteractingRef.current ||
        document.activeElement?.closest?.("[data-selection-toolbar]")
      ) {
        return;
      }

      const selection = window.getSelection();
      if (!selection || selection.isCollapsed || selection.rangeCount === 0) {
        setPosition(null);
        setInstruction("");
        return;
      }
      const text = selection.toString().trim();
      if (!text) {
        setPosition(null);
        setInstruction("");
        return;
      }
      const range = selection.getRangeAt(0);
      if (!node.contains(range.commonAncestorContainer)) {
        setPosition(null);
        setInstruction("");
        return;
      }
      const rect = range.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) {
        setPosition(null);
        setInstruction("");
        return;
      }
      // If selection is outside the viewport, hide the toolbar
      if (rect.bottom < 0 || rect.top > window.innerHeight) {
        setPosition(null);
        setInstruction("");
        return;
      }

      // Vertical positioning: show below selection, or flip above if near bottom
      const fitsBelow = rect.bottom + GAP + CARD_HEIGHT <= window.innerHeight - 8;
      const top = fitsBelow
        ? rect.bottom + GAP
        : Math.max(rect.top - GAP - CARD_HEIGHT, 8);

      // Horizontal centering: centered on selection rect, clamped to screen edges
      const centerX = rect.left + rect.width / 2;
      const halfWidth = CARD_WIDTH / 2;
      const left = Math.min(
        Math.max(centerX, halfWidth + 12),
        window.innerWidth - halfWidth - 12,
      );

      setPosition({
        text: text.slice(0, 4000),
        top,
        left,
      });
    };

    const hide = (event?: Event) => {
      const target = event?.target as HTMLElement | null;
      if (target?.closest?.("[data-selection-toolbar]")) {
        isInteractingRef.current = true;
        return;
      }
      isInteractingRef.current = false;
      setPosition(null);
      setInstruction("");
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        isInteractingRef.current = false;
        setPosition(null);
        setInstruction("");
      }
    };

    document.addEventListener("selectionchange", update);
    node.addEventListener("mouseup", update);
    node.addEventListener("keyup", update);
    document.addEventListener("mousedown", hide);
    document.addEventListener("keydown", onKeyDown);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);

    return () => {
      document.removeEventListener("selectionchange", update);
      node.removeEventListener("mouseup", update);
      node.removeEventListener("keyup", update);
      document.removeEventListener("mousedown", hide);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [container]);

  if (!position || disabled) return null;

  const handleQuickAction = (intent: SelectionIntent) => {
    const text = position.text;
    window.getSelection()?.removeAllRanges();
    isInteractingRef.current = false;
    setPosition(null);
    setInstruction("");
    onAction(intent, text);
  };

  const handleSubmit = (event?: React.FormEvent) => {
    event?.preventDefault();
    const text = position.text;
    const customPrompt = instruction.trim();
    window.getSelection()?.removeAllRanges();
    isInteractingRef.current = false;
    setPosition(null);
    setInstruction("");
    onAction("rewrite", text, customPrompt || undefined);
  };

  const hasInstruction = instruction.trim().length > 0;

  return (
    <div
      ref={toolbarRef}
      data-selection-toolbar
      role="dialog"
      aria-label={t("step4.report.selection.aria")}
      style={{ top: position.top, left: position.left, width: CARD_WIDTH }}
      onMouseDown={() => {
        isInteractingRef.current = true;
      }}
      className={cn(
        "fixed z-50 -translate-x-1/2 flex flex-col gap-1 rounded-2xl",
        "border border-border/70 bg-card/95 p-2 shadow-2xl backdrop-blur-md",
        "animate-in fade-in-0 zoom-in-95 duration-150",
      )}
    >
      {/* Quick Action Rows */}
      <div className="flex flex-col gap-0.5">
        {ACTIONS.map(({ intent, Icon, key }) => (
          <button
            key={intent}
            type="button"
            onMouseDown={(event) => {
              // Prevent losing text selection before click triggers
              event.preventDefault();
            }}
            onClick={() => handleQuickAction(intent)}
            className={cn(
              "group flex w-full items-center gap-3 rounded-xl px-2.5 py-1.5 text-left",
              "text-[13px] font-medium text-foreground/90 transition-colors",
              "hover:bg-muted/80 hover:text-foreground",
            )}
          >
            <Icon
              className="size-4 shrink-0 text-muted-foreground transition-colors group-hover:text-foreground"
              aria-hidden
            />
            <span>{t(`step4.report.selection.${key}`)}</span>
          </button>
        ))}
      </div>

      {/* AI Rewrite Input */}
      <form
        onSubmit={handleSubmit}
        className="relative mt-1 flex items-center rounded-xl border border-border/50 bg-muted/40 transition-colors focus-within:border-border focus-within:bg-muted/60"
      >
        <input
          type="text"
          value={instruction}
          onChange={(event) => setInstruction(event.target.value)}
          onFocus={() => {
            isInteractingRef.current = true;
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              handleSubmit();
            }
          }}
          placeholder={t("step4.report.selection.inputPlaceholder")}
          className="w-full bg-transparent px-3 py-1.5 pr-8 text-[13px] text-foreground placeholder:text-muted-foreground/60 focus:outline-none"
        />
        <button
          type="submit"
          aria-label={t("step4.report.selection.submit")}
          className={cn(
            "absolute right-1 flex size-6 items-center justify-center rounded-lg transition-all",
            hasInstruction
              ? "bg-primary text-primary-foreground shadow-sm hover:bg-primary/90 cursor-pointer"
              : "text-muted-foreground/40 hover:text-muted-foreground cursor-pointer",
          )}
        >
          <ArrowUp className="size-3.5 stroke-[2.5]" aria-hidden />
        </button>
      </form>
    </div>
  );
}
