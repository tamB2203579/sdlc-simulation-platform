"use client";

/**
 * Lightweight i18n: English / Vietnamese toggle backed by JSON dictionaries in
 * the repo-root `locales/` folder. No URL routing — the choice lives in React
 * context and is persisted to localStorage.
 *
 * SSR note: the server and the first client render both use DEFAULT_LANG, so
 * there is no hydration mismatch. A saved preference is read in an effect after
 * mount, which triggers a normal client re-render.
 *
 * Usage:
 *   const { t, lang, setLang } = useT();
 *   t("hero.title")                      → looks up a dot-path key
 *   t("specInput.filesAttached", { count }) → replaces {count} in the string
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import en from "@locales/en.json";
import vi from "@locales/vi.json";

export type Lang = "en" | "vi";
export const LANGS: Lang[] = ["en", "vi"];
const DEFAULT_LANG: Lang = "en";
const STORAGE_KEY = "agora-lang";

const DICTIONARIES: Record<Lang, unknown> = { en, vi };

/** Replacements for `{placeholder}` tokens in a translated string. */
type Vars = Record<string, string | number>;

/** Walk a dot-path (e.g. "phase.build.done") into a nested dictionary. */
function resolve(dict: unknown, key: string): unknown {
  return key
    .split(".")
    .reduce<unknown>(
      (acc, part) =>
        acc && typeof acc === "object"
          ? (acc as Record<string, unknown>)[part]
          : undefined,
      dict,
    );
}

function translate(lang: Lang, key: string, vars?: Vars): string {
  const raw = resolve(DICTIONARIES[lang], key) ?? resolve(DICTIONARIES.en, key);
  let str = typeof raw === "string" ? raw : key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      str = str.split(`{${name}}`).join(String(value));
    }
  }
  return str;
}

interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: string, vars?: Vars) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(DEFAULT_LANG);

  // Read the saved preference after mount (keeps SSR === first client render).
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      // eslint-disable-next-line react-hooks/set-state-in-effect -- localStorage is only readable after mount, so SSR and the first render match.
      if (saved === "en" || saved === "vi") setLangState(saved);
    } catch {
      /* localStorage unavailable (private mode, etc.) — keep default */
    }
  }, []);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* ignore persistence failures */
    }
  }, []);

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      setLang,
      t: (key, vars) => translate(lang, key, vars),
    }),
    [lang, setLang],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/** Access the current language, a setter, and the `t()` translator. */
export function useT(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useT must be used within <LanguageProvider>");
  }
  return ctx;
}
