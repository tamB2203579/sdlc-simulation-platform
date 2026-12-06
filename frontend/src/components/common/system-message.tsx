"use client";

import { useT } from "@/lib/i18n";

/** Show readable application messages without exposing diagnostics in text or tooltips. */
export function SystemMessage({ text, fallback }: { text: string; fallback: string }) {
  const { errorMessage } = useT();
  return <span>{errorMessage(text, fallback)}</span>;
}
