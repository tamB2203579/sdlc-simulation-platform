"use client";

/** EN/VI i18n from `src/locales/`; the saved choice loads after mount to avoid hydration mismatch. */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { LOCALES, localizeMessage, translate, userMessage, type Lang, type TranslationVars } from "./i18n-core";

export type { Lang } from "./i18n-core";
export const LANGS: Lang[] = ["en", "vi"];
const DEFAULT_LANG: Lang = "en";
const STORAGE_KEY = "agora-lang";

interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: string, vars?: TranslationVars) => string;
  message: (raw: string, fallback?: string) => string;
  errorMessage: (raw: string, fallback: string) => string;
  locale: string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(DEFAULT_LANG);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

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
      message: (raw, fallback) => localizeMessage(lang, raw, fallback),
      errorMessage: (raw, fallback) => userMessage(lang, raw, fallback),
      locale: LOCALES[lang],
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
