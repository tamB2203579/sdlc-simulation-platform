"use client";

import Image from "next/image";
import { SparklesIcon } from "lucide-react";
import { useT } from "@/lib/i18n";

/** Top hero panel filling the first viewport. */
export function HeroSection() {
  const { t } = useT();
  return (
    <div className="grid items-center gap-10 lg:grid-cols-[1.1fr_0.9fr]">
      <div className="space-y-6">
        <span className="animate-fade-up inline-flex items-center gap-2 rounded-full border border-border bg-card/70 px-3 py-1 text-xs text-muted-foreground backdrop-blur">
          <SparklesIcon className="size-3.5 text-brand-secondary" />
          {t("hero.badge")}
        </span>

        <div className="w-fit max-w-full space-y-6">
          <h1 className="animate-fade-up delay-100 font-heading text-4xl font-extrabold leading-[1.18] tracking-tight sm:text-5xl">
            <span className="block sm:whitespace-nowrap">
              {t("hero.titleLine1")}
            </span>
            {/* Bottom padding keeps descenders visible in the gradient text. */}
            <span className="block pb-1.5 text-gradient-brand">
              {t("hero.titleLine2")}
            </span>
          </h1>

          <p className="animate-fade-up delay-200 font-heading text-lg font-semibold text-foreground [contain:inline-size] sm:text-xl">
            {t("hero.subtitle")}
          </p>

          <p className="animate-fade-up delay-200 text-pretty leading-relaxed text-muted-foreground [contain:inline-size]">
            {t("hero.description")}
          </p>
        </div>
      </div>

      <div className="animate-fade-up delay-300">
        <Image
          src="/agora-logo.png"
          alt={t("hero.imageAlt")}
          width={640}
          height={440}
          className="mx-auto h-auto w-full max-w-xl object-contain mix-blend-multiply dark:mix-blend-normal"
          priority
        />
      </div>
    </div>
  );
}
