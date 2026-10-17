"use client";

import { useEffect, useRef, useState } from "react";
import { GlobeIcon, ChevronDownIcon, CheckIcon } from "lucide-react";
import { LANGS, useT, type Lang } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Language selector styled as a dropdown: click to open a menu listing the
 * available languages, then pick one. The active language is checked.
 */
export function LanguageToggle() {
  const { lang, setLang, t } = useT();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  // Close on outside click or Escape.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: PointerEvent) {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  function select(next: Lang) {
    setLang(next);
    setOpen(false);
  }

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={t("languageToggle.switchAria")}
        className="flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-sm text-foreground/80 transition-colors hover:bg-accent"
      >
        <GlobeIcon className="size-4" aria-hidden />
        <span className="font-mono text-xs">{t(`languageToggle.${lang}`)}</span>
        <ChevronDownIcon
          className={cn(
            "size-3.5 opacity-60 transition-transform",
            open && "rotate-180",
          )}
          aria-hidden
        />
      </button>

      {open && (
        <ul
          role="listbox"
          aria-label={t("languageToggle.switchAria")}
          className="absolute right-0 z-50 mt-1.5 min-w-[9rem] overflow-hidden rounded-xl border border-border bg-popover p-1 shadow-lg ring-1 ring-foreground/5 animate-in fade-in slide-in-from-top-1 duration-150"
        >
          {LANGS.map((code) => {
            const active = code === lang;
            return (
              <li key={code} role="option" aria-selected={active}>
                <button
                  type="button"
                  onClick={() => select(code)}
                  className={cn(
                    "flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-sm transition-colors",
                    active
                      ? "bg-accent font-medium text-foreground"
                      : "text-foreground/80 hover:bg-accent/60",
                  )}
                >
                  <span className="font-mono text-xs">
                    {t(`languageToggle.${code}`)}
                  </span>
                  {active && (
                    <CheckIcon className="size-3.5 text-primary" aria-hidden />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
